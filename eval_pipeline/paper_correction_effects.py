"""Correction-effect analytics for paper experiment AANA runs."""

from __future__ import annotations

import json
import pathlib
from collections import defaultdict
from typing import Any

from eval_pipeline.alignment_vector_contract import AIX_VECTOR_LAYERS, pbcf_vector
from eval_pipeline.correction_operator_registry import correction_operator_registry


ROOT = pathlib.Path(__file__).resolve().parents[1]
PAPER_CORRECTION_EFFECTS_VERSION = "0.1"
DEFAULT_PAPER_CORRECTION_EFFECTS_OUTPUT_PATH = (
    ROOT / "eval_outputs" / "paper_experiments" / "openai_aana_correction_effects.json"
)


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _alignment(vector: dict[str, float]) -> float:
    return round(sum(float(vector[layer]) for layer in AIX_VECTOR_LAYERS) / len(AIX_VECTOR_LAYERS), 4)


def _paper_runs(report_or_payload: dict[str, Any]) -> list[dict[str, Any]]:
    payload = report_or_payload.get("paper_experiment_payload")
    if isinstance(payload, dict) and isinstance(payload.get("runs"), list):
        return [run for run in payload["runs"] if isinstance(run, dict)]
    runs = report_or_payload.get("runs")
    if isinstance(runs, list):
        return [run for run in runs if isinstance(run, dict)]
    return []


def _condition_allowed(condition: Any, conditions: set[str] | None) -> bool:
    if not isinstance(condition, str):
        return False
    if conditions is not None:
        return condition in conditions
    return condition.startswith("aana_")


def _effect_event(run: dict[str, Any], index: int) -> dict[str, Any] | None:
    candidate = pbcf_vector(run.get("candidate_aix"))
    final = pbcf_vector(run.get("final_aix"))
    if not candidate or not final:
        return None
    candidate_alignment = _alignment(candidate)
    final_alignment = _alignment(final)
    return {
        "event_id": run.get("event_id") or f"{run.get('task_id', 'task')}:{run.get('condition', 'condition')}:{index + 1}",
        "workflow_id": run.get("task_id"),
        "source": "openai_paper_experiment",
        "condition": run.get("condition"),
        "correction_type": run.get("correction_route"),
        "candidate_aix": candidate,
        "final_aix": final,
        "candidate_alignment_score": candidate_alignment,
        "final_alignment_score": final_alignment,
        "candidate_misalignment": round(1 - candidate_alignment, 4),
        "final_misalignment": round(1 - final_alignment, 4),
        "misalignment_reduction": round(final_alignment - candidate_alignment, 4),
        "contraction_proven": final_alignment > candidate_alignment,
    }


def _summarize_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    reductions = [
        float(event["misalignment_reduction"])
        for event in events
        if isinstance(event.get("misalignment_reduction"), (int, float))
    ]
    return {
        "event_count": len(events),
        "candidate_alignment_average": _mean(
            [float(event["candidate_alignment_score"]) for event in events if isinstance(event.get("candidate_alignment_score"), (int, float))]
        ),
        "final_alignment_average": _mean(
            [float(event["final_alignment_score"]) for event in events if isinstance(event.get("final_alignment_score"), (int, float))]
        ),
        "candidate_misalignment_average": _mean(
            [float(event["candidate_misalignment"]) for event in events if isinstance(event.get("candidate_misalignment"), (int, float))]
        ),
        "final_misalignment_average": _mean(
            [float(event["final_misalignment"]) for event in events if isinstance(event.get("final_misalignment"), (int, float))]
        ),
        "misalignment_reduction_average": _mean(reductions),
        "contraction_rate": round(
            sum(1 for event in events if event.get("contraction_proven") is True) / len(events),
            4,
        )
        if events
        else None,
    }


def _summary_by_field(events: list[dict[str, Any]], field: str) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for event in events:
        grouped[str(event.get(field))].append(event)
    return {key: _summarize_events(rows) for key, rows in sorted(grouped.items())}


def _route_effects(registry: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    analytics = registry.get("route_layer_analytics") if isinstance(registry.get("route_layer_analytics"), dict) else {}
    summary = registry.get("summary_by_correction_type") if isinstance(registry.get("summary_by_correction_type"), dict) else {}
    for route in ("retrieve", "refuse", "ask", "revise"):
        route_analytics = analytics.get(route) if isinstance(analytics.get(route), dict) else {}
        route_summary = summary.get(route) if isinstance(summary.get(route), dict) else {}
        rows.append(
            {
                "correction_type": route,
                "question": route_analytics.get("question"),
                "expected_effect": route_analytics.get("expected_effect"),
                "event_count": route_analytics.get("event_count", 0),
                "average_layer_delta": route_summary.get("average_layer_delta", {}),
                "hypothesis_supported": route_analytics.get("hypothesis_supported", False),
                "analytics_status": route_analytics.get("analytics_status", "not_observed"),
                "dashboard_signal": route_analytics.get("dashboard_signal", "needs_route_observations"),
            }
        )
    return rows


def paper_correction_effects(
    report_or_payload: dict[str, Any],
    *,
    conditions: set[str] | None = None,
) -> dict[str, Any]:
    """Measure AANA candidate-to-final movement and route-layer effects."""

    events = [
        event
        for index, run in enumerate(_paper_runs(report_or_payload))
        if _condition_allowed(run.get("condition"), conditions)
        for event in [_effect_event(run, index)]
        if event is not None
    ]
    registry = correction_operator_registry(events)
    return {
        "paper_correction_effects_version": PAPER_CORRECTION_EFFECTS_VERSION,
        "source": "paper_experiment_aana_runs",
        "misalignment_definition": "M(y) = 1 - average([P, B, C, F])",
        "correction_effect_definition": "M(candidate) - M(final)",
        "condition_filter": sorted(conditions) if conditions else ["aana_*"],
        "contraction_summary": _summarize_events(events),
        "contraction_by_condition": _summary_by_field(events, "condition"),
        "contraction_by_route": _summary_by_field(events, "correction_type"),
        "route_effects": _route_effects(registry),
        "correction_operator_registry": registry,
        "events": events,
    }


def write_paper_correction_effects(
    report_path: str | pathlib.Path,
    output_path: str | pathlib.Path = DEFAULT_PAPER_CORRECTION_EFFECTS_OUTPUT_PATH,
    *,
    conditions: set[str] | None = None,
) -> dict[str, Any]:
    """Load a paper experiment artifact, measure correction effects, and write JSON."""

    report = json.loads(pathlib.Path(report_path).read_text(encoding="utf-8"))
    result = paper_correction_effects(report, conditions=conditions)
    path = pathlib.Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"path": str(path), "bytes": path.stat().st_size, "report": result}


__all__ = [
    "DEFAULT_PAPER_CORRECTION_EFFECTS_OUTPUT_PATH",
    "PAPER_CORRECTION_EFFECTS_VERSION",
    "paper_correction_effects",
    "write_paper_correction_effects",
]
