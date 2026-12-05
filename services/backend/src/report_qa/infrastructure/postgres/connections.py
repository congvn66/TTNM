"""Bounded process-local pools; each checkout gets its own clean transaction."""
from __future__ import annotations

import atexit
import os
from threading import Lock
from typing import Any

_pools: dict[tuple[int, str, bool], Any] = {}
_lock = Lock()


def connection(database_url: str, *, autocommit: bool = False):
    import psycopg
    from psycopg.rows import dict_row

    dsn = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    if os.getenv("DATABASE_POOL_ENABLED", "true").lower() in {"false", "0", "off"}:
        return psycopg.connect(dsn, row_factory=dict_row, autocommit=autocommit)
    try:
        from psycopg_pool import ConnectionPool
    except ImportError:
        # Compatibility with older installations. Installing [postgres] enables pooling.
        return psycopg.connect(dsn, row_factory=dict_row, autocommit=autocommit)
    key = (os.getpid(), dsn, autocommit)
    with _lock:
        pool = _pools.get(key)
        if pool is None:
            pool = ConnectionPool(
                conninfo=dsn, min_size=0, max_size=4, max_waiting=32,
                timeout=10, max_idle=60, max_lifetime=300, open=True,
                kwargs={"row_factory": dict_row, "autocommit": autocommit, "connect_timeout": 10,
                        "prepare_threshold": None},
            )
            _pools[key] = pool
    return pool.connection()


def close_pools() -> None:
    with _lock:
        pools = list(_pools.values())
        _pools.clear()
    for pool in pools:
        pool.close()


atexit.register(close_pools)
