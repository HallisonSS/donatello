"""Redis (server Data) + helpers de Streams."""
import json

import redis

from . import config as C

_client = None


def r():
    global _client
    if _client is None:
        _client = redis.Redis(
            host=C.REDIS_HOST, port=C.REDIS_PORT, db=C.REDIS_DB,
            password=C.REDIS_PASSWORD or None, decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=20,            # MAIOR que o block do XREADGROUP (5 s)
            socket_keepalive=True, health_check_interval=30, retry_on_timeout=True,
        )
    return _client


def _s(v):
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)


def xadd(stream, fields, maxlen=None):
    return r().xadd(stream, {k: _s(v) for k, v in fields.items()},
                    maxlen=maxlen or C.STREAM_MAXLEN, approximate=True)


def ensure_group(stream, group):
    try:
        r().xgroup_create(stream, group, id="0", mkstream=True)
    except redis.exceptions.ResponseError as e:
        if "BUSYGROUP" not in str(e):
            raise
