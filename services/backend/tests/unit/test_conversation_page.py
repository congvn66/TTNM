from copy import deepcopy
from uuid import uuid4
from fastapi.testclient import TestClient
from report_qa.api.conversation import local_conversation_page


def messages():
    result = []
    for i in range(5):
        result.extend(
            [
                {"id": f"q{i}", "role": "user", "body": "Question"},
                {
                    "id": f"a{i}",
                    "role": "assistant",
                    "document_id": "doc",
                    "reply_to_message_id": f"q{i}",
                    "body": "Answer",
                },
            ]
        )
    return result


def test_offline_pagination_and_watch_do_not_mutate_catalog():
    rows = messages()
    before = deepcopy(rows)
    page = local_conversation_page(rows, "doc", limit=2, watch_ids=["a0"])
    assert [m["id"] for m in page["messages"]] == ["q0", "a0", "q3", "a3", "q4", "a4"]
    assert page["has_more"] and page["next_before_sequence"] == 7
    older = local_conversation_page(rows, "doc", limit=2, before_sequence=7)
    assert [m["id"] for m in older["messages"]] == ["q1", "a1", "q2", "a2"]
    assert rows == before


def test_conversation_openapi_contract_and_query_bounds():
    from report_qa.api.main import app

    client = TestClient(app)
    operation = client.get("/openapi.json").json()["paths"][
        "/api/v1/sessions/{session_id}/messages"
    ]["get"]
    assert {p["name"] for p in operation["parameters"]} >= {
        "document_id",
        "limit",
        "before_sequence",
        "watch_ids",
    }
    url = f"/api/v1/sessions/{uuid4()}/messages?document_id={uuid4()}"
    for tail in (
        "&after_sequence=-1",
        "&before_sequence=2&after_sequence=1",
        "&limit=0",
        "&limit=101",
        "&before_sequence=0",
        "&before_sequence=999999999999999999999999",
        "&watch_ids=bad-uuid",
    ):
        assert client.get(url + tail).status_code == 422
    assert (
        client.get(
            url + "".join("&watch_ids=" + str(uuid4()) for _ in range(21))
        ).status_code
        == 422
    )


def test_offline_forward_cursor_is_ascending_and_keeps_watch_pair():
    result = local_conversation_page(
        messages(), "doc", limit=2, after_sequence=3, watch_ids=["a0"]
    )
    assert [m["id"] for m in result["messages"]] == ["q0", "a0", "q2", "a2", "q3", "a3"]
    assert (
        result["direction"] == "newer"
        and result["has_more"]
        and result["latest_sequence"] == 7
    )
    assert result["next_before_sequence"] is None
