"""Versioned, packaged prompts. Cached canonical schemas never escape as mutable objects."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from types import MappingProxyType

from jsonschema import Draft202012Validator, FormatChecker

STAGES = MappingProxyType(
    {
        "intent_plan_v1": "reasoning-task-plan-v1.schema.json",
        "answer_compose_v1": "answer-artifacts-v2.schema.json",
        "native_source_select_v1": "native-source-selection-v1.schema.json",
    }
)
FRAGMENTS = frozenset(
    {
        "pdf_runtime_stable_v1",
        "native_runtime_stable_v1",
        "scope_policy_v1",
        "document_context_v1",
        "chart_tool_v1",
        "calculation_tool_v1",
        "grounded_answer_v1",
        "clarification_tool_v1",
        "reasoning_workflow_v1",
        "table_understanding_v1",
        "answer_verify_v1",
        "native_grounded_answer_v1",
        "native_range_select_v1",
        "native_source_select_v1",
        *STAGES,
    }
)
BUNDLES = MappingProxyType(
    {
        "pdf_runtime_stable_v1": ("pdf_runtime_stable_v1",),
        "native_runtime_stable_v1": ("native_runtime_stable_v1",),
        "pdf_tools_v2": (
            "scope_policy_v1",
            "document_context_v1",
            "reasoning_workflow_v1",
            "table_understanding_v1",
            "chart_tool_v1",
            "calculation_tool_v1",
            "grounded_answer_v1",
            "clarification_tool_v1",
            "answer_verify_v1",
        ),
        "native_answer_v2": (
            "scope_policy_v1",
            "table_understanding_v1",
            "native_grounded_answer_v1",
        ),
        "native_range_v2": ("scope_policy_v1", "native_range_select_v1"),
    }
)


@dataclass(frozen=True, slots=True)
class PromptStage:
    id: str
    version: int
    text: str
    sha256: str
    _schema_json: str | None = None
    fragments: tuple[str, ...] = ()

    @property
    def output_schema(self) -> dict | None:
        # A caller may adapt a schema for a provider without mutating the cached validator.
        return json.loads(self._schema_json) if self._schema_json else None

    def metadata(self) -> dict:
        return {
            "prompt_id": self.id,
            "prompt_version": self.version,
            "prompt_sha256": self.sha256,
        }


@lru_cache(maxsize=32)
def _fragment(stage_id: str) -> str:
    if stage_id not in FRAGMENTS:
        raise ValueError("PROMPT_STAGE_UNKNOWN")
    return (
        files("report_qa.resources")
        .joinpath(f"prompts/{stage_id}.md")
        .read_text(encoding="utf-8")
        .strip()
    )


@lru_cache(maxsize=8)
def prompt_stage(stage_id: str) -> PromptStage:
    if stage_id not in STAGES:
        raise ValueError("PROMPT_STAGE_UNKNOWN")
    schema = json.loads(
        files("report_qa.resources")
        .joinpath(STAGES[stage_id])
        .read_text(encoding="utf-8")
    )
    Draft202012Validator.check_schema(schema)
    canonical = json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
    text = "\n\n".join(
        (
            _fragment("scope_policy_v1"),
            _fragment(stage_id),
            "OUTPUT_SCHEMA\n" + canonical,
        )
    )
    return PromptStage(
        stage_id,
        1,
        text,
        hashlib.sha256(text.encode("utf-8")).hexdigest(),
        canonical,
        ("scope_policy_v1", stage_id),
    )


@lru_cache(maxsize=8)
def prompt_bundle(bundle_id: str) -> PromptStage:
    if bundle_id not in BUNDLES:
        raise ValueError("PROMPT_BUNDLE_UNKNOWN")
    fragments = BUNDLES[bundle_id]
    text = "\n\n".join(f"## {stage}\n{_fragment(stage)}" for stage in fragments)
    return PromptStage(
        bundle_id,
        2 if bundle_id.endswith("v2") else 1,
        text,
        hashlib.sha256(text.encode("utf-8")).hexdigest(),
        fragments=fragments,
    )


def validate_stage_output(stage_id: str, payload: dict) -> None:
    canonical = prompt_stage(stage_id)._schema_json
    Draft202012Validator(
        json.loads(canonical), format_checker=FormatChecker()
    ).validate(payload)


def answer_prompt(channel: str) -> PromptStage:
    """Opt in to experimental instructions; protocol-compatible prompts are the default.

    Read at the turn boundary, not once at module import. The selected hash is
    recorded with the answer so a rollout can be compared or rolled back.
    """
    if channel not in {"pdf", "native"}:
        raise ValueError("PROMPT_CHANNEL_UNKNOWN")
    profile = os.getenv("REPORT_QA_PROMPT_PROFILE", "stable").strip().lower()
    if profile not in {"stable", "experimental"}:
        raise ValueError("PROMPT_PROFILE_UNKNOWN")
    names = (
        {"pdf": "pdf_tools_v2", "native": "native_answer_v2"}
        if profile == "experimental"
        else {"pdf": "pdf_runtime_stable_v1", "native": "native_runtime_stable_v1"}
    )
    return prompt_bundle(names[channel])
