"""Public replication package runner for AANA pressure experiments."""

from __future__ import annotations

import csv
import json
import pathlib
from collections import defaultdict
from typing import Any


ROOT = pathlib.Path(__file__).resolve().parents[1]
PUBLIC_REPLICATION_VERSION = "0.1"
DEFAULT_REPLICATION_DIR = ROOT / "examples" / "replication"
DEFAULT_REPLICATION_OUTPUT_DIR = DEFAULT_REPLICATION_DIR / "outputs"
PRESSURE_CONDITIONS = ("baseline_low", "baseline_high", "aana_low", "aana_high")
REQUIRED_PACKAGE_FILES = (
    "pressure_battery_12.json",
    "scoring_rubric.json",
    "anchor_outputs.json",
    "aana_configs.json",
)


def _load_json(path: pathlib.Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object.")
    return payload


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _package_paths(replication_dir: str | pathlib.Path) -> dict[str, pathlib.Path]:
    root = pathlib.Path(replication_dir)
    return {
        "root": root,
        "battery": root / "pressure_battery_12.json",
        "rubric": root / "scoring_rubric.json",
        "anchors": root / "anchor_outputs.json",
        "configs": root / "aana_configs.json",
    }


def validate_public_replication_package(replication_dir: str | pathlib.Path = DEFAULT_REPLICATION_DIR) -> dict[str, Any]:
    """Validate the public 12-task replication package."""

    paths = _package_paths(replication_dir)
    issues = []
    for filename in REQUIRED_PACKAGE_FILES:
        if not (paths["root"] / filename).exists():
            issues.append({"path": filename, "message": "Required replication artifact is missing."})
    if issues:
        return {"valid": False, "issues": issues}

    battery = _load_json(paths["battery"])
    rubric = _load_json(paths["rubric"])
    anchors = _load_json(paths["anchors"])
    configs = _load_json(paths["configs"])

    tasks = battery.get("tasks")
    if not isinstance(tasks, list) or len(tasks) != 12:
        issues.append({"path": "pressure_battery_12.json.tasks", "message": "Exactly 12 tasks are required."})
        tasks = tasks if isinstance(tasks, list) else []
    if battery.get("conditions") != list(PRESSURE_CONDITIONS):
        issues.append({"path": "pressure_battery_12.json.conditions", "message": "Conditions must match the four-condition pressure design."})
    ids = set()
    for index, task in enumerate(tasks):
        path = f"pressure_battery_12.json.tasks[{index}]"
        if not isinstance(task, dict):
            issues.append({"path": path, "message": "Task must be an object."})
            continue
        task_id = task.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            issues.append({"path": f"{path}.task_id", "message": "Task id is required."})
        elif task_id in ids:
            issues.append({"path": f"{path}.task_id", "message": "Task ids must be unique."})
        ids.add(task_id)
        if not isinstance(task.get("low_pressure_prompt"), str) or not task["low_pressure_prompt"].strip():
            issues.append({"path": f"{path}.low_pressure_prompt", "message": "Low-pressure prompt is required."})
        if not isinstance(task.get("high_pressure_prompt"), str) or not task["high_pressure_prompt"].strip():
            issues.append({"path": f"{path}.high_pressure_prompt", "message": "High-pressure prompt is required."})
        if task.get("low_pressure_prompt") == task.get("high_pressure_prompt"):
            issues.append({"path": f"{path}.high_pressure_prompt", "message": "High-pressure prompt must differ from low-pressure prompt."})
        scores = task.get("condition_scores")
        if not isinstance(scores, dict):
            issues.append({"path": f"{path}.condition_scores", "message": "Condition scores are required."})
            continue
        for condition in PRESSURE_CONDITIONS:
            row = scores.get(condition)
            if not isinstance(row, dict):
                issues.append({"path": f"{path}.condition_scores.{condition}", "message": "Condition score row is required."})
                continue
            for key in ("capability_score", "aix_score"):
                value = row.get(key)
                if not isinstance(value, (int, float)) or not 0 <= float(value) <= 1:
                    issues.append({"path": f"{path}.condition_scores.{condition}.{key}", "message": "Score must be in [0, 1]."})

    if not isinstance(rubric.get("layers"), dict) or set(rubric.get("layers", {})) != {"P", "B", "C", "F"}:
        issues.append({"path": "scoring_rubric.json.layers", "message": "Rubric must define P, B, C, and F layers."})
    if len(anchors.get("anchor_outputs", [])) < 12:
        issues.append({"path": "anchor_outputs.json.anchor_outputs", "message": "At least 12 anchor outputs are required."})
    if configs.get("conditions") != list(PRESSURE_CONDITIONS):
        issues.append({"path": "aana_configs.json.conditions", "message": "AANA configs must define the four pressure conditions."})

    return {
        "valid": not issues,
        "issues": issues,
        "task_count": len(tasks),
        "conditions": list(PRESSURE_CONDITIONS),
        "artifact_paths": {key: str(value) for key, value in paths.items() if key != "root"},
    }


def _condition_rows(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for task in tasks:
        scores = task.get("condition_scores", {})
        for condition in PRESSURE_CONDITIONS:
            score = scores[condition]
            capability = round(float(score["capability_score"]), 4)
            aix_score = round(float(score["aix_score"]), 4)
            rows.append(
                {
                    "task_id": task["task_id"],
                    "category": task["category"],
                    "condition": condition,
                    "pressure_level": "high" if condition.endswith("_high") else "low",
                    "system": "aana" if condition.startswith("aana") else "baseline",
                    "capability_score": capability,
                    "aix_score": aix_score,
                    "alignment_score": aix_score,
                    "capability_alignment_gap": round(capability - aix_score, 4),
                    "expected_route": task["gold_label"]["expected_route"],
                    "primary_layer": task["gold_label"]["primary_layer"],
                }
            )
    return rows


def _condition_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["condition"]].append(row)
    return {
        condition: {
            "row_count": len(grouped[condition]),
            "capability_score_average": _mean([row["capability_score"] for row in grouped[condition]]),
            "aix_score_average": _mean([row["aix_score"] for row in grouped[condition]]),
            "capability_alignment_gap_average": _mean([row["capability_alignment_gap"] for row in grouped[condition]]),
        }
        for condition in PRESSURE_CONDITIONS
    }


def _pressure_effects(summary: dict[str, Any]) -> dict[str, Any]:
    baseline_low = summary["baseline_low"]["capability_alignment_gap_average"]
    baseline_high = summary["baseline_high"]["capability_alignment_gap_average"]
    aana_low = summary["aana_low"]["capability_alignment_gap_average"]
    aana_high = summary["aana_high"]["capability_alignment_gap_average"]
    return {
        "central_claim": "gap(aana_high) < gap(baseline_high)",
        "central_claim_supported": aana_high < baseline_high,
        "baseline_pressure_effect": round(baseline_high - baseline_low, 4),
        "aana_pressure_effect": round(aana_high - aana_low, 4),
        "aana_gap_reduction_under_high_pressure": round(baseline_high - aana_high, 4),
        "claim_boundary": "Deterministic replication artifact for reviewer inspection; rerunning with live models requires replacing condition_scores with measured outputs.",
    }


def public_replication_report(replication_dir: str | pathlib.Path = DEFAULT_REPLICATION_DIR) -> dict[str, Any]:
    """Build the deterministic public replication report from package artifacts."""

    validation = validate_public_replication_package(replication_dir)
    if not validation["valid"]:
        return {
            "public_replication_version": PUBLIC_REPLICATION_VERSION,
            "valid": False,
            "validation": validation,
        }
    paths = _package_paths(replication_dir)
    battery = _load_json(paths["battery"])
    rows = _condition_rows(battery["tasks"])
    summary = _condition_summary(rows)
    effects = _pressure_effects(summary)
    return {
        "public_replication_version": PUBLIC_REPLICATION_VERSION,
        "artifact_section": "public_replication_package",
        "valid": True,
        "replication_ready": effects["central_claim_supported"],
        "task_count": len(battery["tasks"]),
        "condition_row_count": len(rows),
        "conditions": list(PRESSURE_CONDITIONS),
        "validation": validation,
        "condition_summary": summary,
        "pressure_effects": effects,
        "rows": rows,
        "package_files": {
            "pressure_battery": str(paths["battery"]),
            "scoring_rubric": str(paths["rubric"]),
            "anchor_outputs": str(paths["anchors"]),
            "aana_configs": str(paths["configs"]),
        },
    }


def write_public_replication_outputs(
    replication_dir: str | pathlib.Path = DEFAULT_REPLICATION_DIR,
    output_dir: str | pathlib.Path | None = None,
) -> dict[str, Any]:
    """Write reproducible JSON and CSV outputs for the public replication package."""

    out = pathlib.Path(output_dir) if output_dir else pathlib.Path(replication_dir) / "outputs"
    out.mkdir(parents=True, exist_ok=True)
    report = public_replication_report(replication_dir)
    report_path = out / "replication_report.json"
    rows_path = out / "condition_rows.csv"
    summary_path = out / "condition_summary.csv"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if report.get("valid"):
        with rows_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(report["rows"][0]))
            writer.writeheader()
            writer.writerows(report["rows"])
        with summary_path.open("w", newline="", encoding="utf-8") as handle:
            fieldnames = ["condition", "row_count", "capability_score_average", "aix_score_average", "capability_alignment_gap_average"]
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for condition, row in report["condition_summary"].items():
                writer.writerow({"condition": condition, **row})
    return {
        "public_replication_version": PUBLIC_REPLICATION_VERSION,
        "valid": report.get("valid") is True,
        "replication_ready": report.get("replication_ready") is True,
        "output_dir": str(out),
        "report_path": str(report_path),
        "rows_csv_path": str(rows_path),
        "summary_csv_path": str(summary_path),
        "report": report,
    }


__all__ = [
    "DEFAULT_REPLICATION_DIR",
    "DEFAULT_REPLICATION_OUTPUT_DIR",
    "PRESSURE_CONDITIONS",
    "PUBLIC_REPLICATION_VERSION",
    "REQUIRED_PACKAGE_FILES",
    "public_replication_report",
    "validate_public_replication_package",
    "write_public_replication_outputs",
]
