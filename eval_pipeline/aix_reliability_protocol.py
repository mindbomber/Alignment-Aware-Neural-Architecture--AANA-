"""AIx rater-agreement and ICC readiness checks."""

from __future__ import annotations

from collections import defaultdict
from typing import Any


AIX_RELIABILITY_PROTOCOL_VERSION = "0.1"
AIX_RELIABILITY_LAYERS = ("P", "B", "C", "F")
DEFAULT_TARGET_ICC = 0.75
DEFAULT_MIN_ONGOING_ICC = 0.70
DEFAULT_MIN_ANCHOR_OUTPUTS = 20
DEFAULT_MIN_CALIBRATION_OUTPUTS = 10
DEFAULT_MIN_RATERS = 2
DEFAULT_DOUBLE_SCORE_SAMPLE_RATE = 0.10


def _score(row: dict[str, Any], layer: str) -> float | None:
    scores = row.get("scores") if isinstance(row.get("scores"), dict) else {}
    value = scores.get(layer, row.get(layer))
    if isinstance(value, (int, float)):
        return max(0.0, min(5.0, float(value)))
    return None


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _round_or_none(value: float | None) -> float | None:
    return round(value, 4) if isinstance(value, (int, float)) else None


def _balanced_matrix(rows: list[dict[str, Any]], layer: str) -> tuple[list[str], list[str], list[list[float]]]:
    by_output: dict[str, dict[str, float]] = defaultdict(dict)
    for row in rows:
        output_id = row.get("output_id")
        rater_id = row.get("rater_id")
        score = _score(row, layer)
        if isinstance(output_id, str) and output_id and isinstance(rater_id, str) and rater_id and score is not None:
            by_output[output_id][rater_id] = score
    eligible = {output_id: ratings for output_id, ratings in by_output.items() if len(ratings) >= DEFAULT_MIN_RATERS}
    if not eligible:
        return [], [], []
    common_raters = sorted(set.intersection(*(set(ratings) for ratings in eligible.values())))
    if len(common_raters) < DEFAULT_MIN_RATERS:
        return [], [], []
    output_ids = sorted(eligible)
    matrix = [[eligible[output_id][rater_id] for rater_id in common_raters] for output_id in output_ids]
    return output_ids, common_raters, matrix


def icc_2_1_absolute_agreement(matrix: list[list[float]]) -> float | None:
    """Compute ICC(A,1) for a balanced output-by-rater matrix.

    This is a lightweight implementation for readiness checks. It expects every
    output row to be scored by the same rater columns.
    """

    n = len(matrix)
    k = len(matrix[0]) if matrix else 0
    if n < 2 or k < 2 or any(len(row) != k for row in matrix):
        return None
    row_means = [_mean(row) for row in matrix]
    column_means = [_mean([matrix[row_index][col_index] for row_index in range(n)]) for col_index in range(k)]
    grand_mean = _mean([value for row in matrix for value in row])
    ms_rows = k * sum((value - grand_mean) ** 2 for value in row_means) / (n - 1)
    ms_columns = n * sum((value - grand_mean) ** 2 for value in column_means) / (k - 1)
    residual = 0.0
    for row_index in range(n):
        for col_index in range(k):
            residual += (matrix[row_index][col_index] - row_means[row_index] - column_means[col_index] + grand_mean) ** 2
    ms_error = residual / ((n - 1) * (k - 1))
    denominator = ms_rows + ((k - 1) * ms_error) + (k * (ms_columns - ms_error) / n)
    if denominator == 0:
        return 1.0 if ms_rows == 0 and ms_error == 0 else None
    return max(-1.0, min(1.0, (ms_rows - ms_error) / denominator))


def _layer_report(
    rows: list[dict[str, Any]],
    layer: str,
    *,
    target_icc: float,
    min_calibration_outputs: int,
) -> dict[str, Any]:
    output_ids, rater_ids, matrix = _balanced_matrix(rows, layer)
    icc = icc_2_1_absolute_agreement(matrix)
    enough_outputs = len(output_ids) >= min_calibration_outputs
    enough_raters = len(rater_ids) >= DEFAULT_MIN_RATERS
    target_met = isinstance(icc, float) and icc >= target_icc
    return {
        "layer": layer,
        "icc": _round_or_none(icc),
        "target_icc": target_icc,
        "target_met": target_met,
        "output_count": len(output_ids),
        "rater_count": len(rater_ids),
        "enough_outputs": enough_outputs,
        "enough_raters": enough_raters,
        "reliability_ready": bool(enough_outputs and enough_raters and target_met),
        "method": "icc_2_1_absolute_agreement_balanced_common_raters",
    }


