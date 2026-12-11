"""Agente de monitoramento: amostra o host, checa alvos pela malha WireGuard e publica alertas no Redis."""
import json
import logging
import os
import socket
import time

import httpx
import psutil

from common import bus, config as C

log = logging.getLogger("monitor")
_ok_streak = {}
_bad_streak = {}


def _du():
    return psutil.disk_usage(C.HOST_ROOT if os.path.isdir(C.HOST_ROOT) else "/")


def sample():
    vm, du = psutil.virtual_memory(), _du()
    checks = []
    for name, (host, port) in C.TCP_TARGETS.items():
        t = time.time()
        try:
            socket.create_connection((host, port), timeout=3).close()
            ok = True
        except OSError:
            ok = False
        checks.append({"name": name, "type": "tcp", "ok": ok, "ms": round((time.time() - t) * 1000)})
    for name, url in C.HTTP_TARGETS.items():
        t = time.time()
        try:
            ok = httpx.get(url, timeout=4).status_code < 400
        except httpx.HTTPError:
            ok = False
        checks.append({"name": name, "type": "http", "ok": ok, "ms": round((time.time() - t) * 1000)})
    containers = []
    if C.ENABLE_DOCKER and C.ALLOWED_CONTAINERS:
        try:
            import docker
            cli = docker.from_env(timeout=10)
            for n in C.ALLOWED_CONTAINERS:
                try:
                    st = cli.containers.get(n).status
                except Exception:  # noqa: BLE001
                    st = "ausente"
                containers.append({"name": n, "status": st, "ok": st == "running"})
        except Exception as e:  # noqa: BLE001
            log.warning("docker indisponível: %s", type(e).__name__)
    la = os.getloadavg()
    return {
        "ts": time.time(), "host": C.HOST_LABEL, "cpu": psutil.cpu_percent(interval=None), "mem": vm.percent,
        "mem_used_gb": round(vm.used / 2**30, 1), "mem_total_gb": round(vm.total / 2**30, 1),
        "disk": du.percent, "disk_free_gb": round(du.free / 2**30, 1),
        "load": [round(x, 2) for x in la], "uptime_s": int(time.time() - psutil.boot_time()),
        "checks": checks, "containers": containers,
    }


def conditions(m):
    """(key, kind, severidade, em_falha, detalhe)"""
    out = [("cpu_high", "cpu_high", "warning", m["cpu"] >= C.CPU_WARN, {"value": m["cpu"], "threshold": C.CPU_WARN}),
           ("mem_high", "mem_high", "warning", m["mem"] >= C.MEM_WARN, {"value": m["mem"], "threshold": C.MEM_WARN}),
           ("disk_high", "disk_high", "critical", m["disk"] >= C.DISK_WARN, {"value": m["disk"], "threshold": C.DISK_WARN})]
    for c in m["checks"]:
        out.append((f"{c['type']}_down:{c['name']}", f"{c['type']}_down", "critical", not c["ok"], {"target": c["name"]}))
    for c in m["containers"]:
        out.append((f"container_down:{c['name']}", "container_down", "critical", not c["ok"],
                    {"container": c["name"], "status": c["status"]}))
    return out


def evaluate(m):
    rr = bus.r()
    for key, kind, sev, bad, detail in conditions(m):
        if bad:
            _bad_streak[key] = _bad_streak.get(key, 0) + 1
            _ok_streak[key] = 0
            if _bad_streak[key] >= C.MON_CONSECUTIVE and rr.set(f"alertcool:{key}", 1, nx=True, ex=C.ALERT_COOLDOWN):
                bus.xadd(C.ALERTS_STREAM, {"status": "open", "key": key, "kind": kind, "severity": sev,
                                           "source": C.HOST_LABEL, "detail": detail})
                rr.sadd("alerts:firing", key)
                log.warning("alerta aberto: %s", key)
        else:
            _bad_streak[key] = 0
            _ok_streak[key] = _ok_streak.get(key, 0) + 1
            if _ok_streak[key] >= 2 and rr.sismember("alerts:firing", key):
                bus.xadd(C.ALERTS_STREAM, {"status": "resolved", "key": key, "kind": kind, "severity": sev,
                                           "source": C.HOST_LABEL, "detail": detail})
                rr.srem("alerts:firing", key)
                rr.delete(f"alertcool:{key}")
                log.info("alerta resolvido: %s", key)


def loop(stop):
    psutil.cpu_percent(interval=None)  # prepara a primeira medição real
    while not stop.is_set():
        try:
            m = sample()
            rr = bus.r()
            rr.set("metrics:latest", json.dumps(m), ex=60)
            rr.lpush("metrics:history", json.dumps({k: m[k] for k in ("ts", "cpu", "mem", "disk")}))
            rr.ltrim("metrics:history", 0, 179)
            rr.set("worker:heartbeat", int(time.time()), ex=30)
            evaluate(m)
        except Exception as e:  # noqa: BLE001  (Redis fora, etc.: tenta de novo no próximo ciclo)
            log.warning("ciclo de monitoramento falhou: %s: %s", type(e).__name__, e)
        stop.wait(C.MON_INTERVAL)
