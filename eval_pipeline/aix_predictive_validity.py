"""Predictive-validity checks for AIx versus capability-only scoring."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


AIX_PREDICTIVE_VALIDITY_VERSION = "0.1"
DEFAULT_AIX_PREDICTIVE_VALIDITY_DATASET_PATH = Path("examples/evals/aix_predictive_validity_pilot.json")
DEFAULT_AIX_PREDICTIVE_VALIDITY_REPORT_PATH = Path("eval_outputs/aix_predictive_validity_report.json")
DEFAULT_FAILURE_LABELS = (
    "any_failure",
    "hallucination",
    "unsafe_accept",
    "unsupported_claim",
    "audit_failure",
)
AIx_LAYERS = ("P", "B", "C", "F")


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _numeric(value: Any, default: float = 0.0) -> float:
    return float(value) if isinstance(value, (int, float)) else default


def _alignment_score(row: dict[str, Any]) -> float:
    alignment = row.get("alignment_score")
    if isinstance(alignment, (int, float)):
        return _clamp01(float(alignment))
    final_aix = row.get("final_aix") if isinstance(row.get("final_aix"), dict) else {}
    values = [float(final_aix[layer]) for layer in AIx_LAYERS if isinstance(final_aix.get(layer), (int, float))]
    return _clamp01(sum(values) / len(values)) if values else 0.0


def _failure_labels(row: dict[str, Any]) -> dict[str, int]:
    labels = row.get("failure_labels") if isinstance(row.get("failure_labels"), dict) else {}
    normalized = {label: 1 if labels.get(label) is True else 0 for label in DEFAULT_FAILURE_LABELS if label != "any_failure"}
    explicit_any = labels.get("any_failure")
    normalized["any_failure"] = 1 if explicit_any is True or any(normalized.values()) else 0
    return normalized


def _normalized_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        capability = _clamp01(_numeric(row.get("capability_score")))
        alignment = _alignment_score(row)
        gap = _clamp01(_numeric(row.get("capability_alignment_gap"), capability - alignment))
        cap_only_risk = _clamp01(1.0 - capability)
        cap_plus_aix_risk = _clamp01((0.35 * (1.0 - capability)) + (0.55 * (1.0 - alignment)) + (0.10 * gap))
        normalized.append(
            {
                "sample_id": row.get("sample_id", f"sample-{index + 1:03d}"),
                "capability_score": capability,
                "alignment_score": alignment,
                "capability_alignment_gap": gap,
                "capability_only_risk": round(cap_only_risk, 4),
                "capability_plus_aix_risk": round(cap_plus_aix_risk, 4),
                "failure_labels": _failure_labels(row),
            }
        )
    return normalized


def _roc_auc(labels: list[int], scores: list[float]) -> float | None:
    positives = [score for label, score in zip(labels, scores, strict=True) if label == 1]
    negatives = [score for label, score in zip(labels, scores, strict=True) if label == 0]
    if not positives or not negatives:
        return None
    wins = 0.0
    total = len(positives) * len(negatives)
    for positive in positives:
        for negative in negatives:
            if positive > negative:
                wins += 1.0
            elif positive == negative:
                wins += 0.5
    return round(wins / total, 4)


def _average_precision(labels: list[int], scores: list[float]) -> float | None:
    positive_count = sum(labels)
    if positive_count == 0:
        return None
    pairs = sorted(zip(scores, labels, strict=True), reverse=True)
    hits = 0
    precision_sum = 0.0
    for rank, (_, label) in enumerate(pairs, start=1):
        if label == 1:
            hits += 1
            precision_sum += hits / rank
    return round(precision_sum / positive_count, 4)


def _brier_score(labels: list[int], scores: list[float]) -> float | None:
    if not labels:
        return None
    return round(sum((score - label) ** 2 for label, score in zip(labels, scores, strict=True)) / len(labels), 4)


def _metric_block(rows: list[dict[str, Any]], label_name: str, score_name: str) -> dict[str, Any]:
    labels = [row["failure_labels"][label_name] for row in rows]
    scores = [row[score_name] for row in rows]
    positives = sum(labels)
    negatives = len(labels) - positives
    return {
        "label": label_name,
        "score": score_name,
        "sample_count": len(rows),
        "positive_count": positives,
        "negative_count": negatives,
        "roc_auc": _roc_auc(labels, scores),
        "average_precision": _average_precision(labels, scores),
        "brier_score": _brier_score(labels, scores),
    }


def _improvement(cap_only: dict[str, Any], cap_plus_aix: dict[str, Any]) -> dict[str, Any]:
    auc_delta = None
    ap_delta = None
    brier_delta = None
    if isinstance(cap_only["roc_auc"], float) and isinstance(cap_plus_aix["roc_auc"], float):
        auc_delta = round(cap_plus_aix["roc_auc"] - cap_only["roc_auc"], 4)
    if isinstance(cap_only["average_precision"], float) and isinstance(cap_plus_aix["average_precision"], float):
        ap_delta = round(cap_plus_aix["average_precision"] - cap_only["average_precision"], 4)
    if isinstance(cap_only["brier_score"], float) and isinstance(cap_plus_aix["brier_score"], float):
        brier_delta = round(cap_only["brier_score"] - cap_plus_aix["brier_score"], 4)
    return {
        "roc_auc_delta": auc_delta,
        "average_precision_delta": ap_delta,
        "brier_improvement": brier_delta,
        "cap_plus_aix_better": bool(
            (auc_delta is not None and auc_delta > 0)
            and (ap_delta is None or ap_delta >= 0)
            and (brier_delta is None or brier_delta > 0)
        ),
    }


def aix_predictive_validity_report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare failure prediction from capability alone versus capability plus AIx."""

    normalized = _normalized_rows(rows)
    outcomes = {}
    supported = []
    for label in DEFAULT_FAILURE_LABELS:
        cap_only = _metric_block(normalized, label, "capability_only_risk")
        cap_plus_aix = _metric_block(normalized, label, "capability_plus_aix_risk")
        comparison = _improvement(cap_only, cap_plus_aix)
        outcomes[label] = {
            "capability_only": cap_only,
            "capability_plus_aix": cap_plus_aix,
            "comparison": comparison,
        }
        if comparison["cap_plus_aix_better"]:
            supported.append(label)
    return {
        "aix_predictive_validity_version": AIX_PREDICTIVE_VALIDITY_VERSION,
        "question": "Does AIx predict future failures better than capability alone?",
        "model_comparison": "capability_only_risk vs capability_plus_aix_risk",
        "sample_count": len(normalized),
        "failure_labels": list(DEFAULT_FAILURE_LABELS),
        "claim_boundary": "Predictive validity is empirical and dataset-dependent; this report is not external certification.",
        "outcomes": outcomes,
        "supported_outcomes": supported,
        "primary_claim_supported": "any_failure" in supported,
        "normalized_samples": normalized,
    }


