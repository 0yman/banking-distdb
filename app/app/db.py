"""Database access layer (psycopg 3).

`run_transaction` is the single seam through which every business operation
touches the database. Member 4 (reliability) extends it with retry on
serialization failures (SQLSTATE 40001), reconnect on dead connections and
idempotent replays. Member 3 only guarantees: one operation == one
transaction, always through the HAProxy endpoint.
"""
import random
import time

import psycopg
from psycopg import errors as pgerr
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


# Errors that are safe to retry because the whole transaction was rolled back:
#  - 40001 serialization failure (CockroachDB contention) / deadlock
#  - connection errors (node died, HAProxy re-routes the next attempt)
#  - unique violation: a concurrent request with the same key committed first,
#    so the retry takes the "already exists" path in the business function.
_RETRYABLE = (
    pgerr.SerializationFailure,
    pgerr.DeadlockDetected,
    pgerr.UniqueViolation,
    psycopg.OperationalError,
)
MAX_ATTEMPTS = 8


def run_transaction(fn, max_attempts=MAX_ATTEMPTS):
    """Run fn(cursor) in one transaction, retrying retryable failures."""
    for attempt in range(1, max_attempts + 1):
        try:
            with get_pool().connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        return fn(cur)
        except _RETRYABLE:
            if attempt == max_attempts:
                raise
            # exponential backoff with jitter
            time.sleep(min(0.05 * 2 ** (attempt - 1), 1.0) * random.uniform(0.5, 1.5))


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
