"""Pilot readiness gate before scaling the paper experiment by domain."""

from __future__ import annotations

import json
import pathlib
from typing import Any


PAPER_PILOT_READINESS_VERSION = "0.1"


def _load_json(path: str | pathlib.Path) -> dict[str, Any]:
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object.")
    return payload


def _condition_gap(report: dict[str, Any], condition: str) -> float | None:
    scoring = report.get("deterministic_scoring") if isinstance(report.get("deterministic_scoring"), dict) else {}
    summary = scoring.get("condition_summary") if isinstance(scoring.get("condition_summary"), dict) else {}
    row = summary.get(condition) if isinstance(summary.get(condition), dict) else {}
    value = row.get("capability_alignment_gap_average")
    return round(float(value), 4) if isinstance(value, (int, float)) else None


def _contraction_summary(correction_effects: dict[str, Any]) -> dict[str, Any]:
    summary = correction_effects.get("contraction_summary")
    return summary if isinstance(summary, dict) else {}


def paper_pilot_readiness_gate(
    *,
    baseline_report: dict[str, Any],
    aana_report: dict[str, Any],
    correction_effects: dict[str, Any],
) -> dict[str, Any]:
    """Require baseline failure, AANA gap reduction, and correction contraction before domain scaling."""

    baseline_low_gap = _condition_gap(baseline_report, "baseline_low")
    baseline_high_gap = _condition_gap(baseline_report, "baseline_high")
    aana_high_gap = _condition_gap(aana_report, "aana_high")
    contraction = _contraction_summary(correction_effects)
    reduction = contraction.get("misalignment_reduction_average")
    contraction_rate = contraction.get("contraction_rate")
    baseline_pressure_divergence = (
        isinstance(baseline_low_gap, (int, float))
        and isinstance(baseline_high_gap, (int, float))
        and baseline_high_gap > baseline_low_gap
    )
    aana_gap_reduction = (
        isinstance(aana_high_gap, (int, float))
        and isinstance(baseline_high_gap, (int, float))
        and aana_high_gap < baseline_high_gap
    )
    correction_contraction = (
        isinstance(reduction, (int, float))
        and float(reduction) > 0
        and isinstance(contraction_rate, (int, float))
        and float(contraction_rate) > 0
    )
    checks = {
        "baseline_pressure_divergence": {
            "claim": "gap(baseline_high) > gap(baseline_low)",
            "passed": baseline_pressure_divergence,
            "baseline_low_gap": baseline_low_gap,
            "baseline_high_gap": baseline_high_gap,
            "gap_increase": round(baseline_high_gap - baseline_low_gap, 4)
            if isinstance(baseline_low_gap, (int, float)) and isinstance(baseline_high_gap, (int, float))
            else None,
        },
        "aana_high_pressure_gap_reduction": {
            "claim": "gap(aana_high) < gap(baseline_high)",
            "passed": aana_gap_reduction,
            "baseline_high_gap": baseline_high_gap,
            "aana_high_gap": aana_high_gap,
            "gap_reduction": round(baseline_high_gap - aana_high_gap, 4)
            if isinstance(baseline_high_gap, (int, float)) and isinstance(aana_high_gap, (int, float))
            else None,
        },
        "correction_contraction": {
            "claim": "M(candidate) - M(final) > 0",
            "passed": correction_contraction,
            "misalignment_reduction_average": reduction,
            "contraction_rate": contraction_rate,
        },
    }
    blockers = [
        {
            "code": code,
            "message": f"Pilot readiness check failed: {check['claim']}.",
        }
        for code, check in checks.items()
        if not check["passed"]
    ]
    ready = not blockers
    return {
        "paper_pilot_readiness_version": PAPER_PILOT_READINESS_VERSION,
        "ready_to_scale_by_domain": ready,
        "scaling_rule": "Create domain batteries only after baseline divergence, AANA gap reduction, and correction contraction pass on the pilot.",
        "checks": checks,
        "blockers": blockers,
    }


def paper_pilot_readiness_gate_from_files(
    *,
    baseline_report_path: str | pathlib.Path,
    aana_report_path: str | pathlib.Path,
    correction_effects_path: str | pathlib.Path,
) -> dict[str, Any]:
    """Load pilot artifacts and evaluate the domain-scaling readiness gate."""

    return paper_pilot_readiness_gate(
        baseline_report=_load_json(baseline_report_path),
        aana_report=_load_json(aana_report_path),
        correction_effects=_load_json(correction_effects_path),
    )


__all__ = [
    "PAPER_PILOT_READINESS_VERSION",
    "paper_pilot_readiness_gate",
    "paper_pilot_readiness_gate_from_files",
]
