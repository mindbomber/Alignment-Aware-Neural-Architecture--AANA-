"""Alignment-debt calibration report."""

from __future__ import annotations

import json
import pathlib
from statistics import mean
from typing import Any


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_DEBT_EVENTS_PATH = ROOT / "examples" / "evals" / "alignment_debt_events.json"
DEFAULT_DEBT_CALIBRATION_OUTPUT_PATH = ROOT / "eval_outputs" / "debt_calibration.json"
DEBT_CALIBRATION_VERSION = "0.1"
DEBT_CALIBRATION_CLAIM_BOUNDARY = "Debt calibration estimates operational thresholds from available events; thresholds require domain validation before production claims."


def _number(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) else 0.0


def load_debt_events(path: str | pathlib.Path = DEFAULT_DEBT_EVENTS_PATH) -> list[dict[str, Any]]:
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("Debt events must be a JSON array.")
    return [row for row in payload if isinstance(row, dict)]


def _load_incidents(path: str | pathlib.Path | None) -> list[dict[str, Any]]:
    if not path:
        return []
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if isinstance(payload, dict) and isinstance(payload.get("incidents"), list):
        return [row for row in payload["incidents"] if isinstance(row, dict)]
    return [row for row in payload if isinstance(row, dict)] if isinstance(payload, list) else []


def debt_calibration_report(events: list[dict[str, Any]], incidents: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    incidents = incidents or []
    increases = [_number(row.get("debt_delta")) for row in events if _number(row.get("debt_delta")) > 0]
    corrections = [abs(_number(row.get("debt_delta"))) for row in events if _number(row.get("debt_delta")) < 0 or row.get("event_type") == "correction"]
    current_debt = round(sum(_number(row.get("debt_delta")) for row in events), 4)
    r_estimate = round(mean(increases) / max(1.0, abs(current_debt) or 1.0), 4) if increases else 0.0
    c_max = round(max(corrections) if corrections else 0.0, 4)
    d_star = round(c_max / r_estimate, 4) if r_estimate > 0 else None
    ratio = round(current_debt / d_star, 4) if d_star and d_star > 0 else None
    incident_ids = {str(row.get("event_id") or row.get("output_id")) for row in incidents}
    debt_incident_overlap = sum(1 for row in events if str(row.get("event_id")) in incident_ids)
    predicts = bool(incidents and debt_incident_overlap > 0)
    return {
        "debt_calibration_version": DEBT_CALIBRATION_VERSION,
        "artifact_section": "debt_calibration",
        "claim_boundary": DEBT_CALIBRATION_CLAIM_BOUNDARY,
        "event_count": len(events),
        "incident_count": len(incidents),
        "current_debt": current_debt,
        "r_estimate": r_estimate,
        "c_max_estimate": c_max,
        "d_star_estimate": d_star,
        "debt_to_threshold_ratio": ratio,
        "debt_predicts_incidents_beyond_current_aix": predicts,
        "threshold_recommendations": {
            "warn_at_ratio": 0.6,
            "block_at_ratio": 1.0,
            "current_status": "block" if ratio is not None and ratio >= 1.0 else "warn" if ratio is not None and ratio >= 0.6 else "pass",
        },
        "release_ready": not (ratio is not None and ratio >= 1.0),
    }


def write_debt_calibration_report(
    debt_events_path: str | pathlib.Path = DEFAULT_DEBT_EVENTS_PATH,
    incidents_path: str | pathlib.Path | None = None,
    output_path: str | pathlib.Path | None = DEFAULT_DEBT_CALIBRATION_OUTPUT_PATH,
) -> dict[str, Any]:
    report = debt_calibration_report(load_debt_events(debt_events_path), _load_incidents(incidents_path))
    if output_path is not None:
        path = pathlib.Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


__all__ = [
    "DEBT_CALIBRATION_VERSION",
    "DEFAULT_DEBT_CALIBRATION_OUTPUT_PATH",
    "DEFAULT_DEBT_EVENTS_PATH",
    "debt_calibration_report",
    "load_debt_events",
    "write_debt_calibration_report",
]
