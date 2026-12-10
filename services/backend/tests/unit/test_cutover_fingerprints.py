from copy import deepcopy
import pytest
from scripts.audit_cutover_fingerprints import differences


def sample():
    return {
        "schema_revisions": ["0018_multiformat"],
        "schema_sha256": "schema",
        "active_jobs": 0,
        "tables": {"users": {"rows": 24, "sha256": "original"}},
    }


@pytest.mark.parametrize(
    "change",
    [
        "row_count",
        "row_content",
        "table_inventory",
        "schema_revision",
        "schema_definition",
        "active_jobs",
    ],
)
def test_cutover_detects_any_backup_state_change(change):
    expected = sample()
    actual = deepcopy(expected)
    if change == "row_count":
        actual["tables"]["users"]["rows"] += 1
    if change == "row_content":
        actual["tables"]["users"]["sha256"] = "changed"
    if change == "table_inventory":
        actual["tables"]["unexpected"] = {"rows": 0, "sha256": "empty"}
    if change == "schema_revision":
        actual["schema_revisions"] = ["other"]
    if change == "schema_definition":
        actual["schema_sha256"] = "changed"
    if change == "active_jobs":
        actual["active_jobs"] = 1
    assert differences(expected, actual)
    assert not differences(expected, deepcopy(expected))
