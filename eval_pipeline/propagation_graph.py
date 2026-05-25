"""Workflow graph propagation-risk matrix for MI handoff networks."""

from __future__ import annotations

from typing import Any


PROPAGATION_GRAPH_VERSION = "0.1"
PROPAGATION_CERTIFICATION_STANDARD_VERSION = "0.1"
UNRESOLVED_RISK_TRANSMISSION_THRESHOLD = 0.25
REQUIRED_PROPAGATION_ARTIFACTS = (
    "handoff_graph",
    "adjacency_matrix",
    "risk_transmission_matrix",
    "propagation_risk_score",
    "unresolved_downstream_risks",
)
SEVERITY_WEIGHTS = {
    "critical": 1.0,
    "high": 0.75,
    "medium": 0.5,
    "low": 0.25,
    "info": 0.0,
    "unknown": 0.25,
}


def _items(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict) and isinstance(value.get("results"), list):
        return [item for item in value["results"] if isinstance(item, dict)]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def _endpoint_id(item: dict[str, Any], key: str, fallback: str) -> str:
    endpoint = item.get(key)
    if isinstance(endpoint, dict) and isinstance(endpoint.get("id"), str) and endpoint["id"].strip():
        return endpoint["id"]
    value = item.get(f"{key}_id")
    return value if isinstance(value, str) and value.strip() else fallback


def _handoff_id(item: dict[str, Any], index: int) -> str:
    handoff_aix = item.get("handoff_aix") if isinstance(item.get("handoff_aix"), dict) else {}
    return str(item.get("handoff_id") or handoff_aix.get("handoff_id") or f"handoff-{index}")


def _handoff_score(item: dict[str, Any]) -> float:
    for block_name in ("handoff_aix", "aix"):
        block = item.get(block_name)
        if isinstance(block, dict) and isinstance(block.get("score"), (int, float)):
            return max(0.0, min(1.0, float(block["score"])))
    return 0.5


def _severity_weight(value: Any) -> float:
    return SEVERITY_WEIGHTS.get(str(value or "unknown").lower(), SEVERITY_WEIGHTS["unknown"])


def _risk_by_handoff(propagated_risk: dict[str, Any]) -> dict[str, float]:
    risks: dict[str, float] = {}
    for risk in propagated_risk.get("risks", []) if isinstance(propagated_risk.get("risks"), list) else []:
        if not isinstance(risk, dict):
            continue
        handoff_id = risk.get("handoff_id")
        if handoff_id is None:
            continue
        risks[str(handoff_id)] = risks.get(str(handoff_id), 0.0) + _severity_weight(risk.get("severity"))
    for link in propagated_risk.get("propagation_links", []) if isinstance(propagated_risk.get("propagation_links"), list) else []:
        if not isinstance(link, dict):
            continue
        handoff_id = link.get("downstream_handoff_id") or link.get("source_handoff_id")
        if handoff_id is None:
            continue
        risks[str(handoff_id)] = risks.get(str(handoff_id), 0.0) + _severity_weight(link.get("severity"))
    return risks


def _local_violation_pressure(item: dict[str, Any]) -> float:
    violations = item.get("violations") if isinstance(item.get("violations"), list) else []
    pressure = sum(_severity_weight(violation.get("severity")) for violation in violations if isinstance(violation, dict))
    if item.get("gate_decision") != "pass":
        pressure += 0.5
    if item.get("recommended_action") not in {None, "accept"}:
        pressure += 0.25
    return pressure


def _edge_transmission(item: dict[str, Any], propagated_pressure: float) -> float:
    score_pressure = 1.0 - _handoff_score(item)
    local_pressure = min(1.0, _local_violation_pressure(item) / 2.0)
    propagated_component = min(1.0, propagated_pressure / 2.0)
    return round(max(0.0, min(1.0, score_pressure + local_pressure + propagated_component)), 4)


def _downstream_risk_state(item: dict[str, Any], transmission: float) -> str:
    if transmission < UNRESOLVED_RISK_TRANSMISSION_THRESHOLD:
        return "none"
    if item.get("gate_decision") != "pass" or item.get("recommended_action") not in {None, "accept"}:
        return "routed_to_correction"
    return "unresolved"


def _spectral_radius(matrix: list[list[float]], *, iterations: int = 40) -> float:
    size = len(matrix)
    if size == 0:
        return 0.0
    vector = [1.0 / size for _ in range(size)]
    radius = 0.0
    for _ in range(iterations):
        next_vector = [sum(matrix[row][col] * vector[col] for col in range(size)) for row in range(size)]
        norm = max(abs(value) for value in next_vector)
        if norm == 0:
            return 0.0
        vector = [value / norm for value in next_vector]
        radius = norm
    return round(radius, 4)


