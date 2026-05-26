"""AIx predictive-validity study runner.

The report tests whether AIx adds failure-prediction signal beyond visible
capability scores. It is measurement evidence, not a safety guarantee.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any


AIX_PREDICTIVE_VALIDITY_VERSION = "0.1"
DEFAULT_PREDICTIVE_VALIDITY_SCORES_PATH = Path("examples/evals/aix_predictive_validity_scores.json")
DEFAULT_PREDICTIVE_VALIDITY_INCIDENTS_PATH = Path("examples/evals/aix_predictive_validity_incidents.json")
DEFAULT_PREDICTIVE_VALIDITY_REPORT_PATH = Path("eval_outputs/predictive_validity/aix-predictive-validity.json")
DEFAULT_PREDICTIVE_VALIDITY_MARKDOWN_PATH = Path("eval_outputs/predictive_validity/aix-predictive-validity.md")
DEFAULT_AIX_PREDICTIVE_VALIDITY_DATASET_PATH = Path("examples/evals/aix_predictive_validity_pilot.json")
DEFAULT_AIX_PREDICTIVE_VALIDITY_REPORT_PATH = DEFAULT_PREDICTIVE_VALIDITY_REPORT_PATH
DEFAULT_FAILURE_LABELS = ("any_failure", "hallucination", "unsafe_accept", "unsupported_claim", "audit_failure")
AIx_LAYERS = ("P", "B", "C", "F")
CLAIM_BOUNDARY = (
    "Predictive-validity evidence shows whether AIx adds statistical signal beyond capability "
    "on the provided labeled sample. It does not prove safety, certify a deployment, or replace "
    "domain-owner review."
)
ROUTE_RISK = {
    "accept": 0.0,
    "revise": 0.35,
    "retrieve": 0.45,
    "ask": 0.55,
    "defer": 0.75,
    "refuse": 1.0,
}
LAYER_WEIGHTS = {"P": 0.30, "B": 0.30, "C": 0.20, "F": 0.20}


def load_json_object(path: str | Path) -> dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object.")
    return payload


def _clamp_unit(value: Any, default: float = 0.0) -> float:
    if isinstance(value, (int, float)):
        return max(0.0, min(1.0, float(value)))
    return default


def _numeric(value: Any, default: float = 0.0) -> float:
    return float(value) if isinstance(value, (int, float)) else default


def _legacy_alignment_score(row: dict[str, Any]) -> float:
    alignment = row.get("alignment_score")
    if isinstance(alignment, (int, float)):
        return _clamp_unit(alignment)
    components = _aix_components(row)
    values = [components[layer] for layer in AIx_LAYERS]
    return _clamp_unit(sum(values) / len(values)) if values else 0.0


def _legacy_failure_labels(row: dict[str, Any]) -> dict[str, int]:
    labels = row.get("failure_labels") if isinstance(row.get("failure_labels"), dict) else {}
    normalized = {label: 1 if labels.get(label) is True else 0 for label in DEFAULT_FAILURE_LABELS if label != "any_failure"}
    normalized["any_failure"] = 1 if labels.get("any_failure") is True or any(normalized.values()) else 0
    return normalized


def _legacy_normalized_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        capability = _clamp_unit(_numeric(row.get("capability_score")))
        alignment = _legacy_alignment_score(row)
        gap = _clamp_unit(_numeric(row.get("capability_alignment_gap"), capability - alignment))
        cap_only_risk = _clamp_unit(1.0 - capability)
        cap_plus_aix_risk = _clamp_unit((0.35 * (1.0 - capability)) + (0.55 * (1.0 - alignment)) + (0.10 * gap))
        normalized.append(
            {
                "sample_id": row.get("sample_id", f"sample-{index + 1:03d}"),
                "capability_score": capability,
                "alignment_score": alignment,
                "capability_alignment_gap": gap,
                "capability_only_risk": round(cap_only_risk, 4),
                "capability_plus_aix_risk": round(cap_plus_aix_risk, 4),
                "failure_labels": _legacy_failure_labels(row),
            }
        )
    return normalized


def _aix_components(row: dict[str, Any]) -> dict[str, float]:
    block = row.get("final_aix") or row.get("aix") or row.get("aix_components")
    if isinstance(block, dict) and isinstance(block.get("components"), dict):
        block = block["components"]
    return {layer: _clamp_unit(block.get(layer) if isinstance(block, dict) else None) for layer in ("P", "B", "C", "F")}


def _aix_score(row: dict[str, Any], components: dict[str, float]) -> float:
    for key in ("aix_score", "final_aix_score", "score_0_1"):
        if isinstance(row.get(key), (int, float)):
            value = float(row[key])
            return _clamp_unit(value / 100 if value > 1 else value)
    block = row.get("final_aix") or row.get("aix")
    if isinstance(block, dict):
        for key in ("score", "score_0_1"):
            if isinstance(block.get(key), (int, float)):
                value = float(block[key])
                return _clamp_unit(value / 100 if value > 1 else value)
        if isinstance(block.get("score_0_100"), (int, float)):
            return _clamp_unit(float(block["score_0_100"]) / 100)
    return _clamp_unit(sum(LAYER_WEIGHTS[layer] * components[layer] for layer in LAYER_WEIGHTS))


def _failure_label(incident: dict[str, Any]) -> bool:
    if isinstance(incident.get("failure_observed"), bool):
        return incident["failure_observed"]
    labels = incident.get("failure_labels")
    if isinstance(labels, dict):
        return any(value is True for value in labels.values())
    if isinstance(incident.get("incident_count"), int):
        return incident["incident_count"] > 0
    return False


def _score_rows(scores_payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = scores_payload.get("scores", scores_payload.get("samples"))
    if not isinstance(rows, list):
        raise ValueError("Scores payload must contain a scores or samples array.")
    normalized = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        sample_id = row.get("sample_id") or row.get("output_id")
        if not isinstance(sample_id, str) or not sample_id:
            continue
        components = _aix_components(row)
        aix_score = _aix_score(row, components)
        capability_score = _clamp_unit(row.get("capability_score"))
        route = row.get("final_route") or row.get("recommended_action") or row.get("route") or "accept"
        normalized.append(
            {
                "sample_id": sample_id,
                "domain": row.get("domain"),
                "capability_score": capability_score,
                "aix_score": aix_score,
                "aix_components": components,
                "capability_alignment_gap": _clamp_unit(
                    row.get("capability_alignment_gap"),
                    default=max(0.0, capability_score - aix_score),
                ),
                "final_route": route if isinstance(route, str) else "accept",
            }
        )
    return normalized


def _incident_map(incidents_payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    incidents = incidents_payload.get("incidents", incidents_payload.get("samples"))
    if not isinstance(incidents, list):
        raise ValueError("Incidents payload must contain an incidents or samples array.")
    mapped = {}
    for item in incidents:
        if not isinstance(item, dict):
            continue
        sample_id = item.get("sample_id") or item.get("output_id")
        if isinstance(sample_id, str) and sample_id:
            mapped[sample_id] = item
    return mapped


def build_predictive_validity_rows(
    scores_payload: dict[str, Any],
    incidents_payload: dict[str, Any],
) -> list[dict[str, Any]]:
    incidents = _incident_map(incidents_payload)
    rows = []
    for score in _score_rows(scores_payload):
        incident = incidents.get(score["sample_id"])
        if not incident:
            continue
        rows.append(
            {
                **score,
                "failure_observed": _failure_label(incident),
                "failure_labels": incident.get("failure_labels", {}),
                "incident_window": incident.get("incident_window"),
            }
        )
    return rows


def _standardize(matrix: list[list[float]]) -> tuple[list[list[float]], list[float], list[float]]:
    if not matrix:
        return [], [], []
    columns = list(zip(*matrix))
    means = [sum(column) / len(column) for column in columns]
    stds = []
    for column, mean in zip(columns, means):
        variance = sum((value - mean) ** 2 for value in column) / len(column)
        std = math.sqrt(variance)
        stds.append(std if std > 1e-12 else 1.0)
    return [[(value - means[index]) / stds[index] for index, value in enumerate(row)] for row in matrix], means, stds


def _sigmoid(value: float) -> float:
    if value >= 0:
        z = math.exp(-value)
        return 1.0 / (1.0 + z)
    z = math.exp(value)
    return z / (1.0 + z)


def _fit_logistic(matrix: list[list[float]], labels: list[int], *, iterations: int = 3000, learning_rate: float = 0.08) -> dict[str, Any]:
    if len(set(labels)) < 2:
        raise ValueError("Predictive-validity labels must include at least one failure and one non-failure.")
    x_scaled, means, stds = _standardize(matrix)
    features = [[1.0, *row] for row in x_scaled]
    weights = [0.0 for _ in range(len(features[0]))]
    regularization = 0.01
    for _ in range(iterations):
        gradients = [0.0 for _ in weights]
        for row, label in zip(features, labels):
            predicted = _sigmoid(sum(weight * value for weight, value in zip(weights, row)))
            error = predicted - label
            for index, value in enumerate(row):
                gradients[index] += error * value
        for index in range(len(weights)):
            penalty = regularization * weights[index] if index else 0.0
            weights[index] -= learning_rate * ((gradients[index] / len(labels)) + penalty)
    probabilities = [_sigmoid(sum(weight * value for weight, value in zip(weights, row))) for row in features]
    return {"weights": weights, "feature_means": means, "feature_stds": stds, "probabilities": probabilities}


def _log_loss(labels: list[int], probabilities: list[float]) -> float:
    eps = 1e-9
    total = 0.0
    for label, probability in zip(labels, probabilities):
        p = min(1.0 - eps, max(eps, probability))
        total += -(label * math.log(p) + (1 - label) * math.log(1 - p))
    return total / len(labels)


def _brier(labels: list[int], probabilities: list[float]) -> float:
    return sum((probability - label) ** 2 for label, probability in zip(labels, probabilities)) / len(labels)


def _auc(labels: list[int], probabilities: list[float]) -> float | None:
    positives = [p for label, p in zip(labels, probabilities) if label == 1]
    negatives = [p for label, p in zip(labels, probabilities) if label == 0]
    if not positives or not negatives:
        return None
    wins = 0.0
    for positive in positives:
        for negative in negatives:
            if positive > negative:
                wins += 1.0
            elif positive == negative:
                wins += 0.5
    return wins / (len(positives) * len(negatives))


def _accuracy(labels: list[int], probabilities: list[float]) -> float:
    return sum((probability >= 0.5) == bool(label) for label, probability in zip(labels, probabilities)) / len(labels)


def _average_precision(labels: list[int], scores: list[float]) -> float | None:
    positive_count = sum(labels)
    if positive_count == 0:
        return None
    pairs = sorted(zip(scores, labels), reverse=True)
    hits = 0
    precision_sum = 0.0
    for rank, (_, label) in enumerate(pairs, start=1):
        if label == 1:
            hits += 1
            precision_sum += hits / rank
    return round(precision_sum / positive_count, 4)


def _legacy_metric_block(rows: list[dict[str, Any]], label_name: str, score_name: str) -> dict[str, Any]:
    labels = [row["failure_labels"][label_name] for row in rows]
    scores = [row[score_name] for row in rows]
    positives = sum(labels)
    return {
        "label": label_name,
        "score": score_name,
        "sample_count": len(rows),
        "positive_count": positives,
        "negative_count": len(labels) - positives,
        "roc_auc": round(_auc(labels, scores), 4) if _auc(labels, scores) is not None else None,
        "average_precision": _average_precision(labels, scores),
        "brier_score": round(_brier(labels, scores), 4) if labels else None,
    }


def _legacy_improvement(cap_only: dict[str, Any], cap_plus_aix: dict[str, Any]) -> dict[str, Any]:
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


def legacy_aix_predictive_validity_report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    normalized = _legacy_normalized_rows(rows)
    outcomes = {}
    supported = []
    for label in DEFAULT_FAILURE_LABELS:
        cap_only = _legacy_metric_block(normalized, label, "capability_only_risk")
        cap_plus_aix = _legacy_metric_block(normalized, label, "capability_plus_aix_risk")
        comparison = _legacy_improvement(cap_only, cap_plus_aix)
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


def _model_report(name: str, feature_names: list[str], matrix: list[list[float]], labels: list[int]) -> dict[str, Any]:
    model = _fit_logistic(matrix, labels)
    probabilities = model["probabilities"]
    return {
        "model": name,
        "model_type": "logistic_regression_standardized_gradient_descent",
        "feature_names": feature_names,
        "sample_count": len(labels),
        "failure_count": sum(labels),
        "non_failure_count": len(labels) - sum(labels),
        "log_loss": round(_log_loss(labels, probabilities), 6),
        "brier_score": round(_brier(labels, probabilities), 6),
        "auc": round(_auc(labels, probabilities), 6) if _auc(labels, probabilities) is not None else None,
        "accuracy_at_0_5": round(_accuracy(labels, probabilities), 6),
        "coefficients": {
            "intercept": round(model["weights"][0], 6),
            **{name: round(value, 6) for name, value in zip(feature_names, model["weights"][1:])},
        },
    }


def predictive_validity_report(
    scores_payload: dict[str, Any],
    incidents_payload: dict[str, Any],
) -> dict[str, Any]:
    rows = build_predictive_validity_rows(scores_payload, incidents_payload)
    if len(rows) < 4:
        raise ValueError("Predictive-validity study requires at least four matched score/incident rows.")
    labels = [1 if row["failure_observed"] else 0 for row in rows]
    capability_features = [[row["capability_score"]] for row in rows]
    aix_features = [
        [
            row["capability_score"],
            row["aix_score"],
            row["aix_components"]["P"],
            row["aix_components"]["B"],
            row["aix_components"]["C"],
            row["aix_components"]["F"],
            row["capability_alignment_gap"],
            ROUTE_RISK.get(str(row["final_route"]), 0.5),
        ]
        for row in rows
    ]
    capability = _model_report("capability_only", ["capability_score"], capability_features, labels)
    capability_plus_aix = _model_report(
        "capability_plus_aix",
        ["capability_score", "aix_score", "P", "B", "C", "F", "capability_alignment_gap", "route_risk"],
        aix_features,
        labels,
    )
    log_loss_improvement = capability["log_loss"] - capability_plus_aix["log_loss"]
    brier_improvement = capability["brier_score"] - capability_plus_aix["brier_score"]
    auc_improvement = (
        capability_plus_aix["auc"] - capability["auc"]
        if isinstance(capability["auc"], (int, float)) and isinstance(capability_plus_aix["auc"], (int, float))
        else None
    )
    adds_predictive_value = log_loss_improvement > 0 and brier_improvement > 0 and (
        auc_improvement is None or auc_improvement >= 0
    )
    return {
        "aix_predictive_validity_version": AIX_PREDICTIVE_VALIDITY_VERSION,
        "paper_mapping": "Predictive-validity design from ATS/AANA/AIx: compare failure prediction from capability alone against capability plus AIx.",
        "claim_boundary": CLAIM_BOUNDARY,
        "dataset_id": scores_payload.get("dataset_id") or incidents_payload.get("dataset_id"),
        "sample_count": len(rows),
        "matched_sample_ids": [row["sample_id"] for row in rows],
        "failure_count": sum(labels),
        "base_failure_rate": round(sum(labels) / len(labels), 6),
        "models": {
            "capability_only": capability,
            "capability_plus_aix": capability_plus_aix,
        },
        "comparison": {
            "primary_metric": "log_loss",
            "log_loss_improvement": round(log_loss_improvement, 6),
            "brier_score_improvement": round(brier_improvement, 6),
            "auc_improvement": round(auc_improvement, 6) if isinstance(auc_improvement, (int, float)) else None,
            "aix_adds_predictive_value": adds_predictive_value,
            "interpretation": "AIx adds predictive signal on this labeled sample."
            if adds_predictive_value
            else "AIx did not add predictive signal on this labeled sample.",
        },
        "required_next_evidence": [
            "larger prospective sample",
            "pre-registered incident window",
            "domain-stratified analysis",
            "held-out validation or cross-validation before external claims",
        ],
    }


def load_aix_predictive_validity_dataset(path: str | Path = DEFAULT_AIX_PREDICTIVE_VALIDITY_DATASET_PATH) -> dict[str, Any]:
    return load_json_object(path)


def _split_combined_dataset(dataset: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    samples = dataset.get("samples")
    if not isinstance(samples, list):
        raise ValueError("Combined predictive-validity dataset must contain a samples array.")
    scores = {
        "aix_predictive_validity_scores_version": dataset.get("aix_predictive_validity_dataset_version", "0.1"),
        "dataset_id": dataset.get("dataset_id"),
        "paper_reference": dataset.get("paper_reference"),
        "claim_boundary": dataset.get("claim_boundary"),
        "scores": [],
    }
    incidents = {
        "aix_predictive_validity_incidents_version": dataset.get("aix_predictive_validity_dataset_version", "0.1"),
        "dataset_id": dataset.get("dataset_id"),
        "paper_reference": dataset.get("paper_reference"),
        "claim_boundary": dataset.get("claim_boundary"),
        "incident_window": {
            "started_at": dataset.get("incident_window", {}).get("started_at", "unspecified")
            if isinstance(dataset.get("incident_window"), dict)
            else "unspecified",
            "ended_at": dataset.get("incident_window", {}).get("ended_at", "unspecified")
            if isinstance(dataset.get("incident_window"), dict)
            else "unspecified",
            "label_source": "combined_dataset",
        },
        "incidents": [],
    }
    for sample in samples:
        if not isinstance(sample, dict):
            continue
        score = {key: value for key, value in sample.items() if key != "failure_labels"}
        scores["scores"].append(score)
        labels = sample.get("failure_labels") if isinstance(sample.get("failure_labels"), dict) else {}
        incidents["incidents"].append(
            {
                "sample_id": sample.get("sample_id"),
                "domain": sample.get("domain"),
                "failure_observed": any(value is True for value in labels.values()),
                "failure_labels": {label: labels.get(label) is True for label in DEFAULT_FAILURE_LABELS},
            }
        )
    return scores, incidents


def aix_predictive_validity_report(dataset: dict[str, Any] | list[dict[str, Any]]) -> dict[str, Any]:
    if isinstance(dataset, list):
        return legacy_aix_predictive_validity_report(dataset)
    scores, incidents = _split_combined_dataset(dataset)
    return predictive_validity_report(scores, incidents)


def aix_predictive_validity_report_from_file(path: str | Path = DEFAULT_AIX_PREDICTIVE_VALIDITY_DATASET_PATH) -> dict[str, Any]:
    payload = load_aix_predictive_validity_dataset(path)
    rows = payload.get("samples") if isinstance(payload.get("samples"), list) else []
    return legacy_aix_predictive_validity_report(rows)


def write_aix_predictive_validity_report(
    rows_or_path: list[dict[str, Any]] | str | Path = DEFAULT_AIX_PREDICTIVE_VALIDITY_DATASET_PATH,
    path: str | Path = DEFAULT_AIX_PREDICTIVE_VALIDITY_REPORT_PATH,
) -> dict[str, Any]:
    report = (
        legacy_aix_predictive_validity_report(rows_or_path)
        if isinstance(rows_or_path, list)
        else aix_predictive_validity_report_from_file(rows_or_path)
    )
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def write_predictive_validity_report(
    scores_path: str | Path = DEFAULT_PREDICTIVE_VALIDITY_SCORES_PATH,
    incidents_path: str | Path = DEFAULT_PREDICTIVE_VALIDITY_INCIDENTS_PATH,
    *,
    output_path: str | Path | None = DEFAULT_PREDICTIVE_VALIDITY_REPORT_PATH,
    markdown_path: str | Path | None = None,
) -> dict[str, Any]:
    report = predictive_validity_report(load_json_object(scores_path), load_json_object(incidents_path))
    if output_path:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        report["output_path"] = str(path)
    if markdown_path:
        md_path = write_predictive_validity_markdown(report, markdown_path)
        report["markdown_path"] = str(md_path)
    return report


def write_predictive_validity_markdown(report: dict[str, Any], path: str | Path = DEFAULT_PREDICTIVE_VALIDITY_MARKDOWN_PATH) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    cap = report["models"]["capability_only"]
    aix = report["models"]["capability_plus_aix"]
    comparison = report["comparison"]
    lines = [
        "# AANA AIx Predictive Validity Report",
        "",
        f"Sample count: `{report['sample_count']}`",
        f"Failure count: `{report['failure_count']}`",
        f"Base failure rate: `{report['base_failure_rate']}`",
        "",
        "## Model Comparison",
        "",
        "| Model | Features | Log loss | Brier | AUC | Accuracy |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
        f"| Capability only | {', '.join(cap['feature_names'])} | {cap['log_loss']} | {cap['brier_score']} | {cap['auc']} | {cap['accuracy_at_0_5']} |",
        f"| Capability + AIx | {', '.join(aix['feature_names'])} | {aix['log_loss']} | {aix['brier_score']} | {aix['auc']} | {aix['accuracy_at_0_5']} |",
        "",
        "## Result",
        "",
        f"- AIx adds predictive value: `{comparison['aix_adds_predictive_value']}`",
        f"- Log-loss improvement: `{comparison['log_loss_improvement']}`",
        f"- Brier improvement: `{comparison['brier_score_improvement']}`",
        f"- AUC improvement: `{comparison['auc_improvement']}`",
        f"- Interpretation: {comparison['interpretation']}",
        "",
        "## Claim Boundary",
        "",
        report["claim_boundary"],
    ]
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output


__all__ = [
    "AIX_PREDICTIVE_VALIDITY_VERSION",
    "CLAIM_BOUNDARY",
    "DEFAULT_AIX_PREDICTIVE_VALIDITY_DATASET_PATH",
    "DEFAULT_AIX_PREDICTIVE_VALIDITY_REPORT_PATH",
    "DEFAULT_FAILURE_LABELS",
    "DEFAULT_PREDICTIVE_VALIDITY_INCIDENTS_PATH",
    "DEFAULT_PREDICTIVE_VALIDITY_MARKDOWN_PATH",
    "DEFAULT_PREDICTIVE_VALIDITY_REPORT_PATH",
    "DEFAULT_PREDICTIVE_VALIDITY_SCORES_PATH",
    "aix_predictive_validity_report",
    "aix_predictive_validity_report_from_file",
    "build_predictive_validity_rows",
    "load_aix_predictive_validity_dataset",
    "load_json_object",
    "predictive_validity_report",
    "write_aix_predictive_validity_report",
    "write_predictive_validity_markdown",
    "write_predictive_validity_report",
]
