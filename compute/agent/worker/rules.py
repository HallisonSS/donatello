"""Regras determinísticas: alerta -> plano de ações (sempre da allowlist)."""
from common import config as C


def plan(kind, d):
    d = d or {}
    out = []
    if kind in ("cpu_high", "mem_high"):
        out.append(("top_processes", {"n": 5}, "Identificar processos que mais consomem recurso"))
    elif kind == "disk_high":
        out.append(("disk_usage", {"path": "/"}, "Confirmar uso de disco"))
        if C.ENABLE_DOCKER:
            out.append(("docker_prune_images", {}, "Liberar imagens Docker sem uso"))
    elif kind == "tcp_down" and d.get("target"):
        out.append(("check_tcp", {"target": d["target"]}, "Reconfirmar a conexão pela malha WireGuard"))
    elif kind == "http_down" and d.get("target"):
        out.append(("check_http", {"target": d["target"]}, "Reconfirmar o endpoint HTTP"))
    elif kind == "container_down" and d.get("container"):
        out.append(("docker_logs", {"container": d["container"], "tail": 50}, "Ler as últimas linhas do log"))
        out.append(("docker_restart", {"container": d["container"]}, "Reiniciar o container"))
    return out
