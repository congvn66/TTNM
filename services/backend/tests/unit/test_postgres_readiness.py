from types import SimpleNamespace
import json
import pytest
from report_qa.infrastructure.postgres import health


@pytest.mark.parametrize(
    "revisions",
    [
        [],
        ["0018_multiformat"],
        ["0023_archive_operations", "other_head"],
        ["9999_unknown"],
    ],
)
def test_connected_database_with_wrong_schema_is_not_ready(revisions):
    result = health.schema_status(revisions)
    assert (
        result["status"] == "schema_mismatch"
        and result["error_code"] == "DATABASE_SCHEMA_MISMATCH"
    )
    from report_qa.infrastructure.integrations import readiness

    assert (
        readiness(
            {
                "database": result,
                "pdf_extraction": {"status": "available"},
                "chart_reader": {"status": "available"},
                "storage": {"status": "ok"},
            }
        )[0]
        == "degraded"
    )


def test_current_schema_matches_the_release():
    assert health.schema_status([health.REQUIRED_SCHEMA_REVISION])["status"] == "ok"


def test_probe_does_not_expose_credentials_when_connection_fails(monkeypatch):
    import psycopg

    secret = "private-password-not-for-logs"
    monkeypatch.setattr(
        health,
        "settings",
        SimpleNamespace(
            persistence_backend="postgres",
            database_url="postgresql://u:" + secret + "@host/db",
        ),
    )

    def refused(*args, **kwargs):
        raise psycopg.OperationalError(secret)

    monkeypatch.setattr(psycopg, "connect", refused)
    result = health.postgres_health()
    assert result["status"] == "unavailable" and secret not in json.dumps(result)


def test_worker_does_not_start_lanes_or_warm_models_against_old_schema(monkeypatch):
    from report_qa.worker import runner

    monkeypatch.setattr(
        runner,
        "settings",
        SimpleNamespace(persistence_backend="postgres", database_url="unused"),
    )
    monkeypatch.setattr(
        runner, "postgres_health", lambda: health.schema_status(["0018_multiformat"])
    )
    monkeypatch.setattr(
        runner,
        "_supervise_worker_lanes",
        lambda *_: pytest.fail("must not consume jobs"),
    )
    monkeypatch.setattr(
        runner, "warm_up_in_background", lambda: pytest.fail("must not load models")
    )
    monkeypatch.setattr("sys.argv", ["worker"])
    with pytest.raises(RuntimeError, match="DATABASE_SCHEMA_MISMATCH"):
        runner.main()


def test_owner_write_fence_rejects_old_schema_in_the_existing_roundtrip():
    from report_qa.infrastructure.postgres.owner_transaction import lock_owner
    from report_qa.infrastructure.postgres.schema_contract import DatabaseSchemaMismatch
    from uuid import uuid4

    class Connection:
        def execute(self, sql, params):
            assert "FOR NO KEY UPDATE" in sql and "schema_revisions" in sql
            return SimpleNamespace(
                fetchone=lambda: {
                    "id": params[0],
                    "schema_revisions": ["0018_multiformat"],
                }
            )

    with pytest.raises(DatabaseSchemaMismatch):
        lock_owner(Connection(), uuid4())


def test_schema_failure_returns_maintenance_copy_without_database_details():
    from report_qa.api.main import database_schema_error_handler
    from report_qa.infrastructure.postgres.schema_contract import DatabaseSchemaMismatch

    response = database_schema_error_handler(
        None, DatabaseSchemaMismatch(["0018_multiformat"])
    )
    assert response.status_code == 503
    body = json.loads(response.body)
    assert body["detail"]["code"] == "DATABASE_SCHEMA_MISMATCH"
    assert "0018" not in body["detail"]["message"]
    assert (
        body["detail"]["message"]
        == "Ứng dụng đang được cập nhật. Vui lòng thử lại sau."
    )


def test_direct_upload_rejects_old_schema_before_reserving_or_signing(monkeypatch):
    from contextlib import nullcontext
    from uuid import uuid4
    from report_qa.infrastructure.postgres.upload_repository import (
        PostgresUploadRepository,
    )
    from report_qa.infrastructure.postgres.schema_contract import DatabaseSchemaMismatch

    class Connection:
        def transaction(self):
            return nullcontext()

        def execute(self, sql, params):
            assert "FROM users" in sql and "schema_revisions" in sql
            return SimpleNamespace(
                fetchone=lambda: {
                    "is_guest": False,
                    "deleted_at": None,
                    "schema_revisions": ["0018_multiformat"],
                }
            )

    monkeypatch.setattr(
        PostgresUploadRepository, "_connect", lambda _: nullcontext(Connection())
    )
    with pytest.raises(DatabaseSchemaMismatch):
        PostgresUploadRepository("unused").create(
            owner_id=uuid4(),
            project_id=uuid4(),
            session_id=None,
            target_chat_id=None,
            folder_id=None,
            file_name="source.pdf",
            byte_size=100,
            content_type="application/pdf",
            client_sha256=None,
            idempotency_key="schema-gate-test",
        )
