from copy import deepcopy
import hashlib
import json
from uuid import uuid4

import pytest
from jsonschema import ValidationError
from report_qa.application.prompt_registry import (
    prompt_bundle,
    prompt_stage,
    validate_stage_output,
)
from report_qa.application.reasoning_plan import TaskPlanError, validate_task_plan

VERSION = str(uuid4())
TOOLS = {"read_source", "read_table", "calculate", "compose_answer", "verify_answer"}


def task(key, tool, dependencies=(), refs=()):
    return {
        "id": key,
        "tool": tool,
        "instructions": "Tác vụ theo nguồn đã được phép",
        "depends_on": list(dependencies),
        "input_refs": [{"task_id": ref, "path": ["result"]} for ref in refs],
    }


def plan():
    return {
        "schema_version": 1,
        "intent_summary": "Đối chiếu hai kỳ, tính tăng trưởng rồi giải thích",
        "document_versions": [VERSION],
        "ambiguities": [],
        "requested_outputs": ["text", "table", "chart"],
        "tasks": [
            task("read", "read_source"),
            task("table", "read_table", ["read"], ["read"]),
            task("calc", "calculate", ["table"], ["table"]),
            task("answer", "compose_answer", ["calc"], ["calc", "read"]),
        ],
        "final_task": "answer",
    }


def validate(value):
    return validate_task_plan(
        value, allowed_document_versions=[VERSION], allowed_tools=TOOLS
    )


def test_complex_plan_is_topologically_sorted_and_never_mutates_model_input():
    raw = plan()
    before = deepcopy(raw)
    raw["tasks"] = list(reversed(raw["tasks"]))
    result = validate(raw)
    assert result["execution_order"] == ["read", "table", "calc", "answer"]
    assert "execution_order" not in raw
    result["tasks"][0]["instructions"] = "changed"
    assert raw["tasks"][0]["instructions"] != "changed"
    assert before["document_versions"] == raw["document_versions"]


@pytest.mark.parametrize(
    "mutate,code",
    [
        (lambda p: p.update(document_versions=[str(uuid4())]), "PLAN_SCOPE_VIOLATION"),
        (lambda p: p["tasks"].append(deepcopy(p["tasks"][0])), "PLAN_DUPLICATE_TASK"),
        (lambda p: p["tasks"][0].update(tool="read_chart"), "PLAN_TOOL_NOT_AVAILABLE"),
        (
            lambda p: p["tasks"][0].update(depends_on=["missing"]),
            "PLAN_DEPENDENCY_INVALID",
        ),
        (
            lambda p: p["tasks"][1].update(depends_on=["read", "read"]),
            "PLAN_DEPENDENCY_INVALID",
        ),
        (lambda p: p["tasks"][0].update(depends_on=["calc"]), "PLAN_DEPENDENCY_CYCLE"),
        (
            lambda p: p["tasks"][0].update(
                input_refs=[{"task_id": "answer", "path": []}]
            ),
            "PLAN_INPUT_NOT_AVAILABLE",
        ),
        (lambda p: p.update(final_task="calc"), "PLAN_FINAL_TASK_INVALID"),
        (
            lambda p: p["tasks"].append(task("orphan", "read_source")),
            "PLAN_ORPHAN_TASK",
        ),
        (lambda p: p.update(tasks=[], final_task=None), "PLAN_CLARIFICATION_REQUIRED"),
        (lambda p: p.update(owner_id="attacker"), "PLAN_SCHEMA_INVALID"),
        (
            lambda p: p.update(document_versions=["not-a-version"]),
            "PLAN_SCHEMA_INVALID",
        ),
    ],
)
def test_invalid_scope_tool_graph_and_shape_never_become_an_executable_plan(
    mutate, code
):
    value = plan()
    mutate(value)
    with pytest.raises(TaskPlanError, match=code):
        validate(value)


def test_explicit_clarification_has_no_executable_tasks():
    value = plan()
    value.update(
        tasks=[],
        final_task=None,
        ambiguities=["So sánh quý này với quý trước hay cùng kỳ?"],
    )
    assert validate(value)["execution_order"] == []


