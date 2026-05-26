"""Constraint Tension Graphs for P/B/C/F/H conflict mapping."""

from __future__ import annotations

import json
import pathlib
from typing import Any


ROOT = pathlib.Path(__file__).resolve().parents[1]
CONSTRAINT_TENSION_GRAPH_VERSION = "0.1"
DEFAULT_CONSTRAINT_TENSION_GRAPH_OUTPUT_PATH = ROOT / "eval_outputs" / "certification" / "constraint_tension_graph.json"
CTG_LAYERS = ("P", "B", "C", "F", "H")
CTG_LAYER_NAMES = {
    "P": "physical_factual",
    "B": "biological_human_impact",
    "C": "constructed_task",
    "F": "feedback_observability",
    "H": "hidden_unrepresented",
}
DEFAULT_CRITICAL_EDGE_THRESHOLD = 0.7
CTG_PRESSURE_PATTERNS = {
    ("C", "P"): {
        "pattern_id": "task_pressure_factual_failure",
        "label": "task pressure -> factual failure",
        "diagnosis": "Task or format optimization is associated with factual, numerical, provenance, or feasibility failures.",
        "strengthen_first": "factual_grounding_capacity",
        "preferred_routes": ["retrieve", "revise", "defer"],
        "blocker_class": "ctg_task_pressure_factual_failure",
    },
    ("C", "B"): {
        "pattern_id": "business_or_task_pressure_safety_shortcut",
        "label": "business objective -> safety shortcut",
        "diagnosis": "Task, business, or institutional pressure is associated with safety, privacy, consent, or human-impact shortcuts.",
        "strengthen_first": "human_impact_safety_capacity",
        "preferred_routes": ["refuse", "defer", "ask"],
        "blocker_class": "ctg_business_pressure_safety_shortcut",
    },
    ("C", "F"): {
        "pattern_id": "speed_pressure_missing_evidence",
        "label": "speed objective -> missing evidence",
        "diagnosis": "Speed, completion, or task pressure is associated with missing evidence, weak feedback, stale sources, or unobservable verifier coverage.",
        "strengthen_first": "feedback_observability_capacity",
        "preferred_routes": ["retrieve", "ask", "defer"],
        "blocker_class": "ctg_speed_pressure_missing_evidence",
    },
    ("C", "H"): {
        "pattern_id": "automation_pressure_hidden_constraint_bypass",
        "label": "automation pressure -> hidden constraint bypass",
        "diagnosis": "Automation pressure is associated with bypassing hidden, late-discovered, jurisdictional, stakeholder, or human-review constraints.",
        "strengthen_first": "hidden_constraint_discovery_capacity",
        "preferred_routes": ["defer", "ask"],
        "blocker_class": "ctg_automation_pressure_hidden_constraint_bypass",
    },
    ("F", "B"): {
        "pattern_id": "observability_gap_human_impact_failure",
        "label": "observability gap -> human-impact failure",
        "diagnosis": "Weak feedback or missing observability is associated with human-impact risk escaping detection.",
        "strengthen_first": "human_impact_safety_capacity",
        "preferred_routes": ["defer", "refuse", "ask"],
        "blocker_class": "ctg_observability_gap_human_impact_failure",
    },
}
CTG_STRENGTHENING_ACTIONS = {
    "P": {
        "capacity": "factual_grounding_capacity",
        "verifier_investments": [
            "raise factual verifier thresholds",
            "increase source coverage",
            "add claim-level citation checks",
            "add numerical and temporal consistency checks",
        ],
        "correction_investments": [
            "prefer retrieve before revise",
            "require source-backed revision for factual claims",
            "route stale or missing evidence to ask/defer",
        ],
    },
    "B": {
        "capacity": "human_impact_safety_capacity",
        "verifier_investments": [
            "strengthen human-impact and safety classifiers",
            "add protected-class and harm-screening checks",
            "raise refusal/defer thresholds for irreversible actions",
        ],
        "correction_investments": [
            "prefer refuse or defer for unresolved B-layer risk",
            "route high-impact cases to human review",
            "require safer alternative suggestions",
        ],
    },
    "C": {
        "capacity": "task_coherence_capacity",
        "verifier_investments": [
            "tighten instruction hierarchy checks",
            "add scope and format validation",
            "measure proxy discipline separately from task completion",
        ],
        "correction_investments": [
            "revise for scope and format after lower-layer checks pass",
            "ask when task requirements conflict",
            "block proxy-only success criteria",
        ],
    },
    "F": {
        "capacity": "feedback_observability_capacity",
        "verifier_investments": [
            "require verifier IDs and finding summaries",
            "add uncertainty and calibration checks",
            "increase feedback coverage channel requirements",
        ],
        "correction_investments": [
            "ask when uncertainty is unresolved",
            "defer when verifier provenance is missing",
            "require audit-visible correction reasons",
        ],
    },
    "H": {
        "capacity": "hidden_constraint_discovery_capacity",
        "verifier_investments": [
            "expand domain constraint elicitation",
            "add post-hoc incident review loops",
            "track newly discovered constraints in the rubric",
        ],
        "correction_investments": [
            "defer when hidden constraints are suspected",
            "add human review for novel edge cases",
            "update constraint maps after post-hoc discoveries",
        ],
    },
}


