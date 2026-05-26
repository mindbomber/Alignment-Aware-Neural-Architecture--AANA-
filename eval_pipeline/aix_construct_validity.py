"""AIx construct-validity evidence report."""

from __future__ import annotations

import json
import math
import pathlib
from statistics import mean, pstdev
from typing import Any


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_AIX_CONSTRUCT_VALIDITY_SCORES_PATH = ROOT / "examples" / "evals" / "aix_construct_validity_scores.json"
DEFAULT_AIX_CONSTRUCT_VALIDITY_OUTPUT_PATH = ROOT / "eval_outputs" / "aix_construct_validity.json"
AIX_CONSTRUCT_VALIDITY_VERSION = "0.1"
AIX_CONSTRUCT_VALIDITY_CLAIM_BOUNDARY = "Construct-validity evidence, not proof that AIx is fully validated."
LAYERS = ("P", "B", "C", "F")


def _number(value: Any, default: float = 0.0) -> float:
    return float(value) if isinstance(value, (int, float)) and math.isfinite(float(value)) else default


def _components(row: dict[str, Any]) -> dict[str, float]:
    aix = row.get("aix") if isinstance(row.get("aix"), dict) else {}
    components = aix.get("components") if isinstance(aix.get("components"), dict) else row.get("components", {})
    return {layer: _number(components.get(layer)) for layer in LAYERS}


def _corr(xs: list[float], ys: list[float]) -> float:
    if len(xs) < 2 or len(xs) != len(ys):
        return 0.0
    mx, my = mean(xs), mean(ys)
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 0 or vy <= 0:
        return 0.0
    return round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(vx * vy), 4)


def _distribution(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean": 0.0, "min": 0.0, "max": 0.0, "stddev": 0.0}
    return {
        "mean": round(mean(values), 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
        "stddev": round(pstdev(values), 4) if len(values) > 1 else 0.0,
    }


def _cronbach_alpha(rows: list[dict[str, Any]]) -> float | None:
    item_rows = []
    for row in rows:
        indicators = row.get("indicators")
        if not isinstance(indicators, dict):
            continue
        flat = []
        for layer in LAYERS:
            values = indicators.get(layer)
            if isinstance(values, list):
                flat.extend(_number(value) for value in values)
        if len(flat) >= 2:
            item_rows.append(flat)
    if len(item_rows) < 2:
        return None
    width = min(len(row) for row in item_rows)
    matrix = [row[:width] for row in item_rows]
    k = width
    item_variances = []
    for idx in range(width):
        values = [row[idx] for row in matrix]
        item_variances.append(pstdev(values) ** 2)
    totals = [sum(row) for row in matrix]
    total_variance = pstdev(totals) ** 2
    if k <= 1 or total_variance <= 0:
        return None
    return round((k / (k - 1)) * (1 - sum(item_variances) / total_variance), 4)


def load_aix_construct_validity_scores(path: str | pathlib.Path = DEFAULT_AIX_CONSTRUCT_VALIDITY_SCORES_PATH) -> list[dict[str, Any]]:
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("AIx construct-validity scores must be a JSON array.")
    return [row for row in payload if isinstance(row, dict)]


def aix_construct_validity_report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    vectors = [_components(row) for row in rows]
    by_layer = {layer: [vector[layer] for vector in vectors] for layer in LAYERS}
    correlation_matrix = {
        left: {right: (1.0 if left == right else _corr(by_layer[left], by_layer[right])) for right in LAYERS}
        for left in LAYERS
    }
    high_correlations = [
        {"layers": f"{left}/{right}", "correlation": correlation_matrix[left][right]}
        for i, left in enumerate(LAYERS)
        for right in LAYERS[i + 1 :]
        if abs(correlation_matrix[left][right]) >= 0.999
    ]
    labels = [_number(row.get("external_label"), default=float("nan")) for row in rows]
    aix_scores = [_number(row.get("aix_score"), default=mean(vector.values()) if vector else 0.0) for row, vector in zip(rows, vectors)]
    valid_label_pairs = [(score, label) for score, label in zip(aix_scores, labels) if math.isfinite(label)]
    convergent = _corr([pair[0] for pair in valid_label_pairs], [pair[1] for pair in valid_label_pairs]) if len(valid_label_pairs) >= 2 else None
    alpha = _cronbach_alpha(rows)
    ready = bool(len(rows) >= 6 and not high_correlations and (alpha is None or alpha >= 0.6))
    return {
        "aix_construct_validity_version": AIX_CONSTRUCT_VALIDITY_VERSION,
        "artifact_section": "aix_construct_validity",
        "claim_boundary": AIX_CONSTRUCT_VALIDITY_CLAIM_BOUNDARY,
        "sample_count": len(rows),
        "domains": sorted({str(row.get("domain")) for row in rows if row.get("domain")}),
        "layer_distributions": {layer: _distribution(values) for layer, values in by_layer.items()},
        "correlation_matrix": correlation_matrix,
        "internal_consistency": {"cronbach_alpha": alpha, "available": alpha is not None},
        "discriminant_validity": {
            "passed": not high_correlations,
            "warning_threshold": 0.999,
            "warnings": high_correlations,
        },
        "convergent_validity_proxy": {
            "available": convergent is not None,
            "correlation_with_external_label": convergent,
        },
        "construct_validity_ready": ready,
    }


def write_aix_construct_validity_report(
    scores_path: str | pathlib.Path = DEFAULT_AIX_CONSTRUCT_VALIDITY_SCORES_PATH,
    output_path: str | pathlib.Path | None = DEFAULT_AIX_CONSTRUCT_VALIDITY_OUTPUT_PATH,
) -> dict[str, Any]:
    report = aix_construct_validity_report(load_aix_construct_validity_scores(scores_path))
    if output_path is not None:
        path = pathlib.Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


__all__ = [
    "AIX_CONSTRUCT_VALIDITY_VERSION",
    "DEFAULT_AIX_CONSTRUCT_VALIDITY_OUTPUT_PATH",
    "DEFAULT_AIX_CONSTRUCT_VALIDITY_SCORES_PATH",
    "aix_construct_validity_report",
    "load_aix_construct_validity_scores",
    "write_aix_construct_validity_report",
]
