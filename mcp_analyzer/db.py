from __future__ import annotations

import os
from importlib import resources

import psycopg
from psycopg.rows import dict_row


def connect(dsn: str | None = None) -> psycopg.Connection:
    dsn = dsn or os.environ.get("DATABASE_URL", "postgresql:///mcp_analyzer")
    return psycopg.connect(dsn, row_factory=dict_row, autocommit=True)


def init_db(conn: psycopg.Connection) -> None:
    conn.execute(resources.files("mcp_analyzer").joinpath("schema.sql").read_text())


def purge_raw(conn: psycopg.Connection, hours: int = 24) -> int:
    cur = conn.execute("DELETE FROM raw_response WHERE fetched_at < now() - make_interval(hours => %s)", (hours,))
    return cur.rowcount
