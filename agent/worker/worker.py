"""agent-worker: 3 threads -> monitor | consumidor de alerts_stream | consumidor de actions_stream (stream_action)."""
import json
import logging
import os
import signal
import socket
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # /app

import psycopg  # noqa: E402
import redis  # noqa: E402

import executor  # noqa: E402
import monitor  # noqa: E402
import rules  # noqa: E402
from common import bus, db, llm  # noqa: E402
from common import config as C  # noqa: E402
from common.actions_spec import validate  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("worker")
TRANSIENT = (redis.ConnectionError, redis.TimeoutError, psycopg.OperationalError)
STOP = threading.Event()
_llm_busy = threading.Semaphore(1)


def _loads(s, default):
    try:
        return json.loads(s) if s else default
    except json.JSONDecodeError:
        return default


# ---------------- alertas ----------------
def handle_alert(mid, f):
    key = f.get("key", "")
    if f.get("status") == "resolved":
        db.run("UPDATE alerts SET status='resolved', resolved_at=now() WHERE key=%s AND status='open'", (key,))
        db.event("alert.resolved", "worker", {"key": key})
        return
    detail = _loads(f.get("detail"), {})
    row = db.run("INSERT INTO alerts(stream_id,key,kind,severity,source,detail) VALUES (%s,%s,%s,%s,%s,%s) "
                 "ON CONFLICT (stream_id) DO NOTHING RETURNING id",
                 (mid, key, f.get("kind", "unknown"), f.get("severity", "warning"), f.get("source"), db.J(detail)), "one")
    if row is None:  # reentrega: se já decidiu, não repete
        row = db.run("SELECT id FROM alerts WHERE stream_id=%s", (mid,), "one")
        if db.run("SELECT 1 AS x FROM decisions WHERE alert_id=%s LIMIT 1", (row["id"],), "one"):
            return
    alert_id = row["id"]
    planned, notes = [], []
    for action, params, reason in rules.plan(f.get("kind"), detail):
        try:
            risk, clean = validate(action, params)
        except ValueError as e:
            notes.append(f"{action}: ignorada ({e})")
            continue
        if risk == "low":
            bus.xadd(C.ACTIONS_STREAM, {"action": action, "params": clean, "alert_id": alert_id, "requested_by": "rules"})
            notes.append(f"{action}: executada automaticamente")
        else:
            dup = db.run("SELECT 1 AS x FROM approvals WHERE status='pending' AND action=%s AND params=%s", (action, db.J(clean)), "one")
            if not dup:
                db.run("INSERT INTO approvals(action,params,risk,reason,alert_id,requested_by) VALUES (%s,%s,%s,%s,%s,'rules')",
                       (action, db.J(clean), risk, reason, alert_id))
            notes.append(f"{action}: aguardando aprovação")
        planned.append({"action": action, "params": clean, "risk": risk, "reason": reason})
    summary = f"{f.get('kind')} em {f.get('source')}: " + ("; ".join(notes) or "sem ação automática prevista")
    drow = db.run("INSERT INTO decisions(alert_id,source,summary,plan) VALUES (%s,'rules',%s,%s) RETURNING id",
                  (alert_id, summary, db.J(planned)), "one")
    bus.xadd(C.DECISIONS_STREAM, {"decision_id": drow["id"], "alert_id": alert_id, "summary": summary})
    if C.LLM_ANALYSIS:
        threading.Thread(target=llm_analysis, args=(alert_id, f.get("kind"), f.get("severity"), detail), daemon=True).start()


def llm_analysis(alert_id, kind, severity, detail):
    if not _llm_busy.acquire(blocking=False):
        return
    try:
        raw = bus.r().get("metrics:latest") or "{}"
        m = json.loads(raw)
        ctx = f"cpu={m.get('cpu')}% mem={m.get('mem')}% disco={m.get('disk')}% carga={m.get('load')}"
        text, provider = llm.chat([
            {"role": "system", "content": "Você é um SRE. Em até 4 frases, em português, diga a causa provável e o próximo passo. Não invente comandos."},
            {"role": "user", "content": f"Alerta {kind} ({severity}) detalhe={json.dumps(detail)} métricas: {ctx}"}])
        db.run("INSERT INTO decisions(alert_id,source,summary) VALUES (%s,%s,%s)", (alert_id, f"llm:{provider}", text[:2000]))
    except Exception as e:  # noqa: BLE001  (análise é opcional)
        log.info("análise LLM ignorada: %s", e)
    finally:
        _llm_busy.release()