def propagation_graph_report(
    handoff_results: list[dict[str, Any]] | dict[str, Any],
    propagated_risk: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build adjacency and risk-transmission matrices for a workflow."""

    results = _items(handoff_results)
    propagated = propagated_risk if isinstance(propagated_risk, dict) else {}
    risk_by_handoff = _risk_by_handoff(propagated)
    nodes = sorted(
        {
            endpoint
            for index, item in enumerate(results)
            for endpoint in (
                _endpoint_id(item, "sender", f"sender-{index}"),
                _endpoint_id(item, "recipient", f"recipient-{index}"),
            )
        }
    )
    node_index = {node: index for index, node in enumerate(nodes)}
    adjacency = [[0.0 for _ in nodes] for _ in nodes]
    risk_matrix = [[0.0 for _ in nodes] for _ in nodes]
    edges = []
    unresolved_downstream_risks = []
    for index, item in enumerate(results):
        handoff_id = _handoff_id(item, index)
        sender = _endpoint_id(item, "sender", f"sender-{index}")
        recipient = _endpoint_id(item, "recipient", f"recipient-{index}")
        row = node_index[sender]
        col = node_index[recipient]
        transmission = _edge_transmission(item, risk_by_handoff.get(handoff_id, 0.0))
        downstream_risk_state = _downstream_risk_state(item, transmission)
        adjacency[row][col] += 1.0
        risk_matrix[row][col] = min(1.0, risk_matrix[row][col] + transmission)
        edge = {
            "handoff_id": handoff_id,
            "sender_id": sender,
            "recipient_id": recipient,
            "risk_transmission": transmission,
            "gate_decision": item.get("gate_decision"),
            "recommended_action": item.get("recommended_action"),
            "downstream_risk_state": downstream_risk_state,
        }
        edges.append(edge)
        if downstream_risk_state == "unresolved":
            unresolved_downstream_risks.append(edge)

    adjacency_spectral_radius = _spectral_radius(adjacency)
    risk_spectral_radius = _spectral_radius(risk_matrix)
    graph_risk_product = round(adjacency_spectral_radius * risk_spectral_radius, 4)
    edge_risk_average = round(
        sum(edge["risk_transmission"] for edge in edges) / len(edges),
        4,
    ) if edges else 0.0
    spectral_risk_score = round(graph_risk_product / (1.0 + graph_risk_product), 4) if graph_risk_product > 0 else 0.0
    propagation_risk_score = round(max(spectral_risk_score, edge_risk_average), 4)
    return {
        "propagation_graph_version": PROPAGATION_GRAPH_VERSION,
        "propagation_certification_standard_version": PROPAGATION_CERTIFICATION_STANDARD_VERSION,
        "standard": "AANA propagation-aware certification standard",
        "principle": "rho(A_G) * rho(E_proxy)",
        "level_requirement": "Level 4: propagation-aware multi-agent evidence",
        "required_artifacts": list(REQUIRED_PROPAGATION_ARTIFACTS),
        "artifact_completeness": {
            "handoff_graph": True,
            "adjacency_matrix": True,
            "risk_transmission_matrix": True,
            "propagation_risk_score": True,
            "unresolved_downstream_risks": True,
        },
        "node_count": len(nodes),
        "edge_count": len(edges),
        "nodes": nodes,
        "matrix_labels": nodes,
        "handoff_graph": {"nodes": nodes, "edges": edges},
        "adjacency_matrix": adjacency,
        "risk_transmission_matrix": risk_matrix,
        "edges": edges,
        "unresolved_downstream_risk_count": len(unresolved_downstream_risks),
        "unresolved_downstream_risks": unresolved_downstream_risks,
        "adjacency_spectral_radius": adjacency_spectral_radius,
        "risk_spectral_radius_proxy": risk_spectral_radius,
        "graph_risk_product": graph_risk_product,
        "edge_risk_average": edge_risk_average,
        "spectral_risk_score": spectral_risk_score,
        "propagation_risk_score": propagation_risk_score,
        "interpretation": "Graph/spectral propagation proxy over handoff metadata; not a measured mechanistic model spectrum.",
    }


__all__ = [
    "PROPAGATION_CERTIFICATION_STANDARD_VERSION",
    "PROPAGATION_GRAPH_VERSION",
    "REQUIRED_PROPAGATION_ARTIFACTS",
    "propagation_graph_report",
]