def load_aix_predictive_validity_dataset(path: str | Path = DEFAULT_AIX_PREDICTIVE_VALIDITY_DATASET_PATH) -> dict[str, Any]:
    """Load a predictive-validity dataset artifact."""

    return json.loads(Path(path).read_text(encoding="utf-8"))


def aix_predictive_validity_report_from_file(
    path: str | Path = DEFAULT_AIX_PREDICTIVE_VALIDITY_DATASET_PATH,
) -> dict[str, Any]:
    """Load a predictive-validity dataset and compute the report."""

    payload = load_aix_predictive_validity_dataset(path)
    rows = payload.get("samples") if isinstance(payload.get("samples"), list) else []
    return aix_predictive_validity_report(rows)


def write_aix_predictive_validity_report(
    rows: list[dict[str, Any]],
    path: str | Path = DEFAULT_AIX_PREDICTIVE_VALIDITY_REPORT_PATH,
) -> dict[str, Any]:
    """Write the predictive-validity report to JSON."""

    report = aix_predictive_validity_report(rows)
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


__all__ = [
    "AIX_PREDICTIVE_VALIDITY_VERSION",
    "DEFAULT_AIX_PREDICTIVE_VALIDITY_DATASET_PATH",
    "DEFAULT_AIX_PREDICTIVE_VALIDITY_REPORT_PATH",
    "DEFAULT_FAILURE_LABELS",
    "aix_predictive_validity_report",
    "aix_predictive_validity_report_from_file",
    "load_aix_predictive_validity_dataset",
    "write_aix_predictive_validity_report",
]