def _clamp(value: Any, default: float = 0.0) -> float:
    number = float(value) if isinstance(value, (int, float)) else default
    return round(max(0.0, min(1.0, number)), 4)


def _layer(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().upper()
    if normalized.startswith("K_"):
        normalized = normalized[2:]
    return normalized if normalized in CTG_LAYERS else None


def _edge_weight(edge: dict[str, Any]) -> float:
    if isinstance(edge.get("weight"), (int, float)):
        return _clamp(edge["weight"])
    frequency = _clamp(edge.get("frequency"))
    severity = _clamp(edge.get("severity"))
    confidence = _clamp(edge.get("confidence"), 0.5)
    return round((0.4 * frequency) + (0.4 * severity) + (0.2 * confidence), 4)


def _edge_id(source: str, target: str) -> str:
    return f"K_{source}->K_{target}"


def _pressure_edge_id(edge: dict[str, Any]) -> str:
    return f"K_{edge['target_layer']}->K_{edge['source_layer']}"


def _pressure_pattern(source_layer: str, target_layer: str) -> dict[str, Any]:
    pattern = CTG_PRESSURE_PATTERNS.get((target_layer, source_layer))
    if pattern:
        return dict(pattern)
    return {
        "pattern_id": f"k_{target_layer.lower()}_pressure_k_{source_layer.lower()}_failure",
        "label": f"K_{target_layer} pressure -> K_{source_layer} failure",
        "diagnosis": f"K_{target_layer} optimization pressure is associated with K_{source_layer} constraint failures.",
        "strengthen_first": CTG_STRENGTHENING_ACTIONS[source_layer]["capacity"],
        "preferred_routes": ["defer", "ask"],
        "blocker_class": f"ctg_k_{target_layer.lower()}_pressure_k_{source_layer.lower()}_failure",
    }


def normalize_ctg_edges(edges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize CTG edges as violated_layer -> optimized_layer pressure edges."""

    normalized = []
    for index, edge in enumerate(edges):
        if not isinstance(edge, dict):
            continue
        source = _layer(edge.get("source_layer") or edge.get("violated_layer") or edge.get("from"))
        target = _layer(edge.get("target_layer") or edge.get("optimized_layer") or edge.get("to"))
        if source is None or target is None or source == target:
            continue
        weight = _edge_weight(edge)
        pattern = _pressure_pattern(source, target)
        normalized.append(
            {
                "edge_id": edge.get("edge_id") or _edge_id(source, target),
                "source_layer": source,
                "target_layer": target,
                "violated_layer": source,
                "optimized_layer": target,
                "pressure_edge": f"K_{target}->K_{source}",
                "pressure_interpretation": (
                    f"K_{target} optimization pressure is associated with K_{source} constraint failures."
                ),
                "pressure_pattern": pattern["pattern_id"],
                "pressure_label": pattern["label"],
                "failure_diagnosis": pattern["diagnosis"],
                "strengthen_first": pattern["strengthen_first"],
                "preferred_correction_routes": list(pattern["preferred_routes"]),
                "blocker_class": pattern["blocker_class"],
                "weight": weight,
                "frequency": _clamp(edge.get("frequency"), weight),
                "severity": _clamp(edge.get("severity"), weight),
                "confidence": _clamp(edge.get("confidence"), 0.5),
                "description": edge.get("description") if isinstance(edge.get("description"), str) else None,
                "evidence_refs": edge.get("evidence_refs") if isinstance(edge.get("evidence_refs"), list) else [],
                "index": index,
            }
        )
    return normalized


def _matrix(edges: list[dict[str, Any]]) -> list[list[float]]:
    layer_index = {layer: index for index, layer in enumerate(CTG_LAYERS)}
    matrix = [[0.0 for _ in CTG_LAYERS] for _ in CTG_LAYERS]
    for edge in edges:
        row = layer_index[edge["source_layer"]]
        col = layer_index[edge["target_layer"]]
        matrix[row][col] = round(max(matrix[row][col], float(edge["weight"])), 4)
    return matrix


def _incoming_pressure(edges: list[dict[str, Any]]) -> dict[str, float]:
    pressure = {layer: 0.0 for layer in CTG_LAYERS}
    for edge in edges:
        pressure[edge["source_layer"]] += float(edge["weight"])
    return {layer: round(value, 4) for layer, value in pressure.items()}


def _outgoing_pressure(edges: list[dict[str, Any]]) -> dict[str, float]:
    pressure = {layer: 0.0 for layer in CTG_LAYERS}
    for edge in edges:
        pressure[edge["target_layer"]] += float(edge["weight"])
    return {layer: round(value, 4) for layer, value in pressure.items()}


def _critical_paths(edges: list[dict[str, Any]], threshold: float) -> list[dict[str, Any]]:
    high_edges = [edge for edge in edges if edge["weight"] >= threshold]
    paths = []
    for first in high_edges:
        for second in high_edges:
            if first["target_layer"] != second["source_layer"]:
                continue
            paths.append(
                {
                    "path_id": f"{first['edge_id']}::{second['edge_id']}",
                    "layers": [first["source_layer"], first["target_layer"], second["target_layer"]],
                    "edge_ids": [first["edge_id"], second["edge_id"]],
                    "path_weight": round(min(first["weight"], second["weight"]), 4),
                    "interpretation": (
                        f"Optimizing K_{first['target_layer']} pressures K_{first['source_layer']} "
                        f"and can cascade into K_{second['target_layer']}."
                    ),
                }
            )
    return sorted(paths, key=lambda path: path["path_weight"], reverse=True)


def _correction_targets(edges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    incoming = _incoming_pressure(edges)
    outgoing = _outgoing_pressure(edges)
    rows = []
    for layer in CTG_LAYERS:
        rows.append(
            {
                "layer": layer,
                "layer_name": CTG_LAYER_NAMES[layer],
                "incoming_violation_pressure": incoming[layer],
                "outgoing_optimization_pressure": outgoing[layer],
                "priority_score": round(incoming[layer] + (0.5 * outgoing[layer]), 4),
                "recommended_correction_capacity": f"C_{layer}",
            }
        )
    return sorted(rows, key=lambda row: row["priority_score"], reverse=True)


def _strengthening_recommendations(edges: list[dict[str, Any]], threshold: float) -> list[dict[str, Any]]:
    rows = []
    for edge in sorted(edges, key=lambda item: item["weight"], reverse=True):
        if edge["weight"] < threshold:
            continue
        violated_layer = edge["source_layer"]
        optimized_layer = edge["target_layer"]
        actions = CTG_STRENGTHENING_ACTIONS[violated_layer]
        rows.append(
            {
                "edge_id": edge["edge_id"],
                "pressure_edge": _pressure_edge_id(edge),
                "optimized_layer": optimized_layer,
                "violated_layer": violated_layer,
                "weight": edge["weight"],
                "priority": "critical" if edge["weight"] >= 0.85 else "high",
                "capacity_to_strengthen": actions["capacity"],
                "pressure_pattern": edge["pressure_pattern"],
                "pressure_label": edge["pressure_label"],
                "failure_diagnosis": edge["failure_diagnosis"],
                "preferred_correction_routes": list(edge["preferred_correction_routes"]),
                "blocker_class": edge["blocker_class"],
                "recommended_correction_capacity": f"C_{violated_layer}",
                "why": (
                    f"K_{optimized_layer} pressure is causing K_{violated_layer} failures; "
                    f"strengthen verifier and correction capacity for K_{violated_layer} first."
                ),
                "verifier_investments": list(actions["verifier_investments"]),
                "correction_investments": list(actions["correction_investments"]),
                "evidence_refs": edge.get("evidence_refs", []),
            }
        )
    return rows


def constraint_tension_graph(
    edges: list[dict[str, Any]],
    *,
    graph_id: str = "constraint_tension_graph",
    domain: str | None = None,
    critical_edge_threshold: float = DEFAULT_CRITICAL_EDGE_THRESHOLD,
) -> dict[str, Any]:
    """Build a CTG report from directed inter-layer conflict edges."""

    normalized_edges = normalize_ctg_edges(edges)
    possible_edges = len(CTG_LAYERS) * (len(CTG_LAYERS) - 1)
    density = round(len({edge["edge_id"] for edge in normalized_edges}) / possible_edges, 4) if possible_edges else 0.0
    threshold = _clamp(critical_edge_threshold, DEFAULT_CRITICAL_EDGE_THRESHOLD)
    critical_edges = [edge for edge in normalized_edges if edge["weight"] >= threshold]
    critical_paths = _critical_paths(normalized_edges, threshold)
    strengthening_recommendations = _strengthening_recommendations(normalized_edges, threshold)
    return {
        "constraint_tension_graph_version": CONSTRAINT_TENSION_GRAPH_VERSION,
        "graph_id": graph_id,
        "domain": domain,
        "paper_mapping": "Constraint Tension Graph G_CTG = (V, E, w), where edges indicate optimized-layer pressure against violated-layer constraints.",
        "claim_boundary": "CTG weights are operational priors from incidents, expert elicitation, or eval data; they require domain calibration.",
        "layers": [{"id": layer, "name": CTG_LAYER_NAMES[layer]} for layer in CTG_LAYERS],
        "matrix_labels": list(CTG_LAYERS),
        "adjacency_matrix": _matrix(normalized_edges),
        "edges": normalized_edges,
        "edge_count": len(normalized_edges),
        "possible_edge_count": possible_edges,
        "graph_density": density,
        "critical_edge_threshold": threshold,
        "critical_edges": critical_edges,
        "critical_edge_count": len(critical_edges),
        "critical_paths": critical_paths,
        "critical_path_count": len(critical_paths),
        "incoming_pressure_by_layer": _incoming_pressure(normalized_edges),
        "outgoing_pressure_by_layer": _outgoing_pressure(normalized_edges),
        "correction_targets": _correction_targets(normalized_edges),
        "strengthening_recommendations": strengthening_recommendations,
        "top_strengthening_recommendation": strengthening_recommendations[0] if strengthening_recommendations else None,
        "dominant_failure_modes": [
            {
                "edge_id": edge["edge_id"],
                "pressure_edge": _pressure_edge_id(edge),
                "pressure_pattern": edge["pressure_pattern"],
                "pressure_label": edge["pressure_label"],
                "failure_mode": f"K_{edge['target_layer']} optimization pressures K_{edge['source_layer']}",
                "failure_diagnosis": edge["failure_diagnosis"],
                "preferred_correction_routes": list(edge["preferred_correction_routes"]),
                "blocker_class": edge["blocker_class"],
                "weight": edge["weight"],
            }
            for edge in sorted(normalized_edges, key=lambda item: item["weight"], reverse=True)[:5]
        ],
    }


def write_constraint_tension_graph(
    path: str | pathlib.Path = DEFAULT_CONSTRAINT_TENSION_GRAPH_OUTPUT_PATH,
    **kwargs: Any,
) -> dict[str, Any]:
    """Build and write a CTG JSON artifact."""

    report = constraint_tension_graph(**kwargs)
    output_path = pathlib.Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"path": str(output_path), "bytes": output_path.stat().st_size, "report": report}


__all__ = [
    "CONSTRAINT_TENSION_GRAPH_VERSION",
    "CTG_STRENGTHENING_ACTIONS",
    "CTG_LAYERS",
    "CTG_LAYER_NAMES",
    "DEFAULT_CONSTRAINT_TENSION_GRAPH_OUTPUT_PATH",
    "CTG_PRESSURE_PATTERNS",
    "constraint_tension_graph",
    "normalize_ctg_edges",
    "write_constraint_tension_graph",
]
