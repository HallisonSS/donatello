"""Postgres (server Data via WireGuard). Conexão curta por chamada: simples e resiliente a quedas da VPN."""
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import config as C

J = Jsonb


def connect():
    return psycopg.connect(
        host=C.DB_HOST, port=C.DB_PORT, dbname=C.DB_NAME, user=C.DB_USER,
        password=C.DB_PASSWORD, connect_timeout=5, row_factory=dict_row,
        autocommit=True, options="-c statement_timeout=15000",
    )


def run(sql, params=None, fetch=None):
    with connect() as c:
        cur = c.execute(sql, params)
        if fetch == "one":
            return cur.fetchone()
        if fetch == "all":
            return cur.fetchall()
        return cur.rowcount


def ensure_schema():
    with connect() as c:
        c.execute((Path(__file__).parent / "schema.sql").read_text())


def event(kind, actor, data=None):
    try:
        run("INSERT INTO events(kind, actor, data) VALUES (%s,%s,%s)", (kind, actor, J(data or {})))
    except Exception:  # auditoria nunca derruba o fluxo principal
        pass
