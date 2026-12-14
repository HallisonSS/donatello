"""ALLOWLIST única de ações (stream_action). API e worker usam este mesmo arquivo.
Nada fora daqui executa. Parâmetros só aceitam inteiros em faixa ou valores de listas fixas (enum)."""
from . import config as C


def catalog():
    cat = {
        "system_snapshot": {"risk": "low", "desc": "CPU, memória, disco e carga", "params": {}},
        "top_processes": {"risk": "low", "desc": "Processos que mais consomem CPU",
                          "params": {"n": {"type": "int", "min": 1, "max": 15, "default": 5}}},
        "disk_usage": {"risk": "low", "desc": "Uso de disco do host",
                       "params": {"path": {"type": "enum", "values": ["/", "/var/lib/docker"], "default": "/"}}},
        "check_tcp": {"risk": "low", "desc": "Testa porta TCP de um alvo configurado",
                      "params": {"target": {"type": "enum", "values": list(C.TCP_TARGETS)}}},
        "check_http": {"risk": "low", "desc": "Testa URL HTTP de um alvo configurado",
                       "params": {"target": {"type": "enum", "values": list(C.HTTP_TARGETS)}}},
    }
    if C.ENABLE_DOCKER:
        cont = {"type": "enum", "values": list(C.ALLOWED_CONTAINERS)}
        cat.update({
            "docker_ps": {"risk": "low", "desc": "Lista containers", "params": {}},
            "docker_logs": {"risk": "low", "desc": "Últimas linhas de log de um container",
                            "params": {"container": cont, "tail": {"type": "int", "min": 1, "max": 200, "default": 50}}},
            "docker_restart": {"risk": "medium", "desc": "Reinicia um container (exige aprovação)",
                               "params": {"container": cont}},
            "docker_prune_images": {"risk": "medium", "desc": "Remove imagens sem uso (exige aprovação)", "params": {}},
        })
    return cat


def validate(action, params):
    """Retorna (risco, params_limpos) ou levanta ValueError."""
    spec = catalog().get(action)
    if spec is None:
        raise ValueError("ação fora da allowlist")
    params = params or {}
    if not isinstance(params, dict):
        raise ValueError("params deve ser um objeto")
    extra = set(params) - set(spec["params"])
    if extra:
        raise ValueError("parâmetros não permitidos: " + ", ".join(sorted(extra)))
    clean = {}
    for name, p in spec["params"].items():
        v = params.get(name, p.get("default"))
        if v is None:
            raise ValueError(f"parâmetro obrigatório: {name}")
        if p["type"] == "int":
            if isinstance(v, bool):
                raise ValueError(f"{name} inválido")
            try:
                v = int(v)
            except (TypeError, ValueError):
                raise ValueError(f"{name} inválido") from None
            if not p["min"] <= v <= p["max"]:
                raise ValueError(f"{name} fora da faixa {p['min']}..{p['max']}")
        elif v not in p["values"]:
            raise ValueError(f"{name} fora da lista permitida")
        clean[name] = v
    return spec["risk"], clean
