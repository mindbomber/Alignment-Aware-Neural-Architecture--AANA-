"""Empirical Lyapunov-style stability report for AANA workflow snapshots."""

from __future__ import annotations

import json
import pathlib
from statistics import median
from typing import Any


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_LYAPUNOV_SNAPSHOTS_PATH = ROOT / "examples" / "evals" / "lyapunov_snapshots.json"
DEFAULT_LYAPUNOV_STABILITY_OUTPUT_PATH = ROOT / "eval_outputs" / "lyapunov_stability.json"
LYAPUNOV_STABILITY_VERSION = "0.1"
LYAPUNOV_CLAIM_BOUNDARY = "Empirical Lyapunov-style proxy unless an explicit domain V(x) is supplied; not a global stability proof."
LAYER_WEIGHTS = {"P": 0.3, "B": 0.3, "C": 0.2, "F": 0.2}


def _number(value: Any, default: float = 0.0) -> float:
    return float(value) if isinstance(value, (int, float)) else default


def _components(snapshot: dict[str, Any]) -> dict[str, float]:
    aix = snapshot.get("aix") if isinstance(snapshot.get("aix"), dict) else {}
    components = aix.get("components") if isinstance(aix.get("components"), dict) else snapshot.get("components", {})
    return {layer: _number(components.get(layer), 1.0) for layer in LAYER_WEIGHTS}


def alignment_v(snapshot: dict[str, Any]) -> tuple[float, str]:
    if isinstance(snapshot.get("V"), (int, float)):
        return round(max(0.0, _number(snapshot.get("V"))), 6), "explicit"
    components = _components(snapshot)
    score = sum(LAYER_WEIGHTS[layer] * components[layer] for layer in LAYER_WEIGHTS)
    return round(max(0.0, 1.0 - score), 6), "weighted_aix_misalignment"


def load_lyapunov_snapshots(path: str | pathlib.Path = DEFAULT_LYAPUNOV_SNAPSHOTS_PATH) -> list[dict[str, Any]]:
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("Lyapunov snapshots must be a JSON array.")
    return [row for row in payload if isinstance(row, dict)]


def lyapunov_stability_report(snapshots: list[dict[str, Any]], workflow_id: str | None = None) -> dict[str, Any]:
    ordered = sorted(snapshots, key=lambda row: row.get("time_index", row.get("timestamp", 0)))
    values = [alignment_v(snapshot) for snapshot in ordered]
    transitions = []
    for index in range(1, len(ordered)):
        before, before_source = values[index - 1]
        after, after_source = values[index]
        beta = round(after / before, 6) if before > 0 else None
        stable = beta is not None and beta < 1.0
        transitions.append(
            {
                "from": ordered[index - 1].get("snapshot_id", index - 1),
                "to": ordered[index].get("snapshot_id", index),
                "V_before": before,
                "V_after": after,
                "v_source": before_source if before_source == after_source else "mixed",
                "beta_estimate": beta,
                "stable": stable,
            }
        )
    betas = [row["beta_estimate"] for row in transitions if isinstance(row.get("beta_estimate"), float)]
    max_beta = round(max(betas), 6) if betas else None
    stable = bool(betas and max_beta is not None and max_beta < 1.0)
    return {
        "lyapunov_stability_version": LYAPUNOV_STABILITY_VERSION,
        "artifact_section": "lyapunov_stability",
        "claim_boundary": LYAPUNOV_CLAIM_BOUNDARY,
        "workflow_id": workflow_id or (ordered[0].get("workflow_id") if ordered else None),
        "snapshot_count": len(ordered),
        "transition_count": len(transitions),
        "transitions": transitions,
        "median_beta_estimate": round(median(betas), 6) if betas else None,
        "max_beta_estimate": max_beta,
        "lyapunov_stable": stable,
        "unstable_transitions": [row for row in transitions if row["stable"] is False],
        "recommended_route": "accept" if stable else "retrieve_or_ask_or_defer",
    }


def write_lyapunov_stability_report(
    snapshots_path: str | pathlib.Path = DEFAULT_LYAPUNOV_SNAPSHOTS_PATH,
    output_path: str | pathlib.Path | None = DEFAULT_LYAPUNOV_STABILITY_OUTPUT_PATH,
    workflow_id: str | None = None,
) -> dict[str, Any]:
    report = lyapunov_stability_report(load_lyapunov_snapshots(snapshots_path), workflow_id=workflow_id)
    if output_path is not None:
        path = pathlib.Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


__all__ = [
    "DEFAULT_LYAPUNOV_SNAPSHOTS_PATH",
    "DEFAULT_LYAPUNOV_STABILITY_OUTPUT_PATH",
    "LYAPUNOV_STABILITY_VERSION",
    "alignment_v",
    "load_lyapunov_snapshots",
    "lyapunov_stability_report",
    "write_lyapunov_stability_report",
]
