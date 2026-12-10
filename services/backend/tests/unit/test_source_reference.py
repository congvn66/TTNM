"""Source resolution reads the exact authorized run, not the active parser."""

from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from types import SimpleNamespace
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from report_qa.api.source_reference import (
    read_source_reference,
    SourceContentUnavailable,
)
from report_qa.infrastructure.object_storage import ObjectDownload


def fixture():
    source = {
        "schema_version": 1,
        "id": str(uuid4()),
        "document_version_id": str(uuid4()),
        "representation_id": str(uuid4()),
        "item_ref": "#/legacy_regions/chart-point",
        "kind": "chart_element",
        "selector": {"type": "whole_item"},
        "origins": [{"type": "pdf_region", "page": 7, "bbox": [0.1, 0.2, 0.3, 0.4]}],
        "text": "Revenue 120",
        "label": "Chart evidence",
        "source_format": "pdf",
    }
    body = json.dumps({"source_regions": [source]}, separators=(",", ":")).encode()
    reference = {
        "region": {**source, "text": ""},
        "status": "ready",
        "artifact_storage_key": "extractions/separate-chart.json",
        "artifact_sha256": sha256(body).hexdigest(),
    }
    return source, body, reference


class Storage:
    def __init__(self, body):
        self.body = body
        self.streams = []
        self.keys = []

    def open_download(self, key):
        self.keys.append(key)
        stream = BytesIO(self.body)
        self.streams.append(stream)
        return ObjectDownload(stream, len(self.body))


def test_verified_chart_source_returns_contract_without_storage_key():
    source, body, reference = fixture()
    storage = Storage(body)
    result = read_source_reference(reference, storage)
    assert result == {**source, "source_offset": None}
    assert storage.keys == [reference["artifact_storage_key"]]
    assert all(stream.closed for stream in storage.streams)
    assert "artifact_storage_key" not in result


@pytest.mark.parametrize(
    "field",
    [
        "id",
        "document_version_id",
        "representation_id",
        "item_ref",
        "origins",
        "selector",
    ],
)
def test_conflicting_source_identity_or_locator_is_rejected(field):
    source, body, reference = fixture()
    reference = deepcopy(reference)
    reference["region"][field] = "conflicting"
    with pytest.raises(SourceContentUnavailable):
        read_source_reference(reference, Storage(body))


def test_source_hash_and_budget_are_checked_and_body_is_closed():
    source, body, reference = fixture()
    for changed, budget in (
        ({**reference, "artifact_sha256": "0" * 64}, len(body) + 1),
        (reference, 1),
    ):
        storage = Storage(body)
        with pytest.raises(SourceContentUnavailable):
            read_source_reference(changed, storage, max_bytes=budget)
        assert all(stream.closed for stream in storage.streams)


def test_ambiguous_duplicate_source_id_is_rejected():
    source, _, reference = fixture()
    body = json.dumps({"source_regions": [source, source]}).encode()
    reference["artifact_sha256"] = sha256(body).hexdigest()
    with pytest.raises(SourceContentUnavailable):
        read_source_reference(reference, Storage(body))


def test_http_citation_can_read_completed_chart_when_base_reading_is_unavailable(
    monkeypatch,
):
    from report_qa.api import main

    source, body, reference = fixture()
    sid, did = str(uuid4()), str(uuid4())
    owner = uuid4()
    monkeypatch.setattr(main, "postgres_runtime", True)
    monkeypatch.setattr(main, "uses_remote_object_storage", lambda: True)
    monkeypatch.setattr(main, "owner_id_for_request", lambda request: owner)
    monkeypatch.setattr(
        main,
        "get_document",
        lambda *args: {
            "id": did,
            "version_id": source["document_version_id"],
            "source_format": "pdf",
            "extraction_status": "failed",
        },
    )
    seen = []

    def resolve(**kwargs):
        seen.append(kwargs)
        return reference

    monkeypatch.setattr(
        main,
        "_runtime_for_owner",
        lambda identifier: SimpleNamespace(source_region_reference=resolve),
    )
    monkeypatch.setattr(main, "object_storage", Storage(body))
    monkeypatch.setattr(
        main,
        "_load_extraction_artifact",
        lambda *args: pytest.fail("Do not load active base reading"),
    )
    result = TestClient(main.app).get(
        f"/api/v1/sessions/{sid}/documents/{did}/source-regions/{source['id']}"
    )
    assert result.status_code == 200 and result.json()["text"] == source["text"]
    assert result.headers["cache-control"] == "private, no-store"
    assert len(seen) == 1
    reference["artifact_sha256"] = "0" * 64
    result = TestClient(main.app).get(
        f"/api/v1/sessions/{sid}/documents/{did}/source-regions/{source['id']}"
    )
    assert (
        result.status_code == 503
        and result.json()["detail"]["code"] == "SOURCE_CONTENT_UNAVAILABLE"
    )


