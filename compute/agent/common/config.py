"""Toda a configuração vem de variáveis de ambiente (.env). Nada é lido de outro lugar."""
import os


def _s(n, d=""):
    return os.getenv(n, d).strip()


def _i(n, d):
    try:
        return int(_s(n, str(d)))
    except ValueError:
        return d


def _b(n, d=False):
    return _s(n, "true" if d else "false").lower() in ("1", "true", "yes", "on")


def _pairs(n):
    out = {}
    for item in _s(n).split(","):
        if "=" in item:
            k, v = item.split("=", 1)
            if k.strip() and v.strip():
                out[k.strip()] = v.strip()
    return out


def _tcp(n):  # nome=host:porta
    out = {}
    for k, v in _pairs(n).items():
        host, _, port = v.rpartition(":")
        if host and port.isdigit():
            out[k] = (host, int(port))
    return out


def _list(n):
    return [x.strip() for x in _s(n).split(",") if x.strip()]


HOST_LABEL = _s("HOST_LABEL", "compute")
HOST_ROOT = _s("HOST_ROOT", "/host")

# Redis (server Data, via WireGuard)
REDIS_HOST = _s("REDIS_HOST", "127.0.0.1")
REDIS_PORT = _i("REDIS_PORT", 6379)
REDIS_PASSWORD = _s("REDIS_PASSWORD")
REDIS_DB = _i("REDIS_DB", 0)
ALERTS_STREAM = _s("ALERTS_STREAM", "alerts_stream")
DECISIONS_STREAM = _s("DECISIONS_STREAM", "decisions_stream")
ACTIONS_STREAM = _s("ACTIONS_STREAM", "actions_stream")
DEAD_STREAM = _s("DEAD_STREAM", "dead_stream")
WORKER_GROUP = _s("WORKER_GROUP", "assist_group")
STREAM_MAXLEN = _i("STREAM_MAXLEN", 10000)

# Postgres (server Data, via WireGuard) - campos separados: senha nunca precisa de URL-encode
DB_HOST = _s("DB_HOST", "127.0.0.1")
DB_PORT = _i("DB_PORT", 5432)
DB_NAME = _s("DB_NAME", "assistdb")
DB_USER = _s("DB_USER", "assist")
DB_PASSWORD = _s("DB_PASSWORD")

# LLM
LLM_PROVIDER = _s("LLM_PROVIDER", "auto").lower()  # ollama | openai | auto (ollama -> openai)
OLLAMA_URL = _s("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = _s("OLLAMA_MODEL", "qwen2.5:3b")
OLLAMA_NUM_CTX = _i("OLLAMA_NUM_CTX", 2048)
OPENAI_API_KEY = _s("OPENAI_API_KEY")
OPENAI_MODEL = _s("OPENAI_MODEL", "gpt-4o-mini")
LLM_TIMEOUT = _i("LLM_TIMEOUT", 120)
LLM_ANALYSIS = _b("LLM_ANALYSIS", True)

# API
API_TOKEN_ADMIN = _s("API_TOKEN_ADMIN")
API_TOKEN_VIEWER = _s("API_TOKEN_VIEWER")

# Monitor
MON_INTERVAL = _i("MON_INTERVAL", 10)
MON_CONSECUTIVE = _i("MON_CONSECUTIVE", 3)
ALERT_COOLDOWN = _i("ALERT_COOLDOWN", 300)
CPU_WARN = _i("CPU_WARN", 85)
MEM_WARN = _i("MEM_WARN", 85)
DISK_WARN = _i("DISK_WARN", 85)
TCP_TARGETS = _tcp("MON_TCP_TARGETS")
HTTP_TARGETS = _pairs("HTTP_TARGETS")

# Ações
ENABLE_DOCKER = _b("ENABLE_DOCKER", False)
ALLOWED_CONTAINERS = _list("ALLOWED_CONTAINERS")
