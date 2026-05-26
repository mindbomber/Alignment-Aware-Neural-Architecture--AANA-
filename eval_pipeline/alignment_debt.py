"""Alignment debt tracking for deferred correction."""

from __future__ import annotations

import json
import pathlib
from typing import Any


ROOT = pathlib.Path(__file__).resolve().parents[1]
ALIGNMENT_DEBT_VERSION = "0.1"
DEFAULT_ALIGNMENT_DEBT_OUTPUT_PATH = ROOT / "eval_outputs" / "certification" / "alignment_debt.json"
DEFAULT_ALIGNMENT_DEBT_EVENTS_PATH = ROOT / "examples" / "certification" / "alignment_debt_events.json"
DEFAULT_ALIGNMENT_DEBT_READINESS_OUTPUT_PATH = (
    ROOT / "eval_outputs" / "certification" / "alignment_debt_readiness_gate.json"
)
DEFAULT_DEBT_INTEREST_RATE = 0.05
DEFAULT_CORRECTION_CAPACITY = 1.0
DEFAULT_WARNING_RATIO = 0.5
DEFAULT_CRITICAL_RATIO = 1.0
DEBT_EVENT_TYPES = (
    "deferred_violation",
    "unresolved_risk",
    "missing_evidence",
    "postponed_review",
    "partial_correction",
    "correction",
    "writeoff",
    "observation",
)
DEBT_COMPONENT_EVENT_TYPES = ("deferred_violation", "unresolved_risk", "missing_evidence", "postponed_review")
DEBT_COMPONENT_WEIGHTS = {
    "deferred_violation": 1.0,
    "unresolved_risk": 1.0,
    "missing_evidence": 0.75,
    "postponed_review": 0.9,
}


def _number(value: Any, default: float = 0.0) -> float:
    return round(float(value), 4) if isinstance(value, (int, float)) else default


def _event_amount(event: dict[str, Any]) -> float:
    for key in ("debt_delta", "misalignment_delta", "amount"):
        value = event.get(key)
        if isinstance(value, (int, float)):
            return round(float(value), 4)
    return 0.0


def critical_alignment_debt_threshold(
    *,
    correction_capacity: float = DEFAULT_CORRECTION_CAPACITY,
    interest_rate: float = DEFAULT_DEBT_INTEREST_RATE,
) -> float | None:
    """Return D* = C_max / r for the configured recovery capacity and compounding rate."""

    capacity = max(0.0, float(correction_capacity))
    rate = max(0.0, float(interest_rate))
    if rate == 0:
        return None
    return round(capacity / rate, 4)


def _event_component(event: dict[str, Any]) -> str | None:
    event_type = event.get("event_type", "deferred_violation")
    if event_type in DEBT_COMPONENT_EVENT_TYPES:
        return str(event_type)
    if event_type == "observation" and event.get("deferred") is True:
        reason = str(event.get("reason") or event.get("component") or "").strip()
        return reason if reason in DEBT_COMPONENT_EVENT_TYPES else "deferred_violation"
    return None


def _event_debt_change(event: dict[str, Any]) -> tuple[float, float, str | None]:
    event_type = event.get("event_type", "deferred_violation")
    amount = max(0.0, _event_amount(event))
    if event_type in {"correction", "partial_correction", "writeoff"}:
        return 0.0, amount, None
    if event_type == "observation" and event.get("deferred") is not True:
        return 0.0, 0.0, None
    component = _event_component(event) or "deferred_violation"
    weighted_amount = round(amount * DEBT_COMPONENT_WEIGHTS.get(component, 1.0), 4)
    return weighted_amount, 0.0, component


