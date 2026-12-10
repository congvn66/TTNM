import pytest
from services.backend.tests.integration.test_postgres_jobs_and_library import (
    DATABASE_URL,
)
from report_qa.infrastructure.observability import begin_timings, reset_timings
from report_qa.infrastructure.postgres.connections import connection

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="needs disposable SOURCELENS_TEST_DATABASE_URL"
)


def test_real_cursor_pool_and_transaction_metrics_preserve_result_and_rollback():
    metrics, token = begin_timings()
    try:
        with connection(DATABASE_URL) as c:
            assert c.execute("SELECT 42 AS value").fetchone()["value"] == 42
            with c.cursor() as cursor:
                cursor.execute("SELECT 7 AS value")
                assert cursor.fetchone()["value"] == 7
        with pytest.raises(RuntimeError):
            with connection(DATABASE_URL) as c:
                c.execute("SELECT 1")
                raise RuntimeError("do not commit")
        values = metrics.summary()
        assert values["sql_calls"] == 3 and values["db_pool_calls"] == 2
        assert values["db_commit_calls"] >= 1 and values["db_rollback_calls"] >= 1
        assert values["sql_ms"] > 0 and "postgresql" not in str(values)
    finally:
        reset_timings(token)
