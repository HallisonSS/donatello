
"""agent-api: painel HUD + API (FastAPI). Lê estado do Redis/Postgres do server Data; nunca executa comandos."""
import hmac
import json
import logging
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
import redis
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from common import bus, db, llm
from common import config as C
from common.actions_spec import catalog, validate

log = logging.getLogger("Donatello")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_app):
    for name, tok in (("API_TOKEN_ADMIN", C.API_TOKEN_ADMIN), ("API_TOKEN_VIEWER", C.API_TOKEN_VIEWER)):
        if len(tok) < 24:
            log.warning("%s ausente ou curto (<24): esse papel fica desabilitado/fraco", name)

    def _schema():
        try:
            db.ensure_schema()
        except Exception as e:  # o worker também aplica; não bloqueia o boot
            log.warning("schema não aplicado agora: %s", type(e).__name__)
    threading.Thread(target=_schema, daemon=True).start()
    yield


app = FastAPI(title="agent-api", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.exception_handler(redis.RedisError)
async def _redis_down(_r, _e):
    return JSONResponse({"detail": "Redis (server Data) indisponível"}, status_code=503)


@app.exception_handler(psycopg.Error)
async def _db_down(_r, _e):
    return JSONResponse({"detail": "Postgres (server Data) indisponível"}, status_code=503)


def _eq(a, b):
    return bool(b) and hmac.compare_digest(a.encode(), b.encode())


def auth(x_api_key: str = Header(default="")):
    if _eq(x_api_key, C.API_TOKEN_ADMIN):
        return "admin"
    if _eq(x_api_key, C.API_TOKEN_VIEWER):
        return "viewer"
    raise HTTPException(401, "token inválido")


def admin(role: str = Depends(auth)):
    if role != "admin":
        raise HTTPException(403, "requer papel admin")
    return role


# ---------- saúde ----------
@app.get("/health/live")
def live():
    return {"ok": True}


@app.get("/health/deps")
def deps():
    out = {"redis": False, "postgres": False}
    try:
        out["redis"] = bool(bus.r().ping())
    except Exception:
        pass
    try:
        out["postgres"] = db.run("SELECT 1 AS x", fetch="one")["x"] == 1
    except Exception:
        pass
    return out


# ---------- estado ----------
@app.get("/api/state")
def state(role: str = Depends(auth)):
    rr = bus.r()
    latest = rr.get("metrics:latest")
    hist = rr.lrange("metrics:history", 0, 119)
    return {
        "role": role, "ts": time.time(),
        "metrics": json.loads(latest) if latest else None,
        "history": [json.loads(x) for x in reversed(hist)],
        "worker_online": bool(rr.get("worker:heartbeat")),
        "streams": {n: rr.xlen(n) for n in (C.ALERTS_STREAM, C.DECISIONS_STREAM, C.ACTIONS_STREAM, C.DEAD_STREAM)},
        "llm": {"provider": C.LLM_PROVIDER, "model": C.OLLAMA_MODEL},
    }


@app.get("/api/catalog")
def get_catalog(_role: str = Depends(auth)):
    return catalog()


@app.get("/api/alerts")
def alerts(limit: int = Query(40, ge=1, le=200), _role: str = Depends(auth)):
    return db.run("SELECT id, kind, severity, source, status, detail, created_at, resolved_at "
                  "FROM alerts ORDER BY id DESC LIMIT %s", (limit,), "all")


@app.get("/api/decisions")
def decisions(limit: int = Query(30, ge=1, le=200), _role: str = Depends(auth)):
    return db.run("SELECT id, alert_id, source, summary, plan, created_at FROM decisions "
                  "ORDER BY id DESC LIMIT %s", (limit,), "all")


@app.get("/api/actions")
def actions(limit: int = Query(40, ge=1, le=200), _role: str = Depends(auth)):
    return db.run("SELECT id, action, params, risk, status, left(output, 3000) AS output, requested_by, "
                  "created_at, duration_ms FROM actions ORDER BY id DESC LIMIT %s", (limit,), "all")


@app.get("/api/approvals")
def approvals(status: str = Query("pending", pattern="^(pending|approved|rejected|executed|all)$"),
              _role: str = Depends(auth)):
    if status == "all":
        return db.run("SELECT * FROM approvals ORDER BY id DESC LIMIT 50", fetch="all")
    return db.run("SELECT * FROM approvals WHERE status=%s ORDER BY id DESC LIMIT 50", (status,), "all")


class Decide(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")


@app.post("/api/approvals/{approval_id}/decide")
def decide(approval_id: int, body: Decide, role: str = Depends(admin)):
    new = "approved" if body.decision == "approve" else "rejected"
    row = db.run("UPDATE approvals SET status=%s, decided_by=%s, decided_at=now() "
                 "WHERE id=%s AND status='pending' RETURNING id, action, params",
                 (new, role, approval_id), "one")
    if not row:
        raise HTTPException(409, "aprovação inexistente ou já decidida")
    if new == "approved":
        try:
            bus.xadd(C.ACTIONS_STREAM, {"action": row["action"], "params": row["params"],
                                        "approval_id": row["id"], "requested_by": "admin"})
        except Exception:
            db.run("UPDATE approvals SET status='pending', decided_by=NULL, decided_at=NULL WHERE id=%s", (approval_id,))
            raise
    db.event("approval." + new, role, {"id": approval_id, "action": row["action"]})
    return {"id": approval_id, "status": new}


class ActionIn(BaseModel):
    action: str = Field(max_length=64)
    params: dict = Field(default_factory=dict)


@app.post("/api/actions")
def request_action(body: ActionIn, role: str = Depends(admin)):
    try:
        risk, clean = validate(body.action, body.params)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    fields = {"action": body.action, "params": clean, "requested_by": "admin"}
    if risk != "low":  # admin pedindo = aprovação explícita, mas fica registrada no banco
        row = db.run("INSERT INTO approvals(action, params, risk, reason, status, requested_by, decided_by, decided_at) "
                     "VALUES (%s,%s,%s,%s,'approved','admin','admin',now()) RETURNING id",
                     (body.action, db.J(clean), risk, "solicitada manualmente no painel"), "one")
        fields["approval_id"] = row["id"]
    sid = bus.xadd(C.ACTIONS_STREAM, fields)
    db.event("action.requested", role, {"action": body.action, "params": clean})
    return {"queued": sid, "risk": risk}


# ---------- chat ----------
class ChatIn(BaseModel):
    session: str = Field("default", max_length=64, pattern=r"^[\w.-]+$")
    message: str = Field(min_length=1, max_length=4000)


def _context():
    lines = []
    raw = bus.r().get("metrics:latest")
    if raw:
        m = json.loads(raw)
        lines.append(f"Host {m.get('host')}: CPU {m['cpu']}%, memória {m['mem']}%, disco {m['disk']}%, carga {m['load'][0]}.")
        bad = [c["name"] for c in m.get("checks", []) if not c["ok"]] + [c["name"] for c in m.get("containers", []) if not c["ok"]]
        lines.append("Falhas: " + (", ".join(bad) if bad else "nenhuma") + ".")
    try:
        rows = db.run("SELECT kind, severity, created_at FROM alerts WHERE status='open' ORDER BY id DESC LIMIT 5", fetch="all")
        lines.append("Alertas abertos: " + ("; ".join(f"{x['kind']} ({x['severity']})" for x in rows) or "nenhum") + ".")
    except Exception:
        pass
    return "\n".join(lines)


@app.post("/api/chat")
def chat(body: ChatIn, role: str = Depends(auth)):
    key = f"chat:{body.session}"
    rr = bus.r()
    past = [json.loads(x) for x in rr.lrange(key, -12, -1)]
    system = ("Você é o assistente SRE deste servidor. Responda em português, curto e técnico. "
              "Você NÃO executa comandos: sugira apenas estas ações da allowlist: " + ", ".join(catalog()) + ".\n" + _context())
    try:
        text, provider = llm.chat([{"role": "system", "content": system}, *past, {"role": "user", "content": body.message}])
    except RuntimeError as e:
        raise HTTPException(502, str(e)) from None
    for msg in ({"role": "user", "content": body.message}, {"role": "assistant", "content": text}):
        rr.rpush(key, json.dumps(msg, ensure_ascii=False))
    rr.ltrim(key, -24, -1)
    rr.expire(key, 86400)
    try:  # memória permanente (Postgres); falha aqui não impede a resposta
        db.run("INSERT INTO chat_log(session, role, content, provider) VALUES (%s,'user',%s,NULL),(%s,'assistant',%s,%s)",
               (body.session, body.message, body.session, text, provider))
    except Exception:
        pass
    return {"reply": text, "provider": provider}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