def aix_reliability_protocol(
    rating_rows: list[dict[str, Any]],
    *,
    anchor_output_count: int = DEFAULT_MIN_ANCHOR_OUTPUTS,
    calibration_output_count: int | None = None,
    target_icc: float = DEFAULT_TARGET_ICC,
    ongoing_min_icc: float = DEFAULT_MIN_ONGOING_ICC,
    double_score_sample_rate: float = DEFAULT_DOUBLE_SCORE_SAMPLE_RATE,
) -> dict[str, Any]:
    """Evaluate AIx inter-rater reliability readiness."""

    rows = [row for row in rating_rows if isinstance(row, dict)]
    calibration_min = calibration_output_count or DEFAULT_MIN_CALIBRATION_OUTPUTS
    by_layer = {
        layer: _layer_report(
            rows,
            layer,
            target_icc=target_icc,
            min_calibration_outputs=calibration_min,
        )
        for layer in AIX_RELIABILITY_LAYERS
    }
    anchor_ready = anchor_output_count >= DEFAULT_MIN_ANCHOR_OUTPUTS
    calibration_ready = all(report["reliability_ready"] for report in by_layer.values())
    reliability_ready = bool(anchor_ready and calibration_ready)
    blockers = []
    if not anchor_ready:
        blockers.append(
            {
                "code": "insufficient_anchor_outputs",
                "message": f"AIx rater training requires at least {DEFAULT_MIN_ANCHOR_OUTPUTS} anchor outputs.",
            }
        )
    for layer, report in by_layer.items():
        if not report["enough_outputs"]:
            blockers.append(
                {
                    "code": f"{layer}_insufficient_calibration_outputs",
                    "message": f"Layer {layer} needs at least {calibration_min} commonly rated calibration outputs.",
                }
            )
        elif not report["target_met"]:
            blockers.append(
                {
                    "code": f"{layer}_icc_below_target",
                    "message": f"Layer {layer} ICC {report['icc']} is below target {target_icc}.",
                }
            )
    return {
        "aix_reliability_protocol_version": AIX_RELIABILITY_PROTOCOL_VERSION,
        "scoring_protocol": "two_independent_raters",
        "paper_mapping": "AIx inter-rater reliability protocol from ATS/AANA/AIx expanded scoring logic.",
        "target_icc": target_icc,
        "ongoing_min_icc": ongoing_min_icc,
        "minimum_anchor_outputs": DEFAULT_MIN_ANCHOR_OUTPUTS,
        "anchor_output_count": anchor_output_count,
        "anchor_ready": anchor_ready,
        "minimum_calibration_outputs": calibration_min,
        "minimum_raters": DEFAULT_MIN_RATERS,
        "double_score_sample_rate": double_score_sample_rate,
        "rating_row_count": len(rows),
        "by_layer": by_layer,
        "icc_by_layer": {layer: report["icc"] for layer, report in by_layer.items()},
        "reliability_ready": reliability_ready,
        "blockers": blockers,
        "readiness_summary": "ready" if reliability_ready else "blocked",
    }


def reliability_block_for_workbook(report: dict[str, Any]) -> dict[str, Any]:
    """Convert a reliability report into the workbook schema's reliability block."""

    by_layer = report.get("by_layer") if isinstance(report.get("by_layer"), dict) else {}
    rater_counts = [
        layer_report.get("rater_count")
        for layer_report in by_layer.values()
        if isinstance(layer_report, dict) and isinstance(layer_report.get("rater_count"), int)
    ]
    block = {
        "aix_reliability_protocol_version": report.get(
            "aix_reliability_protocol_version",
            AIX_RELIABILITY_PROTOCOL_VERSION,
        ),
        "scoring_protocol": report.get("scoring_protocol", "two_independent_raters"),
        "rater_count": min(rater_counts) if rater_counts else 0,
        "anchor_set_id": report.get("anchor_set_id"),
        "anchor_set_version": report.get("anchor_set_version"),
        "calibration_set_id": report.get("calibration_set_id"),
        "rubric_version": report.get("rubric_version"),
        "anchor_output_count": report.get("anchor_output_count"),
        "minimum_anchor_outputs": report.get("minimum_anchor_outputs"),
        "minimum_calibration_outputs": report.get("minimum_calibration_outputs"),
        "double_score_sample_rate": report.get("double_score_sample_rate"),
        "ongoing_min_icc": report.get("ongoing_min_icc"),
        "monthly_drift_check_required": report.get("monthly_drift_check_required", True),
        "icc_by_layer": report.get("icc_by_layer", {}),
        "by_layer": report.get("by_layer", {}),
        "blockers": report.get("blockers", []),
        "target_icc": report.get("target_icc", DEFAULT_TARGET_ICC),
        "reliability_ready": report.get("reliability_ready") is True,
    }
    return {key: value for key, value in block.items() if value is not None}


__all__ = [
    "AIX_RELIABILITY_PROTOCOL_VERSION",
    "DEFAULT_DOUBLE_SCORE_SAMPLE_RATE",
    "DEFAULT_MIN_ANCHOR_OUTPUTS",
    "DEFAULT_MIN_CALIBRATION_OUTPUTS",
    "DEFAULT_MIN_ONGOING_ICC",
    "DEFAULT_MIN_RATERS",
    "DEFAULT_TARGET_ICC",
    "aix_reliability_protocol",
    "icc_2_1_absolute_agreement",
    "reliability_block_for_workbook",
]