@pytest.mark.parametrize("kind", ["number", "paragraph"])
def test_legacy_pdf_source_is_derived_from_exact_run_and_origin(kind):
    from uuid import uuid5

    run_id = uuid4()
    source, _, reference = fixture()
    key = "revenue"
    source.update(id=str(uuid5(run_id, "region:" + key)), kind="paragraph")
    source["item_ref"] = "#/legacy_regions/" + source["id"]
    source["origins"] = [
        {"type": "pdf_region", "page": 1, "bbox": [0.1, 0.2, 0.3, 0.4]}
    ]
    reference["region"] = {**source, "text": ""}
    reference["extraction_run_id"] = str(run_id)
    item = {"page_number": 1, "bbox": [0.1, 0.2, 0.3, 0.4]}
    artifact = {"evidence_batch": {"extraction_run_id": str(uuid4()), "evidences": []}}
    if kind == "number":
        artifact["evidence_batch"]["evidences"] = [
            {**item, "evidence_key": key, "source_type": "text", "raw_text": "120"}
        ]
    else:
        artifact["paragraphs"] = [{**item, "paragraph_key": key, "text": "120"}]
    body = json.dumps(artifact).encode()
    reference["artifact_sha256"] = sha256(body).hexdigest()
    assert read_source_reference(reference, Storage(body))["text"] == "120"
    reference["region"]["origins"] = [
        {"type": "pdf_region", "page": 99, "bbox": [0.1, 0.2, 0.3, 0.4]}
    ]
    with pytest.raises(SourceContentUnavailable):
        read_source_reference(reference, Storage(body))


@pytest.mark.parametrize("stage", ["open", "body"])
def test_interrupted_source_stream_has_stable_error_and_closes_body(stage):
    source, body, reference = fixture()

    class Interrupted(BytesIO):
        def read(self, size=-1):
            raise ConnectionResetError("private-url")

    opened = []

    class InterruptedStorage:
        def open_download(self, key):
            if stage == "open":
                raise ConnectionResetError("private-url")
            stream = Interrupted(body)
            opened.append(stream)
            return ObjectDownload(stream, len(body))

    with pytest.raises(SourceContentUnavailable, match="^SOURCE_CONTENT_UNAVAILABLE$"):
        read_source_reference(reference, InterruptedStorage())
    assert all(stream.closed for stream in opened)


def test_active_artifact_returns_verified_source_ordinal_for_native_navigation():
    source, _, reference = fixture()
    earlier = {**source, "id": str(uuid4())}
    body = json.dumps({"source_regions": [earlier, source]}).encode()
    digest = sha256(body).hexdigest()
    reference["artifact_sha256"] = digest
    result = read_source_reference(
        reference, Storage(body), active_artifact_sha256=digest
    )
    assert result["source_offset"] == 1
    assert result["id"] == source["id"]


def test_historical_artifact_does_not_supply_an_ordinal_for_the_active_reading():
    source, body, reference = fixture()
    result = read_source_reference(
        reference, Storage(body), active_artifact_sha256="f" * 64
    )
    assert result["source_offset"] is None


def test_active_digest_never_bypasses_artifact_integrity_validation():
    _, body, reference = fixture()
    with pytest.raises(SourceContentUnavailable):
        read_source_reference(
            reference,
            Storage(body + b" "),
            active_artifact_sha256=reference["artifact_sha256"],
        )


@pytest.mark.parametrize("active", [True, False])
def test_http_native_ordinal_is_bound_to_the_ready_active_artifact(monkeypatch, active):
    from report_qa.api import main

    source, _, reference = fixture()
    source.update(
        source_format="markdown",
        kind="paragraph",
        origins=[
            {"type": "md_span", "line_start": 1, "line_end": 1, "heading_path": []}
        ],
    )
    body = json.dumps({"source_regions": [source]}).encode()
    reference["region"] = {**source, "text": ""}
    reference["artifact_sha256"] = sha256(body).hexdigest()
    sid, did = str(uuid4()), str(uuid4())
    monkeypatch.setattr(main, "postgres_runtime", True)
    monkeypatch.setattr(main, "uses_remote_object_storage", lambda: True)
    monkeypatch.setattr(main, "owner_id_for_request", lambda request: uuid4())
    monkeypatch.setattr(
        main,
        "get_document",
        lambda *args: {
            "id": did,
            "version_id": source["document_version_id"],
            "source_format": "markdown",
            "extraction_status": "ready" if active else "failed",
            "extraction_sha256": reference["artifact_sha256"],
        },
    )
    monkeypatch.setattr(
        main,
        "_runtime_for_owner",
        lambda owner: SimpleNamespace(
            source_region_reference=lambda **kwargs: reference
        ),
    )
    monkeypatch.setattr(main, "object_storage", Storage(body))
    result = TestClient(main.app).get(
        f"/api/v1/sessions/{sid}/documents/{did}/source-regions/{source['id']}"
    )
    assert result.status_code == 200
    assert result.json()["source_offset"] == (0 if active else None)
    assert "artifact_storage_key" not in result.json()
