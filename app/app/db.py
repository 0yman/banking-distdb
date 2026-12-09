"""Database access layer (psycopg 3).

`run_transaction` is the single seam through which every business operation
touches the database. Member 4 (reliability) extends it with retry on
serialization failures (SQLSTATE 40001), reconnect on dead connections and
idempotent replays. Member 3 only guarantees: one operation == one
transaction, always through the HAProxy endpoint.
"""
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import config

_pool = None


def get_pool():
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            config.DATABASE_URL,
            min_size=config.POOL_MIN,
            max_size=config.POOL_MAX,
            kwargs={"row_factory": dict_row, "connect_timeout": config.CONNECT_TIMEOUT},
            # drop connections that died with a killed node
            check=ConnectionPool.check_connection,
            open=True,
        )
    return _pool


def run_transaction(fn):
    """Run fn(cursor) inside one transaction and return its result."""
    with get_pool().connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                return fn(cur)


def init_schema(path):
    """Create the `bank` database and apply schema.sql (idempotent)."""
    base = config.DATABASE_URL.rsplit("/", 1)[0] + "/defaultdb?sslmode=disable"
    with psycopg.connect(base, autocommit=True) as c:
        c.execute("CREATE DATABASE IF NOT EXISTS bank")
    with open(path, encoding="utf-8") as f:
        ddl = f.read().replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ")
    with psycopg.connect(config.DATABASE_URL, autocommit=True) as c:
        for stmt in [s.strip() for s in ddl.split(";") if s.strip()]:
            c.execute(stmt)
