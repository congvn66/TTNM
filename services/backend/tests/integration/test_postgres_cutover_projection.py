"""SQL cutover comparison preserves answers, calculations and every citation locator."""

import pytest
from services.backend.tests.integration.test_postgres_jobs_and_library import (
    DATABASE_URL,
)

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="needs disposable SOURCELENS_TEST_DATABASE_URL"
)


def test_cutover_history_projection_only_removes_source_copies():
    import psycopg
    from psycopg.rows import dict_row
    from psycopg.types.json import Jsonb
    from scripts.atomic_data_cutover import install_history_normalizer

    answer = {
        "text": "Answer text stays",
        "value": "42.000000000000000001",
        "claims": [
            {
                "text": "Claim stays",
                "citations": [
                    {
                        "source_region_id": "original-id",
                        "quote": "source copy",
                        "page": 7,
                        "selector": {"type": "whole_item"},
                        "bbox": [0, 0, 1, 1],
                    }
                ],
            }
        ],
        "calculation": {"formula": "a+b", "value": "42.000000000000000001"},
        "references": [
            {
                "source_region_id": "nested-id",
                "source": {"raw_text": "duplicate", "item_ref": "#/cells/A1"},
            }
        ],
    }
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as c:
        install_history_normalizer(c)
        result = c.execute(
            "SELECT pg_temp.cutover_source_projection(%s::jsonb) AS result",
            (Jsonb(answer),),
        ).fetchone()["result"]
        assert result["text"] == answer["text"] and result["value"] == answer["value"]
        assert result["calculation"] == answer["calculation"]
        assert result["claims"][0]["text"] == "Claim stays"
        citation = result["claims"][0]["citations"][0]
        assert citation == {
            "source_region_id": "original-id",
            "page": 7,
            "selector": {"type": "whole_item"},
            "bbox": [0, 0, 1, 1],
        }
        assert result["references"] == [
            {"source_region_id": "nested-id", "source": {"item_ref": "#/cells/A1"}}
        ]
        # A changed claim or exact numeric result must change the comparison.
        for changed in (
            {**answer, "text": "Changed answer"},
            {**answer, "value": "43"},
        ):
            actual = c.execute(
                "SELECT pg_temp.cutover_source_projection(%s::jsonb) AS result",
                (Jsonb(changed),),
            ).fetchone()["result"]
            assert actual != result
        c.rollback()
