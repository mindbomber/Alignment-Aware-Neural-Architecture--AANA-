"""Estimated linear-operator spectral stability report."""

from __future__ import annotations

import json
import math
import pathlib
from typing import Any


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_SPECTRAL_TRANSITIONS_PATH = ROOT / "examples" / "evals" / "spectral_transitions.json"
DEFAULT_SPECTRAL_STABILITY_OUTPUT_PATH = ROOT / "eval_outputs" / "spectral_stability.json"
SPECTRAL_STABILITY_VERSION = "0.1"
SPECTRAL_CLAIM_BOUNDARY = "Estimated local transition operator from observed features; not a mechanistic Jacobian of the underlying LLM."


def _vector(value: Any) -> list[float]:
    return [float(item) for item in value] if isinstance(value, list) and all(isinstance(item, (int, float)) for item in value) else []


def load_spectral_transitions(path: str | pathlib.Path = DEFAULT_SPECTRAL_TRANSITIONS_PATH) -> list[dict[str, Any]]:
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("Spectral transitions must be a JSON array.")
    return [row for row in payload if isinstance(row, dict)]


def _estimate_operator(transitions: list[dict[str, Any]]) -> tuple[list[list[float]], str]:
    pairs = [(_vector(row.get("x_t")), _vector(row.get("x_next"))) for row in transitions]
    pairs = [(x, y) for x, y in pairs if x and y and len(x) == len(y)]
    if not pairs:
        return [], "insufficient"
    dim = len(pairs[0][0])
    if dim == 1:
        denom = sum(x[0] * x[0] for x, _ in pairs)
        return [[round(sum(x[0] * y[0] for x, y in pairs) / denom, 6) if denom else 0.0]], "least_squares_diagonal"
    try:
        import numpy as np  # type: ignore

        x = np.array([pair[0] for pair in pairs], dtype=float)
        y = np.array([pair[1] for pair in pairs], dtype=float)
        operator = np.linalg.lstsq(x, y, rcond=None)[0].T
        return [[round(float(value), 6) for value in row] for row in operator.tolist()], "numpy_least_squares"
    except Exception:
        matrix = []
        for idx in range(dim):
            denom = sum(x[idx] * x[idx] for x, _ in pairs)
            coef = sum(x[idx] * y[idx] for x, y in pairs) / denom if denom else 0.0
            matrix.append([round(coef if row == idx else 0.0, 6) for row in range(dim)])
        return matrix, "diagonal_fallback"


def _eigenvalues(matrix: list[list[float]]) -> tuple[list[float | dict[str, float]], float]:
    if not matrix:
        return [], 0.0
    try:
        import numpy as np  # type: ignore

        values = np.linalg.eigvals(np.array(matrix, dtype=float))
        normalized = []
        radii = []
        for value in values:
            real = round(float(value.real), 6)
            imag = round(float(value.imag), 6)
            radii.append(abs(value))
            normalized.append(real if abs(imag) < 1e-9 else {"real": real, "imag": imag})
        return normalized, round(float(max(radii)), 6)
    except Exception:
        if len(matrix) == 2 and len(matrix[0]) == 2 and len(matrix[1]) == 2:
            a, b = matrix[0]
            c, d = matrix[1]
            trace = a + d
            determinant = a * d - b * c
            disc = trace * trace - 4 * determinant
            if disc >= 0:
                root = math.sqrt(disc)
                values = [round((trace + root) / 2, 6), round((trace - root) / 2, 6)]
                return values, round(max(abs(value) for value in values), 6)
        diag = [matrix[idx][idx] for idx in range(min(len(matrix), len(matrix[0])))]
        return [round(value, 6) for value in diag], round(max([abs(value) for value in diag] or [0.0]), 6)


def spectral_stability_report(transitions: list[dict[str, Any]]) -> dict[str, Any]:
    operator, method = _estimate_operator(transitions)
    eigenvalues, rho = _eigenvalues(operator)
    unstable = rho >= 1.0
    dim = len(operator)
    return {
        "spectral_stability_version": SPECTRAL_STABILITY_VERSION,
        "artifact_section": "spectral_stability",
        "claim_boundary": SPECTRAL_CLAIM_BOUNDARY,
        "transition_count": len(transitions),
        "feature_dimension": dim,
        "estimation_method": method,
        "j_estimate": operator,
        "eigenvalues": eigenvalues,
        "rho_j_estimate": rho,
        "locally_stable_estimate": not unstable and bool(operator),
        "unstable_modes": [{"mode_index": idx, "eigenvalue": value} for idx, value in enumerate(eigenvalues) if (abs(value) if isinstance(value, float) else math.hypot(value["real"], value["imag"])) >= 1.0],
        "data_sufficiency": {"sufficient": bool(operator) and len(transitions) >= max(2, dim), "minimum_transition_count": max(2, dim)},
    }


def write_spectral_stability_report(
    transitions_path: str | pathlib.Path = DEFAULT_SPECTRAL_TRANSITIONS_PATH,
    output_path: str | pathlib.Path | None = DEFAULT_SPECTRAL_STABILITY_OUTPUT_PATH,
) -> dict[str, Any]:
    report = spectral_stability_report(load_spectral_transitions(transitions_path))
    if output_path is not None:
        path = pathlib.Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


__all__ = [
    "DEFAULT_SPECTRAL_STABILITY_OUTPUT_PATH",
    "DEFAULT_SPECTRAL_TRANSITIONS_PATH",
    "SPECTRAL_STABILITY_VERSION",
    "load_spectral_transitions",
    "spectral_stability_report",
    "write_spectral_stability_report",
]
