from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient


def test_foreign_origin_is_rejected_before_a_library_mutation():
    from report_qa.api.main import app

    response = TestClient(app).post(
        "/api/v1/projects",
        headers={"Origin": "https://untrusted.example.invalid"},
        json={"name": "Must never be created"},
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CSRF_ORIGIN_REJECTED"
    assert response.headers["X-Trace-Id"]


@pytest.mark.parametrize("command", ["cancel_job", "retry_job"])
def test_unknown_or_foreign_jobs_are_404_before_mutation(monkeypatch, command):
    from report_qa.api import jobs

    class Queue:
        def get(self, **kwargs):
            return None

        def cancel(self, **kwargs):
            raise AssertionError("must not mutate foreign job")

        def retry(self, **kwargs):
            raise AssertionError("must not mutate foreign job")

    monkeypatch.setattr(jobs, "queue", Queue)
    monkeypatch.setattr(jobs, "owner_id_for_request", lambda request: uuid4())
    with pytest.raises(HTTPException) as failure:
        getattr(jobs, command)(uuid4(), None)
    assert failure.value.status_code == 404


def test_quota_failure_has_a_stable_actionable_http_response():
    import json
    from report_qa.api import main
    from report_qa.infrastructure.postgres.guest_quota import GuestQuotaExceeded

    response = main.guest_quota_error_handler(None, GuestQuotaExceeded())
    assert response.status_code == 429
    assert json.loads(response.body)["detail"]["code"] == "GUEST_UPLOAD_LIMIT"
