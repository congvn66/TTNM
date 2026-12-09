"""Request/job timing scopes. Store numeric metadata only, never SQL or payloads."""

from __future__ import annotations
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
from threading import Lock
import time

CATEGORIES = frozenset(
    {
        "sql",
        "db_pool",
        "db_commit",
        "db_rollback",
        "storage",
        "storage_read",
        "provider",
        "document_parse",
    }
)


@dataclass
class Timings:
    values: dict = field(default_factory=dict)
    lock: Lock = field(default_factory=Lock)

    def add(self, category, duration_ms, failed=False):
        if category not in CATEGORIES:
            raise ValueError("Unknown timing category")
        with self.lock:
            row = self.values.setdefault(
                category, {"calls": 0, "duration_ms": 0.0, "errors": 0}
            )
            row["calls"] += 1
            row["duration_ms"] += max(0.0, duration_ms)
            row["errors"] += int(failed)

    def summary(self):
        with self.lock:
            values = {name: dict(row) for name, row in self.values.items()}
        result = {}
        for name in sorted(CATEGORIES):
            row = values.get(name, {})
            result[name + "_calls"] = row.get("calls", 0)
            result[name + "_ms"] = round(row.get("duration_ms", 0.0), 2)
            if row.get("errors"):
                result[name + "_errors"] = row["errors"]
        return result

    def server_timing(self):
        data = self.summary()
        return ", ".join(
            (
                f'db;dur={data["sql_ms"]};desc="calls={data["sql_calls"]}"',
                f'dbpool;dur={data["db_pool_ms"]}',
                f'dbcommit;dur={data["db_commit_ms"]}',
                f'storage;dur={round(data["storage_ms"]+data["storage_read_ms"],2)}',
                f'provider;dur={data["provider_ms"]}',
            )
        )


_current = ContextVar("sourcelens_timings", default=None)


def begin_timings():
    metrics = Timings()
    return metrics, _current.set(metrics)


def reset_timings(token):
    _current.reset(token)


@contextmanager
def measure(category):
    metrics = _current.get()
    if metrics is None:
        yield
        return
    started = time.perf_counter()
    failed = False
    try:
        yield
    except BaseException:
        failed = True
        raise
    finally:
        metrics.add(category, (time.perf_counter() - started) * 1000, failed)


def timed(category):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            with measure(category):
                return function(*args, **kwargs)

        return wrapped

    return decorate
