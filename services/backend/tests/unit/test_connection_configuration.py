import pytest
import psycopg
from report_qa.infrastructure.postgres import connections


def test_invalid_dsn_cannot_create_an_async_pool(monkeypatch):
    import psycopg_pool

    attempts = []
    monkeypatch.setenv("DATABASE_POOL_ENABLED", "true")
    monkeypatch.setattr(
        psycopg_pool, "ConnectionPool", lambda **kwargs: attempts.append(kwargs)
    )
    with pytest.raises(psycopg.ProgrammingError):
        connections.connection("not-a-valid-dsn")
    assert attempts == []
