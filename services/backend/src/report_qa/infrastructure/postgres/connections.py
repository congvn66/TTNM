"""Bounded process-local pools; each checkout gets its own clean transaction."""

from __future__ import annotations

import atexit
from contextlib import contextmanager
import os
from threading import Lock
from typing import Any
from report_qa.infrastructure.observability import measure

_pools: dict[tuple[int, str, bool], Any] = {}
_lock = Lock()


@contextmanager
def _checkout(manager):
    # Include waiting for a free slot and a cold connection, not query time.
    with measure("db_pool"):
        connected = manager.__enter__()
    try:
        yield connected
    except BaseException as exc:
        if not manager.__exit__(type(exc), exc, exc.__traceback__):
            raise
    else:
        manager.__exit__(None, None, None)


def connection(database_url: str, *, autocommit: bool = False):
    import psycopg
    from psycopg.rows import dict_row
    from .observed import ObservedConnection, ObservedCursor

    dsn = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    if os.getenv("DATABASE_POOL_ENABLED", "true").lower() in {"false", "0", "off"}:
        with measure("db_pool"):
            return ObservedConnection.connect(
                dsn,
                row_factory=dict_row,
                autocommit=autocommit,
                cursor_factory=ObservedCursor,
                prepare_threshold=None,
            )
    try:
        from psycopg_pool import ConnectionPool
    except ImportError:
        # Compatibility with older installations. Installing [postgres] enables pooling.
        with measure("db_pool"):
            return ObservedConnection.connect(
                dsn,
                row_factory=dict_row,
                autocommit=autocommit,
                cursor_factory=ObservedCursor,
                prepare_threshold=None,
            )
    key = (os.getpid(), dsn, autocommit)
    with _lock:
        pool = _pools.get(key)
        if pool is None:
            # Reject malformed DSNs synchronously instead of spawning retry threads.
            psycopg.conninfo.conninfo_to_dict(dsn)
            pool = ConnectionPool(
                conninfo=dsn,
                connection_class=ObservedConnection,
                min_size=0,
                max_size=4,
                max_waiting=32,
                timeout=10,
                max_idle=60,
                max_lifetime=300,
                open=True,
                kwargs={
                    "row_factory": dict_row,
                    "autocommit": autocommit,
                    "connect_timeout": 10,
                    "prepare_threshold": None,
                    "cursor_factory": ObservedCursor,
                },
            )
            _pools[key] = pool
    return _checkout(pool.connection())


def close_pools() -> None:
    with _lock:
        pools = list(_pools.values())
        _pools.clear()
    for pool in pools:
        pool.close()


atexit.register(close_pools)