# ---------------- ações (stream_action) ----------------
def handle_action(mid, f):
    action = f.get("action", "")
    params = _loads(f.get("params"), {})
    approval_id = int(f["approval_id"]) if (f.get("approval_id") or "").isdigit() else None
    alert_id = int(f["alert_id"]) if (f.get("alert_id") or "").isdigit() else None
    requested_by = f.get("requested_by", "?")

    prev = db.run("SELECT status FROM actions WHERE stream_id=%s", (mid,), "one")
    if prev:  # reentrega: nunca executa duas vezes
        if prev["status"] == "running":
            db.run("UPDATE actions SET status='failed', output='interrompida antes de concluir; não repetida', finished_at=now() WHERE stream_id=%s", (mid,))
        return
    try:
        risk, clean = validate(action, params)
    except ValueError as e:
        db.run("INSERT INTO actions(stream_id,action,params,status,output,requested_by,finished_at) VALUES (%s,%s,%s,'rejected',%s,%s,now()) ON CONFLICT DO NOTHING",
               (mid, action[:64], db.J(params if isinstance(params, dict) else {}), str(e), requested_by))
        db.event("action.rejected", "worker", {"action": action, "error": str(e)})
        return
    if risk != "low":  # a verdade é o banco, não o campo do stream
        ok = approval_id and db.run("SELECT 1 AS x FROM approvals WHERE id=%s AND status='approved' AND action=%s AND params=%s",
                                    (approval_id, action, db.J(clean)), "one")
        if not ok:
            db.run("INSERT INTO actions(stream_id,action,params,risk,status,output,requested_by,finished_at) VALUES (%s,%s,%s,%s,'rejected','sem aprovação válida',%s,now()) ON CONFLICT DO NOTHING",
                   (mid, action, db.J(clean), risk, requested_by))
            return
    row = db.run("INSERT INTO actions(stream_id,action,params,risk,status,approval_id,alert_id,requested_by) "
                 "VALUES (%s,%s,%s,%s,'running',%s,%s,%s) ON CONFLICT (stream_id) DO NOTHING RETURNING id",
                 (mid, action, db.J(clean), risk, approval_id, alert_id, requested_by), "one")
    if row is None:
        return
    t = time.time()
    ok, out = executor.run(action, clean)
    db.run("UPDATE actions SET status=%s, output=%s, finished_at=now(), duration_ms=%s WHERE id=%s",
           ("ok" if ok else "failed", out[:4000], int((time.time() - t) * 1000), row["id"]))
    if approval_id:
        db.run("UPDATE approvals SET status='executed' WHERE id=%s AND status='approved'", (approval_id,))
    db.event("action.done", "worker", {"action": action, "ok": ok, "id": row["id"]})


# ---------------- loop genérico de consumo ----------------
def _handle(stream, group, handler, mid, fields):
    try:
        handler(mid, fields)
    except TRANSIENT:
        raise  # sem ACK: será reentregue (XAUTOCLAIM)
    except Exception as e:  # noqa: BLE001  mensagem "veneno" vai para dead_stream
        log.exception("falha em %s/%s", stream, mid)
        bus.xadd(C.DEAD_STREAM, {"stream": stream, "id": mid, "error": str(e)[:500], "fields": fields})
    bus.r().xack(stream, group, mid)


def consume(stream, group, handler):
    consumer = f"{socket.gethostname()}-{os.getpid()}"
    backoff, last_claim = 1, 0.0
    while not STOP.is_set():
        try:
            bus.ensure_group(stream, group)
            while not STOP.is_set():
                if time.time() - last_claim > 60:
                    last_claim = time.time()
                    res = bus.r().xautoclaim(stream, group, consumer, 60000, "0-0", count=10)
                    for mid, fields in (res[1] or []):
                        if fields is not None:
                            _handle(stream, group, handler, mid, fields)
                resp = bus.r().xreadgroup(group, consumer, {stream: ">"}, count=10, block=5000)
                for _, msgs in resp or []:
                    for mid, fields in msgs:
                        _handle(stream, group, handler, mid, fields)
                backoff = 1
        except TRANSIENT as e:
            log.warning("%s: conexão com o server Data falhou (%s); nova tentativa em %ss", stream, type(e).__name__, backoff)
            STOP.wait(backoff)
            backoff = min(backoff * 2, 30)
        except Exception:  # noqa: BLE001
            log.exception("erro inesperado em %s", stream)
            STOP.wait(5)


def keepalive():
    while not STOP.is_set():
        Path("/tmp/alive").touch()
        STOP.wait(10)


def wait_schema():
    while not STOP.is_set():
        try:
            db.ensure_schema()
            log.info("schema do Postgres OK")
            return
        except Exception as e:  # noqa: BLE001
            log.warning("aguardando Postgres no server Data (%s)...", type(e).__name__)
            STOP.wait(5)


def main():
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    signal.signal(signal.SIGINT, lambda *_: STOP.set())
    log.info("worker iniciando | redis=%s:%s db=%s:%s ollama=%s", C.REDIS_HOST, C.REDIS_PORT, C.DB_HOST, C.DB_PORT, C.OLLAMA_URL)
    threading.Thread(target=keepalive, daemon=True).start()
    wait_schema()
    threads = [threading.Thread(target=monitor.loop, args=(STOP,), name="monitor", daemon=True),
               threading.Thread(target=consume, args=(C.ALERTS_STREAM, C.WORKER_GROUP, handle_alert), name="alerts", daemon=True),
               threading.Thread(target=consume, args=(C.ACTIONS_STREAM, C.WORKER_GROUP, handle_action), name="actions", daemon=True)]
    for t in threads:
        t.start()
    STOP.wait()
    log.info("encerrando")


if __name__ == "__main__":
    main()