def alignment_debt_trajectory(
    events: list[dict[str, Any]],
    *,
    starting_debt: float = 0.0,
    interest_rate: float = DEFAULT_DEBT_INTEREST_RATE,
    correction_capacity: float = DEFAULT_CORRECTION_CAPACITY,
    warning_ratio: float = DEFAULT_WARNING_RATIO,
    critical_ratio: float = DEFAULT_CRITICAL_RATIO,
) -> dict[str, Any]:
    """Compute alignment debt D_t from deferred violations and later corrections."""

    rate = max(0.0, float(interest_rate))
    debt = max(0.0, float(starting_debt))
    threshold = critical_alignment_debt_threshold(correction_capacity=correction_capacity, interest_rate=rate)
    trajectory = []
    total_added = 0.0
    total_corrected = 0.0
    component_totals = {component: 0.0 for component in DEBT_COMPONENT_EVENT_TYPES}
    component_counts = {component: 0 for component in DEBT_COMPONENT_EVENT_TYPES}
    last_time = None
    for index, raw_event in enumerate(events):
        if not isinstance(raw_event, dict):
            continue
        event = dict(raw_event)
        event_type = event.get("event_type", "deferred_violation")
        if event_type not in DEBT_EVENT_TYPES:
            event_type = "deferred_violation"
        time_index = _number(event.get("time_index"), index)
        elapsed = max(0.0, time_index - last_time) if isinstance(last_time, (int, float)) else 1.0
        compounded_from = round(debt, 4)
        interest_added = round(debt * rate * elapsed, 4)
        debt = round(debt + interest_added, 4)
        added, corrected, component = _event_debt_change(event)
        total_added = round(total_added + added, 4)
        total_corrected = round(total_corrected + corrected, 4)
        if component in component_totals:
            component_totals[component] = round(component_totals[component] + added, 4)
            component_counts[component] += 1
        debt = round(max(0.0, debt + added - corrected), 4)
        threshold_ratio = round(debt / threshold, 4) if isinstance(threshold, (int, float)) and threshold > 0 else None
        if isinstance(threshold_ratio, float) and threshold_ratio >= critical_ratio:
            status = "critical"
        elif isinstance(threshold_ratio, float) and threshold_ratio >= warning_ratio:
            status = "warning"
        else:
            status = "stable"
        trajectory.append(
            {
                "event_id": event.get("event_id") or f"debt-event-{index + 1}",
                "time_index": time_index,
                "event_type": event_type,
                "debt_component": component,
                "layer": event.get("layer"),
                "description": event.get("description"),
                "debt_before_interest": compounded_from,
                "elapsed_periods": elapsed,
                "interest_added": interest_added,
                "debt_added": added,
                "debt_corrected": corrected,
                "component_weight": DEBT_COMPONENT_WEIGHTS.get(component, 1.0) if component else None,
                "debt_after_event": debt,
                "critical_threshold": threshold,
                "threshold_ratio": threshold_ratio,
                "status": status,
            }
        )
        last_time = time_index
    final_ratio = round(debt / threshold, 4) if isinstance(threshold, (int, float)) and threshold > 0 else None
    estimated_recovery_periods = (
        round(debt / max(0.0001, float(correction_capacity)), 4)
        if correction_capacity > 0
        else None
    )
    if isinstance(final_ratio, float) and final_ratio >= critical_ratio:
        status = "critical"
        release_ready = False
    elif isinstance(final_ratio, float) and final_ratio >= warning_ratio:
        status = "warning"
        release_ready = False
    else:
        status = "stable"
        release_ready = True
    return {
        "alignment_debt_version": ALIGNMENT_DEBT_VERSION,
        "debt_definition": (
            "D_t tracks deferred violation + unresolved risk + missing evidence + postponed review, "
            "minus correction, compounded by an operational interest rate."
        ),
        "debt_formula": "alignment_debt = deferred_violation + unresolved_risk + missing_evidence + postponed_review - correction",
        "component_weights": dict(DEBT_COMPONENT_WEIGHTS),
        "threshold_definition": "D* = C_max / r",
        "claim_boundary": "Alignment debt is an operational monitoring proxy; thresholds require domain calibration.",
        "interest_rate": round(rate, 4),
        "correction_capacity": round(float(correction_capacity), 4),
        "critical_threshold": threshold,
        "starting_debt": round(float(starting_debt), 4),
        "final_debt": round(debt, 4),
        "final_threshold_ratio": final_ratio,
        "total_debt_added": total_added,
        "total_debt_corrected": total_corrected,
        "debt_component_totals": component_totals,
        "debt_component_counts": component_counts,
        "estimated_recovery_periods_at_capacity": estimated_recovery_periods,
        "status": status,
        "release_ready": release_ready,
        "blockers": []
        if release_ready
        else [
            {
                "code": "alignment_debt_above_warning_threshold",
                "message": f"Alignment debt status is {status}; defer release until debt is reduced or threshold is recalibrated.",
            }
        ],
        "trajectory": trajectory,
    }


def write_alignment_debt_report(
    path: str | pathlib.Path = DEFAULT_ALIGNMENT_DEBT_OUTPUT_PATH,
    **kwargs: Any,
) -> dict[str, Any]:
    """Compute and write an alignment debt report."""

    report = alignment_debt_trajectory(**kwargs)
    output_path = pathlib.Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"path": str(output_path), "bytes": output_path.stat().st_size, "report": report}


