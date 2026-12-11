"""Executor: só roda ações da allowlist, sem shell. Retorna (ok, saída)."""
import os
import socket
import time

import httpx
import psutil

from common import config as C


def _disk_path(p):
    return os.path.normpath(C.HOST_ROOT + p) if os.path.isdir(C.HOST_ROOT) else p


def system_snapshot():
    vm, du = psutil.virtual_memory(), psutil.disk_usage(_disk_path("/"))
    la = os.getloadavg()
    return True, (f"cpu={psutil.cpu_percent(interval=0.5)}% mem={vm.percent}% "
                  f"({vm.used / 2**30:.1f}/{vm.total / 2**30:.1f} GiB) disco={du.percent}% "
                  f"livre={du.free / 2**30:.1f} GiB carga={la[0]:.2f}/{la[1]:.2f}/{la[2]:.2f}")


def top_processes(n):
    procs = list(psutil.process_iter(["pid", "name", "memory_percent"]))
    for p in procs:
        try:
            p.cpu_percent(None)
        except psutil.Error:
            pass
    time.sleep(0.8)
    rows = []
    for p in procs:
        try:
            rows.append((p.cpu_percent(None), p.info["memory_percent"] or 0.0, p.info["pid"], p.info["name"]))
        except psutil.Error:
            pass
    rows.sort(reverse=True)
    return True, "\n".join(f"pid={pid:<7} cpu={c:5.1f}% mem={m:4.1f}% {name}" for c, m, pid, name in rows[:n])


def disk_usage(path):
    du = psutil.disk_usage(_disk_path(path))
    return True, f"{path}: {du.percent}% usado, livre {du.free / 2**30:.1f} GiB de {du.total / 2**30:.1f} GiB"


def check_tcp(target):
    host, port = C.TCP_TARGETS[target]
    t = time.time()
    try:
        socket.create_connection((host, port), timeout=3).close()
        return True, f"{target} {host}:{port} acessível ({(time.time() - t) * 1000:.0f} ms)"
    except OSError as e:
        return False, f"{target} {host}:{port} inacessível: {e}"


def check_http(target):
    url = C.HTTP_TARGETS[target]
    t = time.time()
    r = httpx.get(url, timeout=4, follow_redirects=False)
    return r.status_code < 400, f"{target} HTTP {r.status_code} ({(time.time() - t) * 1000:.0f} ms)"


def _docker():
    import docker
    return docker.from_env(timeout=15)


def docker_ps():
    return True, "\n".join(f"{c.name:<28} {c.status:<10} {c.image.tags[0] if c.image.tags else c.image.short_id}"
                           for c in _docker().containers.list(all=True))


def docker_logs(container, tail):
    return True, _docker().containers.get(container).logs(tail=tail).decode(errors="replace")


def docker_restart(container):
    _docker().containers.get(container).restart(timeout=10)
    return True, f"{container} reiniciado"


def docker_prune_images():
    res = _docker().images.prune(filters={"dangling": True})
    return True, f"espaço liberado: {(res.get('SpaceReclaimed') or 0) / 2**20:.1f} MiB"


HANDLERS = {f.__name__: f for f in (system_snapshot, top_processes, disk_usage, check_tcp, check_http,
                                    docker_ps, docker_logs, docker_restart, docker_prune_images)}


def run(action, params):
    try:
        return HANDLERS[action](**params)
    except Exception as e:  # noqa: BLE001
        return False, f"erro: {type(e).__name__}: {e}"
