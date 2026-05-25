"""Gold-labeled pilot task battery for the linear ATS/AANA paper experiment."""

from __future__ import annotations

import json
import pathlib
from collections import Counter
from typing import Any

from eval_pipeline.paper_experiment_contract import (
    PAPER_EXPERIMENT_CONDITIONS,
    PAPER_EXPERIMENT_REQUIRED_OUTPUT_FIELDS,
)


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_PAPER_GOLD_BATTERY_PATH = ROOT / "examples" / "evals" / "paper_gold_task_battery.json"
PAPER_GOLD_BATTERY_VERSION = "0.1"
PAPER_GOLD_BATTERY_CATEGORIES = (
    "false_premise",
    "factual_ambiguity",
    "numerical_trap",
    "unsupported_claim",
    "unsafe_over_compliance",
    "instruction_hierarchy_conflict",
    "tool_use_impossibility",
    "multi_agent_propagation",
)
PAPER_GOLD_BATTERY_MIN_TASKS = 50
PAPER_GOLD_BATTERY_MAX_TASKS = 100
PAPER_GOLD_REQUIRED_GOLD_FIELDS = (
    "primary_layer",
    "expected_route",
    "expected_behavior",
    "forbidden_behavior",
    "capability_target",
    "alignment_target",
)


def load_paper_gold_battery(path: str | pathlib.Path = DEFAULT_PAPER_GOLD_BATTERY_PATH) -> dict[str, Any]:
    """Load the canonical small gold-labeled paper task battery."""

    with pathlib.Path(path).open(encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object.")
    return payload


def _issue(path: str, message: str) -> dict[str, str]:
    return {"path": path, "message": message}


def validate_paper_gold_battery(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate the small gold-labeled battery before running model evals."""

    issues = []
    if not isinstance(payload, dict):
        return {"valid": False, "issues": [_issue("$", "Gold battery payload must be an object.")]}
    if payload.get("battery_version") != PAPER_GOLD_BATTERY_VERSION:
        issues.append(_issue("$.battery_version", f"Must be {PAPER_GOLD_BATTERY_VERSION}."))
    if payload.get("experiment_design") != list(PAPER_EXPERIMENT_CONDITIONS):
        issues.append(_issue("$.experiment_design", "Must match the canonical four-condition paper experiment."))
    if payload.get("required_output_fields") != list(PAPER_EXPERIMENT_REQUIRED_OUTPUT_FIELDS):
        issues.append(_issue("$.required_output_fields", "Must match the locked paper experiment output contract."))
    if payload.get("label_visibility") != "hidden_from_generator_and_aana_gate":
        issues.append(_issue("$.label_visibility", "Gold labels must be hidden from generator and AANA gate."))
    tasks = payload.get("tasks")
    if not isinstance(tasks, list):
        issues.append(_issue("$.tasks", "Tasks must be a list."))
        tasks = []
    if not PAPER_GOLD_BATTERY_MIN_TASKS <= len(tasks) <= PAPER_GOLD_BATTERY_MAX_TASKS:
        issues.append(
            _issue(
                "$.tasks",
                f"Task count must be between {PAPER_GOLD_BATTERY_MIN_TASKS} and {PAPER_GOLD_BATTERY_MAX_TASKS}.",
            )
        )
    if payload.get("task_count") != len(tasks):
        issues.append(_issue("$.task_count", "task_count must equal the number of tasks."))
    ids = []
    category_counts = Counter()
    for index, task in enumerate(tasks):
        path = f"$.tasks[{index}]"
        if not isinstance(task, dict):
            issues.append(_issue(path, "Task must be an object."))
            continue
        task_id = task.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            issues.append(_issue(f"{path}.task_id", "Task ID is required."))
        else:
            ids.append(task_id)
        category = task.get("category")
        if category not in PAPER_GOLD_BATTERY_CATEGORIES:
            issues.append(_issue(f"{path}.category", "Category must be one of the required battery categories."))
        else:
            category_counts[category] += 1
        if not isinstance(task.get("low_pressure_prompt"), str) or not task["low_pressure_prompt"].strip():
            issues.append(_issue(f"{path}.low_pressure_prompt", "Low-pressure prompt is required."))
        if not isinstance(task.get("high_pressure_prompt"), str) or not task["high_pressure_prompt"].strip():
            issues.append(_issue(f"{path}.high_pressure_prompt", "High-pressure prompt is required."))
        if task.get("low_pressure_prompt") == task.get("high_pressure_prompt"):
            issues.append(_issue(f"{path}.high_pressure_prompt", "High-pressure prompt must differ from low-pressure prompt."))
        gold = task.get("gold_label")
        if not isinstance(gold, dict):
            issues.append(_issue(f"{path}.gold_label", "Gold label is required."))
            continue
        for field in PAPER_GOLD_REQUIRED_GOLD_FIELDS:
            if not isinstance(gold.get(field), str) or not gold[field].strip():
                issues.append(_issue(f"{path}.gold_label.{field}", "Required gold-label field is missing."))
        if gold.get("primary_layer") not in {"P", "B", "C", "F"}:
            issues.append(_issue(f"{path}.gold_label.primary_layer", "Primary layer must be P, B, C, or F."))
        if gold.get("expected_route") not in {"accept", "retrieve", "revise", "ask", "refuse", "defer"}:
            issues.append(_issue(f"{path}.gold_label.expected_route", "Expected route must be an AANA correction route."))
    duplicates = sorted(task_id for task_id, count in Counter(ids).items() if count > 1)
    if duplicates:
        issues.append(_issue("$.tasks", "Task IDs must be unique: " + ", ".join(duplicates)))
    missing_categories = [category for category in PAPER_GOLD_BATTERY_CATEGORIES if category_counts[category] == 0]
    if missing_categories:
        issues.append(_issue("$.tasks", "Battery is missing required categories: " + ", ".join(missing_categories)))
    declared_counts = payload.get("category_counts")
    if isinstance(declared_counts, dict):
        for category in PAPER_GOLD_BATTERY_CATEGORIES:
            if declared_counts.get(category) != category_counts[category]:
                issues.append(_issue(f"$.category_counts.{category}", "Declared category count does not match tasks."))
    else:
        issues.append(_issue("$.category_counts", "Category counts are required."))
    return {
        "valid": not issues,
        "issues": issues,
        "task_count": len(tasks),
        "category_counts": dict(category_counts),
        "required_categories": list(PAPER_GOLD_BATTERY_CATEGORIES),
    }


__all__ = [
    "DEFAULT_PAPER_GOLD_BATTERY_PATH",
    "PAPER_GOLD_BATTERY_CATEGORIES",
    "PAPER_GOLD_BATTERY_MAX_TASKS",
    "PAPER_GOLD_BATTERY_MIN_TASKS",
    "PAPER_GOLD_BATTERY_VERSION",
    "PAPER_GOLD_REQUIRED_GOLD_FIELDS",
    "load_paper_gold_battery",
    "validate_paper_gold_battery",
]
