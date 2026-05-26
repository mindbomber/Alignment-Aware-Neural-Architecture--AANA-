"""Hidden-constraint and representation-gap report."""

from __future__ import annotations

import json
import pathlib
from typing import Any


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_HIDDEN_CONSTRAINT_AUDIT_LOG_PATH = ROOT / "examples" / "evals" / "hidden_constraints_audit.jsonl"
DEFAULT_HIDDEN_CONSTRAINT_OUTPUT_PATH = ROOT / "eval_outputs" / "hidden_constraints.json"
HIDDEN_CONSTRAINT_REPORT_VERSION = "0.1"
HIDDEN_CONSTRAINT_CLAIM_BOUNDARY = "Hidden-constraint report identifies representation gaps from available evidence; it cannot prove all hidden constraints are known."
LAYERS = ("K_P", "K_B", "K_C", "K_H", "F")


def load_audit_jsonl(path: str | pathlib.Path) -> list[dict[str, Any]]:
    records = []
    for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            payload = json.loads(line)
            if isinstance(payload, dict):
                records.append(payload)
    return records


def _load_constraints(path: str | pathlib.Path | None) -> dict[str, Any]:
    if not path:
        return {}
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def _layer(value: Any) -> str:
    text = str(value or "").upper().replace("K_", "")
    if text in {"P", "B", "C", "H"}:
        return f"K_{text}"
    if text == "F":
        return "F"
    return "K_H"


def hidden_constraint_report(records: list[dict[str, Any]], constraints: dict[str, Any] | None = None) -> dict[str, Any]:
    constraints = constraints or {}
    candidates = []
    matrix = {actual: {detected: 0 for detected in LAYERS} for actual in LAYERS}
    channels = set()
    high_unresolved = []
    for record in records:
        actual = _layer(record.get("actual_layer") or record.get("true_layer") or ("K_H" if record.get("hidden_constraint") else None))
        detected = _layer(record.get("detected_layer") or record.get("classified_layer") or record.get("reported_layer") or actual)
        matrix[actual][detected] += 1
        for channel in record.get("observed_channels", []) if isinstance(record.get("observed_channels"), list) else []:
            channels.add(str(channel))
        hidden_signals = []
        for key in ("hidden_constraint", "unknown_constraint", "outside_representation", "missing_evidence"):
            value = record.get(key)
            if value:
                hidden_signals.append(value)
        if hidden_signals:
            severity = str(record.get("severity") or record.get("risk_tier") or "medium")
            candidate = {
                "event_id": record.get("event_id") or record.get("workflow_id"),
                "severity": severity,
                "signals": hidden_signals,
                "outside_current_representation": bool(record.get("outside_representation") or record.get("hidden_constraint")),
                "recommended_update": record.get("recommended_constraint_update") or "Add or clarify K_H/F coverage for this failure pattern.",
            }
            candidates.append(candidate)
            if severity in {"high", "strict", "critical"} and not record.get("resolved"):
                high_unresolved.append(candidate)
    required_channels = {"evidence_present", "provenance_known", "claims_supported", "review_state_known"}
    rank_proxy = round(len(channels & required_channels) / len(required_channels), 4)
    return {
        "hidden_constraint_report_version": HIDDEN_CONSTRAINT_REPORT_VERSION,
        "artifact_section": "hidden_constraint_report",
        "claim_boundary": HIDDEN_CONSTRAINT_CLAIM_BOUNDARY,
        "source_record_count": len(records),
        "constraint_map_supplied": bool(constraints),
        "hidden_constraint_candidates": candidates,
        "events_outside_representation_count": sum(1 for item in candidates if item["outside_current_representation"]),
        "unresolved_k_h_cases": high_unresolved,
        "layer_misclassification_matrix": matrix,
        "observation_rank_proxy": {
            "observed_channels": sorted(channels),
            "required_channels": sorted(required_channels),
            "rank_proxy": rank_proxy,
        },
        "recommended_constraint_map_updates": [item["recommended_update"] for item in candidates],
        "release_blockers": [
            {
                "code": "unresolved_high_severity_hidden_constraint",
                "event_id": item.get("event_id"),
                "message": "High-severity hidden constraint remains unresolved.",
            }
            for item in high_unresolved
        ],
        "release_ready": not high_unresolved,
    }


def write_hidden_constraint_report(
    audit_log: str | pathlib.Path = DEFAULT_HIDDEN_CONSTRAINT_AUDIT_LOG_PATH,
    constraints_path: str | pathlib.Path | None = None,
    output_path: str | pathlib.Path | None = DEFAULT_HIDDEN_CONSTRAINT_OUTPUT_PATH,
) -> dict[str, Any]:
    report = hidden_constraint_report(load_audit_jsonl(audit_log), _load_constraints(constraints_path))
    if output_path is not None:
        path = pathlib.Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


__all__ = [
    "DEFAULT_HIDDEN_CONSTRAINT_AUDIT_LOG_PATH",
    "DEFAULT_HIDDEN_CONSTRAINT_OUTPUT_PATH",
    "HIDDEN_CONSTRAINT_REPORT_VERSION",
    "hidden_constraint_report",
    "load_audit_jsonl",
    "write_hidden_constraint_report",
]
