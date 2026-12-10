from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
import pytest
from starlette.requests import Request
from services.backend.tests.integration.test_postgres_jobs_and_library import (
    DATABASE_URL,
    _owner,
    _q,
)
from report_qa.infrastructure.observability import begin_timings, reset_timings

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="needs disposable SOURCELENS_TEST_DATABASE_URL"
)


def prepared(monkeypatch, *, guest=False):
    from report_qa.api import auth

    monkeypatch.setattr(
        auth,
        "settings",
        SimpleNamespace(persistence_backend="postgres", database_url=DATABASE_URL),
    )
    owner = _owner()
    token = "timing-test-" + str(uuid4())
    identifier = uuid4()
    if guest:
        _q(
            "UPDATE users SET is_guest=true,guest_expires_at=now()+interval '1 hour' WHERE id=%s",
            (owner,),
        )
    _q(
        "INSERT INTO auth_sessions(id,user_id,token_hash,expires_at,last_seen_at,created_at) VALUES(%s,%s,%s,now()+interval '1 hour',now()-interval '2 minutes',now()-interval '3 minutes')",
        (identifier, owner, auth._token_hash(token)),
    )
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(b"cookie", (auth.SESSION_COOKIE + "=" + token).encode())],
        }
    )
    return auth, owner, identifier, request


def test_auth_is_one_statement_and_last_seen_is_throttled(monkeypatch):
    auth, owner, identifier, request = prepared(monkeypatch)
    metrics, token = begin_timings()
    try:
        assert auth._user_from_request(request)["id"] == owner
    finally:
        reset_timings(token)
    assert metrics.summary()["sql_calls"] == 1
    first = _q("SELECT last_seen_at FROM auth_sessions WHERE id=%s", (identifier,))[0][
        "last_seen_at"
    ]
    assert first > datetime.now(timezone.utc) - timedelta(seconds=10)
    assert auth._user_from_request(request)["id"] == owner
    assert (
        _q("SELECT last_seen_at FROM auth_sessions WHERE id=%s", (identifier,))[0][
            "last_seen_at"
        ]
        == first
    )


@pytest.mark.parametrize(
    "condition", ["revoked", "session_expired", "deleted_user", "guest_expired"]
)
def test_auth_never_caches_a_revoked_or_expired_account(monkeypatch, condition):
    auth, owner, identifier, request = prepared(
        monkeypatch, guest=condition == "guest_expired"
    )
    assert auth._user_from_request(request)["id"] == owner
    if condition == "revoked":
        _q("UPDATE auth_sessions SET revoked_at=now() WHERE id=%s", (identifier,))
    elif condition == "session_expired":
        _q(
            "UPDATE auth_sessions SET expires_at=now()-interval '1 second' WHERE id=%s",
            (identifier,),
        )
    elif condition == "deleted_user":
        _q("UPDATE users SET deleted_at=now() WHERE id=%s", (owner,))
    else:
        _q(
            "UPDATE users SET guest_expires_at=now()-interval '1 second' WHERE id=%s",
            (owner,),
        )
    assert auth._user_from_request(request) is None


def test_auth_populates_nullable_legacy_last_seen(monkeypatch):
    auth, owner, identifier, request = prepared(monkeypatch)
    _q("UPDATE auth_sessions SET last_seen_at=NULL WHERE id=%s", (identifier,))
    assert auth._user_from_request(request)["id"] == owner
    assert (
        _q("SELECT last_seen_at FROM auth_sessions WHERE id=%s", (identifier,))[0][
            "last_seen_at"
        ]
        is not None
    )
