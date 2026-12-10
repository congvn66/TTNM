from hashlib import sha256
from scripts.audit_legacy_source_backfill import compare_candidate, run_audit


def source(**overrides):
    return {
        "id": "region",
        "region_key": "p1",
        "page_number": 1,
        "bbox": [0, 0, 1, 1],
        "text_sha256": sha256("Exact source".encode()).hexdigest(),
        **overrides,
    }


def artifact(text="Exact source"):
    return {
        "paragraphs": [
            {
                "paragraph_key": "p1",
                "page_number": 1,
                "bbox": [0, 0, 1, 1],
                "text": text,
            }
        ]
    }


def test_exact_text_and_position_are_required_not_just_a_matching_filename():
    assert compare_candidate([source()], artifact()) == {"verified": 1}
    assert compare_candidate([source()], artifact("Changed source")) == {
        "different_source": 1
    }
    assert compare_candidate([source(page_number=2)], artifact()) == {
        "different_source": 1
    }
    assert compare_candidate([source(region_key="unknown")], artifact()) == {
        "missing_key": 1
    }


def test_ambiguous_duplicate_key_blocks_candidate():
    data = artifact()
    data["paragraphs"].extend(artifact("Conflicting source")["paragraphs"])
    assert compare_candidate([source()], data) == {"ambiguous_key": 1}


def test_numeric_value_status_and_semantics_must_match_exactly():
    data = {
        "evidence_batch": {
            "evidences": [
                {
                    "evidence_key": "p1",
                    "raw_text": "Exact source",
                    "page_number": 1,
                    "bbox": [0, 0, 1, 1],
                    "numeric_value": "100.00",
                    "semantic": {"unit": "VND"},
                }
            ]
        }
    }
    row = source(
        evidence_id="ev",
        value_kind="number",
        raw_value="100",
        data_status="valid",
        semantic={"unit": "VND"},
    )
    assert compare_candidate([row], data) == {"verified": 1}
    assert compare_candidate([{**row, "raw_value": "101"}], data) == {
        "different_source": 1
    }
    assert compare_candidate([{**row, "semantic": {"unit": "USD"}}], data) == {
        "different_source": 1
    }


def test_audit_reports_missing_and_multiple_candidates_without_guessing():
    rows = [
        source(
            extraction_run_id="run",
            document_id="doc",
            document_version_id="version",
            representation_id=None,
            scope="base_document",
            run_status="completed",
        )
    ]
    result = run_audit(
        rows,
        [
            "extractions/unrelated.json",
            "extractions/version.json",
            "extractions/doc.other.json",
        ],
        lambda key: (artifact(), "hash"),
        lambda *args, **kwargs: None,
    )
    assert result["exact_runs"] == 1 and len(result["runs"][0]["candidates"]) == 2
    missing = run_audit(rows, [], lambda key: None, lambda *args, **kwargs: None)
    assert (
        missing["blocked_runs"] == 1
        and missing["runs"][0]["status"] == "requires_source_snapshot_or_manual_mapping"
    )