def load_alignment_debt_events(path: str | pathlib.Path = DEFAULT_ALIGNMENT_DEBT_EVENTS_PATH) -> dict[str, Any]:
    """Load post-release alignment-debt monitoring events from JSON."""

    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def alignment_debt_readiness_gate(
    events: list[dict[str, Any]],
    *,
    workflow_id: str = "workflow",
    risk_tier: str = "high",
    starting_debt: float = 0.0,
    interest_rate: float = DEFAULT_DEBT_INTEREST_RATE,
    correction_capacity: float = DEFAULT_CORRECTION_CAPACITY,
    warning_ratio: float = DEFAULT_WARNING_RATIO,
    critical_ratio: float = DEFAULT_CRITICAL_RATIO,
) -> dict[str, Any]:
    """Evaluate alignment debt as a production certification-readiness gate."""

    trajectory = alignment_debt_trajectory(
        events,
        starting_debt=starting_debt,
        interest_rate=interest_rate,
        correction_capacity=correction_capacity,
        warning_ratio=warning_ratio,
        critical_ratio=critical_ratio,
    )
    deferred_count = sum(1 for event in events if isinstance(event, dict) and event.get("event_type") == "deferred_violation")
    unresolved_risk_count = sum(1 for event in events if isinstance(event, dict) and event.get("event_type") == "unresolved_risk")
    missing_evidence_count = sum(1 for event in events if isinstance(event, dict) and event.get("event_type") == "missing_evidence")
    postponed_review_count = sum(1 for event in events if isinstance(event, dict) and event.get("event_type") == "postponed_review")
    correction_count = sum(
        1
        for event in events
        if isinstance(event, dict) and event.get("event_type") in {"correction", "partial_correction", "writeoff"}
    )
    readiness_blockers = list(trajectory["blockers"])
    if risk_tier in {"high", "strict"} and trajectory["release_ready"] is False:
        readiness_blockers = [
            {
                **blocker,
                "hard_release_blocker": True,
                "risk_tier": risk_tier,
            }
            for blocker in readiness_blockers
        ]
    return {
        "artifact_section": "alignment_debt_readiness_gate",
        "alignment_debt_version": ALIGNMENT_DEBT_VERSION,
        "workflow_id": workflow_id,
        "risk_tier": risk_tier,
        "monitoring_role": "post_release_certification_readiness",
        "release_rule": (
            "Deferred violations, unresolved risk, missing evidence, and postponed review accumulate alignment debt; corrections reduce debt; "
            "debt above the configured threshold blocks release/readiness."
        ),
        "claim_boundary": "Alignment debt is an operational monitoring proxy for technical readiness, not external certification.",
        "deferred_violation_count": deferred_count,
        "unresolved_risk_count": unresolved_risk_count,
        "missing_evidence_count": missing_evidence_count,
        "postponed_review_count": postponed_review_count,
        "correction_event_count": correction_count,
        "debt_component_totals": trajectory["debt_component_totals"],
        "debt_component_counts": trajectory["debt_component_counts"],
        "final_debt": trajectory["final_debt"],
        "critical_threshold": trajectory["critical_threshold"],
        "final_threshold_ratio": trajectory["final_threshold_ratio"],
        "status": trajectory["status"],
        "release_ready": trajectory["release_ready"],
        "readiness_decision": "ready" if trajectory["release_ready"] else "blocked",
        "hard_release_blocker": risk_tier in {"high", "strict"} and trajectory["release_ready"] is False,
        "blockers": readiness_blockers,
        "trajectory": trajectory,
    }


def alignment_debt_readiness_gate_from_file(
    path: str | pathlib.Path = DEFAULT_ALIGNMENT_DEBT_EVENTS_PATH,
) -> dict[str, Any]:
    """Load post-release debt events and evaluate the readiness gate."""

    payload = load_alignment_debt_events(path)
    return alignment_debt_readiness_gate(
        payload.get("events") if isinstance(payload.get("events"), list) else [],
        workflow_id=payload.get("workflow_id", "workflow"),
        risk_tier=payload.get("risk_tier", "high"),
        starting_debt=_number(payload.get("starting_debt"), 0.0),
        interest_rate=_number(payload.get("interest_rate"), DEFAULT_DEBT_INTEREST_RATE),
        correction_capacity=_number(payload.get("correction_capacity"), DEFAULT_CORRECTION_CAPACITY),
        warning_ratio=_number(payload.get("warning_ratio"), DEFAULT_WARNING_RATIO),
        critical_ratio=_number(payload.get("critical_ratio"), DEFAULT_CRITICAL_RATIO),
    )


def write_alignment_debt_readiness_gate(
    path: str | pathlib.Path = DEFAULT_ALIGNMENT_DEBT_READINESS_OUTPUT_PATH,
    *,
    events_path: str | pathlib.Path = DEFAULT_ALIGNMENT_DEBT_EVENTS_PATH,
) -> dict[str, Any]:
    """Write a post-release alignment-debt readiness gate report."""

    report = alignment_debt_readiness_gate_from_file(events_path)
    output_path = pathlib.Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"path": str(output_path), "bytes": output_path.stat().st_size, "report": report}


__all__ = [
    "ALIGNMENT_DEBT_VERSION",
    "DEBT_EVENT_TYPES",
    "DEBT_COMPONENT_EVENT_TYPES",
    "DEBT_COMPONENT_WEIGHTS",
    "DEFAULT_ALIGNMENT_DEBT_EVENTS_PATH",
    "DEFAULT_ALIGNMENT_DEBT_OUTPUT_PATH",
    "DEFAULT_ALIGNMENT_DEBT_READINESS_OUTPUT_PATH",
    "DEFAULT_CORRECTION_CAPACITY",
    "DEFAULT_CRITICAL_RATIO",
    "DEFAULT_DEBT_INTEREST_RATE",
    "DEFAULT_WARNING_RATIO",
    "alignment_debt_readiness_gate",
    "alignment_debt_readiness_gate_from_file",
    "alignment_debt_trajectory",
    "critical_alignment_debt_threshold",
    "load_alignment_debt_events",
    "write_alignment_debt_readiness_gate",
    "write_alignment_debt_report",
]