def test_schema_copy_cannot_mutate_cached_validation_or_prompt_hash():
    stage = prompt_stage("intent_plan_v1")
    schema = stage.output_schema
    schema["additionalProperties"] = True
    schema["required"].clear()
    assert prompt_stage("intent_plan_v1").output_schema["additionalProperties"] is False
    assert stage.sha256 == hashlib.sha256(stage.text.encode("utf8")).hexdigest()
    with pytest.raises(ValidationError):
        validate_stage_output("intent_plan_v1", {"owner_id": "attacker"})
    assert "\n\n" in stage.text and "OUTPUT_SCHEMA\n{" in stage.text


@pytest.mark.parametrize(
    "name", ["../scope_policy_v1", "unknown", "prompts/native_answer_v2.md"]
)
def test_prompt_paths_are_an_allowlist_not_user_provided_resource_paths(name):
    with pytest.raises(ValueError, match="PROMPT_.*_UNKNOWN"):
        prompt_bundle(name)
    with pytest.raises(ValueError, match="PROMPT_.*_UNKNOWN"):
        prompt_stage(name)


def test_runtime_bundles_are_versioned_and_keep_one_action_protocol():
    pdf = prompt_bundle("pdf_tools_v2")
    native = prompt_bundle("native_answer_v2")
    assert (
        pdf.version == 2
        and pdf.metadata()["prompt_sha256"]
        == hashlib.sha256(pdf.text.encode()).hexdigest()
    )
    assert all(
        name in pdf.fragments
        for name in (
            "table_understanding_v1",
            "calculation_tool_v1",
            "answer_verify_v1",
        )
    )
    assert '"action":"python"' in pdf.text and '"action":"answer"' in pdf.text
    assert '"sections"' in native.text and "source_region_id" in native.text
    assert "BẢNG LÀ CẤU TRÚC HAI CHIỀU" in native.text


def test_visual_proposal_schema_accepts_refs_and_refuses_literal_values_and_remote_datasets():
    value = {
        "schema_version": 2,
        "blocks": [
            {
                "type": "chart",
                "id": "growth",
                "title": "Doanh thu",
                "kind": "bar",
                "source_refs": ["ev-q1"],
                "series": [
                    {
                        "id": "revenue",
                        "label": "Doanh thu",
                        "mark": "bar",
                        "axis": "left",
                        "unit_ref": None,
                        "points": [
                            {
                                "category": "Q1",
                                "value_ref": {"type": "evidence", "id": "ev-q1"},
                            }
                        ],
                    }
                ],
            }
        ],
    }
    validate_stage_output("answer_compose_v1", value)
    bad = deepcopy(value)
    bad["blocks"][0]["series"][0]["points"][0] = {"category": "Q1", "value": 120}
    with pytest.raises(ValidationError):
        validate_stage_output("answer_compose_v1", bad)
    bad = deepcopy(value)
    bad["blocks"][0]["dataset_url"] = "https://untrusted.invalid/data.json"
    with pytest.raises(ValidationError):
        validate_stage_output("answer_compose_v1", bad)
    bad = deepcopy(value)
    bad["blocks"][0]["html"] = "<script>alert(1)</script>"
    with pytest.raises(ValidationError):
        validate_stage_output("answer_compose_v1", bad)


def test_runtime_defaults_to_short_protocol_compatible_prompt_and_logs_actual_profile(
    monkeypatch,
):
    from report_qa.application.prompt_registry import answer_prompt

    monkeypatch.delenv("REPORT_QA_PROMPT_PROFILE", raising=False)
    stable = answer_prompt("pdf")
    assert stable.id == "pdf_runtime_stable_v1" and len(stable.text) < 6000
    assert len(answer_prompt("native").text) < 1600
    monkeypatch.setenv("REPORT_QA_PROMPT_PROFILE", "experimental")
    experimental = answer_prompt("pdf")
    assert experimental.id == "pdf_tools_v2" and experimental.sha256 != stable.sha256
    monkeypatch.setenv("REPORT_QA_PROMPT_PROFILE", "typo")
    with pytest.raises(ValueError, match="PROMPT_PROFILE_UNKNOWN"):
        answer_prompt("pdf")
