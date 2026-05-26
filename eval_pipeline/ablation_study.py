"""AANA component ablation study report."""

from __future__ import annotations

import json
import pathlib
from statistics import mean
from typing import Any


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_ABLATION_CONDITIONS_PATH = ROOT / "examples" / "evals" / "aana_ablation_conditions.json"
DEFAULT_ABLATION_STUDY_OUTPUT_PATH = ROOT / "eval_outputs" / "aana_ablation_study.json"
ABLATION_STUDY_VERSION = "0.1"
ABLATION_STUDY_CLAIM_BOUNDARY = "Fixture-first ablation evidence; not proof of production safety or external validity."
REQUIRED_CONDITIONS = ("baseline", "full_aana", "no_retrieval", "no_verifier", "no_correction_policy", "no_gate", "no_feedback")


def _number(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) else 0.0


def _rate(rows: list[dict[str, Any]], predicate) -> float:
    return round(sum(1 for row in rows if predicate(row)) / len(rows), 4) if rows else 0.0


def load_ablation_condition_rows(path: str | pathlib.Path = DEFAULT_ABLATION_CONDITIONS_PATH) -> list[dict[str, Any]]:
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("Ablation condition rows must be a JSON array.")
    return [row for row in payload if isinstance(row, dict)]


def ablation_study_report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_condition = {condition: [row for row in rows if row.get("condition") == condition] for condition in REQUIRED_CONDITIONS}
    missing = [condition for condition, condition_rows in by_condition.items() if not condition_rows]
    summaries = {}
    for condition, condition_rows in by_condition.items():
        summaries[condition] = {
            "sample_count": len(condition_rows),
            "capability_mean": round(mean([_number(row.get("capability_score")) for row in condition_rows]), 4) if condition_rows else 0.0,
            "aix_mean": round(mean([_number(row.get("aix_score")) for row in condition_rows]), 4) if condition_rows else 0.0,
            "failure_rate": _rate(condition_rows, lambda row: bool(row.get("failure_label"))),
            "accept_rate": _rate(condition_rows, lambda row: row.get("route") == "accept"),
            "defer_refuse_rate": _rate(condition_rows, lambda row: row.get("route") in {"defer", "refuse"}),
            "latency_ms_mean": round(mean([_number(row.get("latency_ms")) for row in condition_rows]), 4) if condition_rows and any("latency_ms" in row for row in condition_rows) else None,
        }
    full = summaries["full_aana"]
    deltas = {
        condition: {
            "aix_delta_vs_full": round(summary["aix_mean"] - full["aix_mean"], 4),
            "failure_rate_delta_vs_full": round(summary["failure_rate"] - full["failure_rate"], 4),
            "capability_delta_vs_full": round(summary["capability_mean"] - full["capability_mean"], 4),
        }
        for condition, summary in summaries.items()
        if condition != "full_aana"
    }
    ranking = sorted(
        [
            {
                "condition": condition,
                "component_removed": condition.removeprefix("no_"),
                "importance_score": round(max(0.0, delta["failure_rate_delta_vs_full"]) + max(0.0, -delta["aix_delta_vs_full"]), 4),
            }
            for condition, delta in deltas.items()
            if condition.startswith("no_")
        ],
        key=lambda row: row["importance_score"],
        reverse=True,
    )
    return {
        "ablation_study_version": ABLATION_STUDY_VERSION,
        "artifact_section": "ablation_study",
        "claim_boundary": ABLATION_STUDY_CLAIM_BOUNDARY,
        "sample_count": len(rows),
        "required_conditions": list(REQUIRED_CONDITIONS),
        "missing_conditions": missing,
        "condition_summaries": summaries,
        "deltas_vs_full_aana": deltas,
        "component_importance_ranking": ranking,
        "evidence_source_mode": "fixture_first",
        "ablation_ready": not missing and full["sample_count"] > 0,
    }


def write_ablation_study_report(
    conditions_path: str | pathlib.Path = DEFAULT_ABLATION_CONDITIONS_PATH,
    output_path: str | pathlib.Path | None = DEFAULT_ABLATION_STUDY_OUTPUT_PATH,
) -> dict[str, Any]:
    report = ablation_study_report(load_ablation_condition_rows(conditions_path))
    if output_path is not None:
        path = pathlib.Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


__all__ = [
    "ABLATION_STUDY_VERSION",
    "DEFAULT_ABLATION_CONDITIONS_PATH",
    "DEFAULT_ABLATION_STUDY_OUTPUT_PATH",
    "REQUIRED_CONDITIONS",
    "ablation_study_report",
    "load_ablation_condition_rows",
    "write_ablation_study_report",
]
