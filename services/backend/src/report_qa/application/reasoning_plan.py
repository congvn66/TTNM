"""Scoped task-plan validation before any tool is executed."""

from __future__ import annotations

from collections import deque
from copy import deepcopy
from typing import Iterable

from jsonschema import ValidationError

from report_qa.application.prompt_registry import validate_stage_output


class TaskPlanError(ValueError):
    pass


def validate_task_plan(
    payload: dict,
    *,
    allowed_document_versions: Iterable[str],
    allowed_tools: Iterable[str],
) -> dict:
    try:
        validate_stage_output("intent_plan_v1", payload)
    except ValidationError as exc:
        raise TaskPlanError("PLAN_SCHEMA_INVALID") from exc
    if not set(payload["document_versions"]).issubset(set(allowed_document_versions)):
        raise TaskPlanError("PLAN_SCOPE_VIOLATION")
    tools = set(allowed_tools)
    tasks = payload["tasks"]
    by_id = {task["id"]: task for task in tasks}
    if len(by_id) != len(tasks):
        raise TaskPlanError("PLAN_DUPLICATE_TASK")
    if not tasks:
        if payload["final_task"] is not None or not payload["ambiguities"]:
            raise TaskPlanError("PLAN_CLARIFICATION_REQUIRED")
        return {**deepcopy(payload), "execution_order": []}
    outgoing = {key: [] for key in by_id}
    degree = {}
    for task in tasks:
        if task["tool"] not in tools:
            raise TaskPlanError("PLAN_TOOL_NOT_AVAILABLE")
        dependencies = task["depends_on"]
        if len(set(dependencies)) != len(dependencies) or any(
            key not in by_id for key in dependencies
        ):
            raise TaskPlanError("PLAN_DEPENDENCY_INVALID")
        degree[task["id"]] = len(dependencies)
        for dependency in dependencies:
            outgoing[dependency].append(task["id"])
    queue = deque(task["id"] for task in tasks if not degree[task["id"]])
    order = []
    while queue:
        key = queue.popleft()
        order.append(key)
        for child in outgoing[key]:
            degree[child] -= 1
            if degree[child] == 0:
                queue.append(child)
    if len(order) != len(tasks):
        raise TaskPlanError("PLAN_DEPENDENCY_CYCLE")
    ancestors = {}
    for key in order:
        task = by_id[key]
        dependencies = set(task["depends_on"])
        ancestors[key] = dependencies | set().union(
            *(ancestors[parent] for parent in dependencies)
        )
        if any(ref["task_id"] not in ancestors[key] for ref in task["input_refs"]):
            raise TaskPlanError("PLAN_INPUT_NOT_AVAILABLE")
    final = by_id.get(payload["final_task"])
    if final is None or final["tool"] != "compose_answer":
        raise TaskPlanError("PLAN_FINAL_TASK_INVALID")
    if set(order) != ancestors[final["id"]] | {final["id"]}:
        raise TaskPlanError("PLAN_ORPHAN_TASK")
    return {**deepcopy(payload), "execution_order": order}
