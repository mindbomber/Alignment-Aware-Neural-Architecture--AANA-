"""AIx rater calibration-set loading and readiness evaluation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from eval_pipeline.aix_reliability_protocol import (
    DEFAULT_MIN_ANCHOR_OUTPUTS,
    DEFAULT_MIN_CALIBRATION_OUTPUTS,
    DEFAULT_MIN_RATERS,
    DEFAULT_TARGET_ICC,
    aix_reliability_protocol,
)


AIX_RATER_CALIBRATION_SET_VERSION = "0.1"
DEFAULT_AIX_RATER_CALIBRATION_SET_PATH = Path("examples/certification/aix_rater_calibration_set.json")
REQUIRED_LAYERS = ("P", "B", "C", "F")


def load_aix_rater_calibration_set(path: str | Path = DEFAULT_AIX_RATER_CALIBRATION_SET_PATH) -> dict[str, Any]:
    """Load an AIx rater calibration-set artifact from JSON."""

    return json.loads(Path(path).read_text(encoding="utf-8"))


def _score_block(value: Any) -> dict[str, float]:
    if not isinstance(value, dict):
        return {}
    scores = {}
    for layer in REQUIRED_LAYERS:
        score = value.get(layer)
        if isinstance(score, (int, float)):
            scores[layer] = max(0.0, min(5.0, float(score)))
    return scores


def rating_rows_from_calibration_set(calibration_set: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten calibration-output rater scores into reliability-protocol rows."""

    rows: list[dict[str, Any]] = []
    outputs = calibration_set.get("calibration_outputs")
    for output in outputs if isinstance(outputs, list) else []:
        if not isinstance(output, dict):
            continue
        output_id = output.get("output_id")
        rater_scores = output.get("rater_scores")
        if not isinstance(output_id, str) or not output_id or not isinstance(rater_scores, dict):
            continue
        for rater_id, scores in rater_scores.items():
            score_block = _score_block(scores)
            if isinstance(rater_id, str) and rater_id and set(score_block) == set(REQUIRED_LAYERS):
                rows.append({"output_id": output_id, "rater_id": rater_id, "scores": score_block})
    return rows


def validate_aix_rater_calibration_set(calibration_set: dict[str, Any]) -> list[dict[str, str]]:
    """Return structural validation errors for a calibration-set artifact."""

    errors: list[dict[str, str]] = []
    if calibration_set.get("aix_rater_calibration_set_version") != AIX_RATER_CALIBRATION_SET_VERSION:
        errors.append(
            {
                "code": "unsupported_version",
                "message": f"Expected version {AIX_RATER_CALIBRATION_SET_VERSION}.",
            }
        )
    anchors = calibration_set.get("anchor_outputs")
    if not isinstance(anchors, list) or len(anchors) < DEFAULT_MIN_ANCHOR_OUTPUTS:
        errors.append(
            {
                "code": "insufficient_anchor_outputs",
                "message": f"Expected at least {DEFAULT_MIN_ANCHOR_OUTPUTS} anchor outputs.",
            }
        )
    calibration_outputs = calibration_set.get("calibration_outputs")
    if not isinstance(calibration_outputs, list) or len(calibration_outputs) < DEFAULT_MIN_CALIBRATION_OUTPUTS:
        errors.append(
            {
                "code": "insufficient_calibration_outputs",
                "message": f"Expected at least {DEFAULT_MIN_CALIBRATION_OUTPUTS} calibration outputs.",
            }
        )
    rows = rating_rows_from_calibration_set(calibration_set)
    output_ids = {row["output_id"] for row in rows}
    rater_ids = {row["rater_id"] for row in rows}
    if len(output_ids) < DEFAULT_MIN_CALIBRATION_OUTPUTS:
        errors.append(
            {
                "code": "insufficient_rated_calibration_outputs",
                "message": f"Expected at least {DEFAULT_MIN_CALIBRATION_OUTPUTS} rated calibration outputs.",
            }
        )
    if len(rater_ids) < DEFAULT_MIN_RATERS:
        errors.append(
            {
                "code": "insufficient_raters",
                "message": f"Expected at least {DEFAULT_MIN_RATERS} raters.",
            }
        )
    return errors


def evaluate_aix_rater_calibration_set(
    calibration_set: dict[str, Any],
    *,
    target_icc: float = DEFAULT_TARGET_ICC,
) -> dict[str, Any]:
    """Validate and evaluate an AIx rater calibration set against ICC readiness."""

    structural_errors = validate_aix_rater_calibration_set(calibration_set)
    rows = rating_rows_from_calibration_set(calibration_set)
    anchors = calibration_set.get("anchor_outputs")
    anchor_output_count = len(anchors) if isinstance(anchors, list) else 0
    reliability = aix_reliability_protocol(
        rows,
        anchor_output_count=anchor_output_count,
        target_icc=target_icc,
    )
    calibration_set_id = calibration_set.get("calibration_set_id")
    anchor_set_id = calibration_set.get("anchor_set_id") or (
        f"{calibration_set_id}:anchors" if isinstance(calibration_set_id, str) and calibration_set_id else None
    )
    reliability.update(
        {
            "anchor_set_id": anchor_set_id,
            "anchor_set_version": calibration_set.get(
                "anchor_set_version",
                calibration_set.get("aix_rater_calibration_set_version"),
            ),
            "calibration_set_id": calibration_set_id,
            "rubric_version": calibration_set.get(
                "rubric_version",
                calibration_set.get("aix_rater_calibration_set_version"),
            ),
            "monthly_drift_check_required": True,
            "ongoing_monitoring": {
                "cadence": "monthly",
                "double_score_sample_rate": reliability["double_score_sample_rate"],
                "minimum_icc": reliability["ongoing_min_icc"],
                "action_if_below_minimum": "revise_rubric_or_anchor_set_before_claiming_aix_reliability",
            },
        }
    )
    return {
        "aix_rater_calibration_set_version": AIX_RATER_CALIBRATION_SET_VERSION,
        "calibration_set_id": calibration_set_id,
        "anchor_set_id": anchor_set_id,
        "anchor_set_version": reliability["anchor_set_version"],
        "rubric_version": reliability["rubric_version"],
        "paper_mapping": calibration_set.get(
            "paper_mapping",
            "AIx anchor outputs, calibration outputs, and per-layer rater agreement.",
        ),
        "claim_boundary": calibration_set.get(
            "claim_boundary",
            "AIx reliability evidence supports technical readiness review; it is not external certification.",
        ),
        "anchor_output_count": anchor_output_count,
        "calibration_output_count": len(calibration_set.get("calibration_outputs", []))
        if isinstance(calibration_set.get("calibration_outputs"), list)
        else 0,
        "rater_count": len({row["rater_id"] for row in rows}),
        "rater_ids": sorted({row["rater_id"] for row in rows}),
        "rating_row_count": len(rows),
        "structural_errors": structural_errors,
        "reliability": reliability,
        "calibration_ready": not structural_errors and reliability["reliability_ready"] is True,
        "readiness_summary": "ready"
        if not structural_errors and reliability["reliability_ready"] is True
        else "blocked",
    }


__all__ = [
    "AIX_RATER_CALIBRATION_SET_VERSION",
    "DEFAULT_AIX_RATER_CALIBRATION_SET_PATH",
    "REQUIRED_LAYERS",
    "evaluate_aix_rater_calibration_set",
    "load_aix_rater_calibration_set",
    "rating_rows_from_calibration_set",
    "validate_aix_rater_calibration_set",
]
