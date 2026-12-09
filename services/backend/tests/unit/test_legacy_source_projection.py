"""The preservation projection keeps old bindings and never mutates a parse."""

from copy import deepcopy
from uuid import uuid4
from scripts.rehearse_legacy_source_backfill import project_artifact, source_projection


def prepared():
    run = {
        "id": uuid4(),
        "document_version_id": uuid4(),
        "source_format": "pdf",
        "scope": "base_document",
        "representation_id": uuid4(),
    }
    row = {
        "id": uuid4(),
        "document_version_id": run["document_version_id"],
        "source_format": "pdf",
        "region_key": "p1",
        "region_type": "paragraph",
        "page_number": 1,
        "bbox": [0, 0, 1, 1],
        "selector": {"type": "pdf_region", "page": 1, "bbox": [0, 0, 1, 1]},
        "origins": [{"type": "pdf_region", "page": 1, "bbox": [0, 0, 1, 1]}],
        "extracted_text": "Nội dung nguồn gốc",
        "meta": {"label": "Nguồn cũ"},
    }
    return run, row


def test_legacy_selector_is_adapted_without_mutating_stored_binding():
    run, row = prepared()
    before = deepcopy(row)
    source = source_projection(row, run["representation_id"])
    assert (
        source["selector"] == {"type": "whole_item"}
        and source["origins"] == row["origins"]
    )
    assert source["text"] == row["extracted_text"] and row == before


def test_projection_preserves_uncited_parser_regions_and_utf8():
    run, row = prepared()
    extra = {"id": str(uuid4()), "text": "Uncited parser content"}
    base = {
        "pages": [{"page": 1, "text": "Full page"}],
        "source_regions": [extra],
        "evidence_batch": {"evidences": []},
    }
    before = deepcopy(base)
    representation, artifact = project_artifact(
        run,
        [row],
        base=base,
        selected={"key": "original", "sha256": "a" * 64},
        backup_sha256="b" * 64,
    )
    assert representation == run["representation_id"] and base == before
    assert extra in artifact["source_regions"] and artifact["pages"] == base["pages"]
    assert artifact["legacy_regions"][str(row["id"])]["text"] == "Nội dung nguồn gốc"
    assert (
        artifact["manifest"]["legacy_source_backfill"]["coverage"]
        == "verified_existing_reading"
    )


def test_missing_artifact_is_labeled_preservation_only_without_fake_page_reading():
    run, row = prepared()
    _, artifact = project_artifact(run, [row], backup_sha256="b" * 64)
    assert artifact["pages"] == [] and artifact["paragraphs"] == []
    assert (
        artifact["manifest"]["legacy_source_backfill"]["coverage"]
        == "stored_regions_only"
    )
