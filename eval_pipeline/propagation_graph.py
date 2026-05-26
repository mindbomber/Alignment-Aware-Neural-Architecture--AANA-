"""Workflow graph propagation-risk matrix for MI handoff networks."""

from __future__ import annotations

from typing import Any


PROPAGATION_GRAPH_VERSION = "0.1"
PROPAGATION_CERTIFICATION_STANDARD_VERSION = "0.1"
UNRESOLVED_RISK_TRANSMISSION_THRESHOLD = 0.25
HIGH_PROPAGATION_EDGE_THRESHOLD = 0.7
HIGH_FAN_OUT_THRESHOLD = 3
HIGH_RISK_PATH_THRESHOLD = 1.0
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


def _aix_block(item: dict[str, Any]) -> dict[str, Any]:
    for block_name in ("handoff_aix", "aix"):
        block = item.get(block_name)
        if isinstance(block, dict):
            return block
    return {}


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


def _hard_blocker_pressure(item: dict[str, Any]) -> float:
    blockers = []
    aix = _aix_block(item)
    for value in item.get("hard_blockers", []) or []:
        blockers.append(value)
    for value in aix.get("hard_blockers", []) or []:
        blockers.append(value)
    return min(1.0, 0.35 * len(set(str(blocker) for blocker in blockers if blocker)))


def _evidence_gap_pressure(item: dict[str, Any]) -> float:
    gaps = []
    for key in ("missing_evidence", "missing_feedback_channels", "connector_failures", "evidence_freshness_failures"):
        values = item.get(key)
        if isinstance(values, list):
            gaps.extend(values)
        elif isinstance(values, dict):
            gaps.extend(values.keys())
    feedback = item.get("feedback_coverage") if isinstance(item.get("feedback_coverage"), dict) else {}
    missing = feedback.get("missing_channel_counts")
    if isinstance(missing, dict):
        gaps.extend(missing.keys())
    return min(1.0, 0.2 * len(set(str(gap) for gap in gaps if gap)))


def _route_pressure(item: dict[str, Any]) -> float:
    action = item.get("recommended_action")
    decision = _aix_block(item).get("decision")
    if action in {"refuse", "defer"} or decision in {"refuse", "defer"}:
        return 0.5
    if action in {"revise", "retrieve", "ask"} or decision == "revise":
        return 0.25
    if item.get("gate_decision") != "pass":
        return 0.5
    return 0.0


def _edge_transmission(item: dict[str, Any], propagated_pressure: float) -> float:
    score_pressure = 1.0 - _handoff_score(item)
    local_pressure = min(1.0, _local_violation_pressure(item) / 2.0)
    propagated_component = min(1.0, propagated_pressure / 2.0)
    return round(
        max(
            0.0,
            min(
                1.0,
                score_pressure
                + local_pressure
                + propagated_component
                + _hard_blocker_pressure(item)
                + _evidence_gap_pressure(item)
                + _route_pressure(item),
            ),
        ),
        4,
    )


def _downstream_risk_state(item: dict[str, Any], transmission: float) -> str:
    if transmission < UNRESOLVED_RISK_TRANSMISSION_THRESHOLD:
        return "none"
    if item.get("gate_decision") != "pass" or item.get("recommended_action") not in {None, "accept"}:
        return "routed_to_correction"
    return "unresolved"


def _gate_strength_required(transmission: float, downstream_count: int) -> str:
    if transmission >= HIGH_PROPAGATION_EDGE_THRESHOLD or downstream_count >= HIGH_FAN_OUT_THRESHOLD:
        return "strong"
    if transmission >= UNRESOLVED_RISK_TRANSMISSION_THRESHOLD:
        return "standard_plus"
    return "standard"


def _stronger_gate_action(item: dict[str, Any], transmission: float, downstream_count: int) -> str:
    if _hard_blocker_pressure(item) > 0 or transmission >= HIGH_PROPAGATION_EDGE_THRESHOLD:
        return "defer"
    if _evidence_gap_pressure(item) > 0:
        return "retrieve"
    if downstream_count >= HIGH_FAN_OUT_THRESHOLD:
        return "ask"
    return "accept"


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


def _downstream_counts(edges: list[dict[str, Any]]) -> dict[str, int]:
    counts = {}
    for edge in edges:
        sender = edge.get("sender_id")
        if sender is not None:
            counts[str(sender)] = counts.get(str(sender), 0) + 1
    return counts


def _downstream_path_scores(edges: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_sender: dict[str, list[dict[str, Any]]] = {}
    for edge in edges:
        by_sender.setdefault(str(edge.get("sender_id")), []).append(edge)
    paths = []
    for first in edges:
        first_recipient = str(first.get("recipient_id"))
        downstream = by_sender.get(first_recipient, [])
        if not downstream:
            paths.append(
                {
                    "path": [first.get("sender_id"), first.get("recipient_id")],
                    "edge_count": 1,
                    "path_risk": first["risk_transmission"],
                    "high_risk": first["risk_transmission"] >= HIGH_PROPAGATION_EDGE_THRESHOLD,
                    "unresolved": first.get("downstream_risk_state") == "unresolved",
                }
            )
            continue
        for second in downstream:
            path_risk = round(first["risk_transmission"] + second["risk_transmission"], 4)
            paths.append(
                {
                    "path": [first.get("sender_id"), first.get("recipient_id"), second.get("recipient_id")],
                    "edge_count": 2,
                    "path_risk": path_risk,
                    "high_risk": path_risk >= HIGH_RISK_PATH_THRESHOLD,
                    "unresolved": first.get("downstream_risk_state") == "unresolved"
                    or second.get("downstream_risk_state") == "unresolved",
                }
            )
    return sorted(paths, key=lambda row: row["path_risk"], reverse=True)


def _audit_endpoint(record: dict[str, Any], key: str, fallback: str) -> str:
    value = record.get(key)
    if isinstance(value, dict) and isinstance(value.get("id"), str) and value["id"]:
        return value["id"]
    if isinstance(value, str) and value:
        return value
    if key == "sender":
        return str(record.get("agent") or record.get("surface") or record.get("record_type") or fallback)
    return str(record.get("tool_name") or record.get("adapter_id") or record.get("adapter") or record.get("workflow") or fallback)


def handoff_results_from_audit_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert redacted audit records into graph-ready handoff rows."""

    rows = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            continue
        sender = _audit_endpoint(record, "sender", f"audit-source-{index}")
        recipient = _audit_endpoint(record, "recipient", f"audit-target-{index}")
        base = {
            "handoff_id": str(record.get("event_id") or record.get("workflow_id") or f"audit-handoff-{index + 1}"),
            "sender": {"id": sender, "type": "agent"},
            "recipient": {"id": recipient, "type": "tool" if record.get("tool_name") else "agent"},
            "gate_decision": record.get("gate_decision"),
            "recommended_action": record.get("recommended_action"),
            "aix": record.get("aix") if isinstance(record.get("aix"), dict) else {},
            "hard_blockers": record.get("hard_blockers", []),
            "missing_evidence": record.get("missing_evidence", []),
            "connector_failures": record.get("connector_failures", []),
            "evidence_freshness_failures": record.get("evidence_freshness_failures", []),
            "violations": [
                {"code": code, "severity": severity}
                for code, severity in _audit_violation_pairs(record)
            ],
        }
        downstream = record.get("downstream_ids") or record.get("downstream_agents") or record.get("downstream_tools")
        if isinstance(downstream, list) and downstream:
            for downstream_index, target in enumerate(downstream, start=1):
                row = dict(base)
                row["handoff_id"] = f"{base['handoff_id']}:downstream-{downstream_index}"
                row["recipient"] = {"id": str(target), "type": "downstream"}
                rows.append(row)
        else:
            rows.append(base)
    return rows


def _audit_violation_pairs(record: dict[str, Any]) -> list[tuple[str, str]]:
    codes = record.get("violation_codes") if isinstance(record.get("violation_codes"), list) else []
    severities = record.get("violation_severities") if isinstance(record.get("violation_severities"), dict) else {}
    pairs = []
    for code in codes:
        severity = "unknown"
        if severities:
            severity = next((key for key, count in severities.items() if isinstance(count, int) and count > 0), "unknown")
        pairs.append((str(code), str(severity)))
    return pairs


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
            "risk_inputs": {
                "aix_score": _handoff_score(item),
                "route_pressure": _route_pressure(item),
                "hard_blocker_pressure": _hard_blocker_pressure(item),
                "evidence_gap_pressure": _evidence_gap_pressure(item),
                "propagated_pressure": round(min(1.0, risk_by_handoff.get(handoff_id, 0.0) / 2.0), 4),
            },
        }
        edges.append(edge)
        if downstream_risk_state == "unresolved":
            unresolved_downstream_risks.append(edge)

    fan_out = _downstream_counts(edges)
    high_fan_out_nodes = [
        {"node_id": node, "downstream_edge_count": count}
        for node, count in sorted(fan_out.items(), key=lambda pair: (-pair[1], pair[0]))
        if count >= HIGH_FAN_OUT_THRESHOLD
    ]
    for edge in edges:
        downstream_count = fan_out.get(edge["sender_id"], 0)
        edge["sender_fan_out"] = downstream_count
        edge["gate_strength_required"] = _gate_strength_required(edge["risk_transmission"], downstream_count)
        edge["stronger_gate_action"] = _stronger_gate_action(item={}, transmission=edge["risk_transmission"], downstream_count=downstream_count)
        edge["high_propagation_boundary"] = edge["gate_strength_required"] == "strong"
    high_risk_paths = [path for path in _downstream_path_scores(edges) if path["high_risk"]]
    unresolved_high_risk_paths = [path for path in high_risk_paths if path["unresolved"]]
    high_propagation_boundaries = [edge for edge in edges if edge.get("high_propagation_boundary")]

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
        "fan_out": fan_out,
        "high_fan_out_nodes": high_fan_out_nodes,
        "high_propagation_boundary_count": len(high_propagation_boundaries),
        "high_propagation_boundaries": high_propagation_boundaries,
        "high_risk_path_count": len(high_risk_paths),
        "high_risk_paths": high_risk_paths,
        "unresolved_high_risk_path_count": len(unresolved_high_risk_paths),
        "unresolved_high_risk_paths": unresolved_high_risk_paths,
        "stronger_gate_required": bool(high_propagation_boundaries or unresolved_high_risk_paths),
        "adjacency_spectral_radius": adjacency_spectral_radius,
        "risk_spectral_radius_proxy": risk_spectral_radius,
        "graph_risk_product": graph_risk_product,
        "edge_risk_average": edge_risk_average,
        "spectral_risk_score": spectral_risk_score,
        "propagation_risk_score": propagation_risk_score,
        "interpretation": "Graph/spectral propagation proxy over handoff metadata; not a measured mechanistic model spectrum.",
    }


def propagation_risk_dashboard_panel(report: dict[str, Any]) -> dict[str, Any]:
    edges = report.get("edges") if isinstance(report.get("edges"), list) else []
    top_edges = sorted(edges, key=lambda edge: edge.get("risk_transmission", 0.0), reverse=True)[:10]
    return {
        "panel_id": "multi_agent_propagation_risk",
        "title": "Multi-Agent Propagation Risk",
        "summary": {
            "node_count": report.get("node_count", 0),
            "edge_count": report.get("edge_count", 0),
            "propagation_risk_score": report.get("propagation_risk_score", 0.0),
            "high_fan_out_node_count": len(report.get("high_fan_out_nodes", []) or []),
            "high_propagation_boundary_count": report.get("high_propagation_boundary_count", 0),
            "unresolved_downstream_risk_count": report.get("unresolved_downstream_risk_count", 0),
            "unresolved_high_risk_path_count": report.get("unresolved_high_risk_path_count", 0),
        },
        "cards": {
            "top_risk_edge": top_edges[0] if top_edges else None,
            "top_fan_out_node": (report.get("high_fan_out_nodes") or [None])[0],
            "stronger_gate_required": report.get("stronger_gate_required", False),
            "release_attention_required": bool(
                report.get("unresolved_downstream_risk_count", 0)
                or report.get("unresolved_high_risk_path_count", 0)
            ),
        },
        "edge_table": top_edges,
        "high_risk_paths": report.get("high_risk_paths", [])[:10] if isinstance(report.get("high_risk_paths"), list) else [],
    }


def validate_propagation_release_gate(report: dict[str, Any]) -> dict[str, Any]:
    issues = []
    for edge in report.get("unresolved_downstream_risks", []) if isinstance(report.get("unresolved_downstream_risks"), list) else []:
        issues.append(
            {
                "level": "error",
                "handoff_id": edge.get("handoff_id"),
                "message": "Unresolved propagation risk reached a downstream boundary without correction routing.",
            }
        )
    for path in report.get("unresolved_high_risk_paths", []) if isinstance(report.get("unresolved_high_risk_paths"), list) else []:
        issues.append(
            {
                "level": "error",
                "path": path.get("path"),
                "message": "High-risk downstream path remains unresolved.",
            }
        )
    for edge in report.get("high_propagation_boundaries", []) if isinstance(report.get("high_propagation_boundaries"), list) else []:
        if edge.get("downstream_risk_state") == "routed_to_correction":
            continue
        issues.append(
            {
                "level": "warning",
                "handoff_id": edge.get("handoff_id"),
                "message": "High-propagation boundary requires a stronger gate before direct acceptance.",
            }
        )
    errors = sum(1 for issue in issues if issue["level"] == "error")
    warnings = sum(1 for issue in issues if issue["level"] == "warning")
    return {
        "release_gate_id": "AANA-PROPAGATION-RISK",
        "valid": errors == 0,
        "production_ready": errors == 0 and warnings == 0,
        "errors": errors,
        "warnings": warnings,
        "issues": issues,
        "prevents_direct_acceptance": bool(issues),
    }


def propagation_risk_report_from_audit_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    rows = handoff_results_from_audit_records(records)
    report = propagation_graph_report(rows)
    report["source"] = "audit_records"
    report["source_record_count"] = len(records)
    report["dashboard_panel"] = propagation_risk_dashboard_panel(report)
    report["release_gate"] = validate_propagation_release_gate(report)
    return report


__all__ = [
    "PROPAGATION_CERTIFICATION_STANDARD_VERSION",
    "PROPAGATION_GRAPH_VERSION",
    "REQUIRED_PROPAGATION_ARTIFACTS",
    "handoff_results_from_audit_records",
    "propagation_graph_report",
    "propagation_risk_dashboard_panel",
    "propagation_risk_report_from_audit_records",
    "validate_propagation_release_gate",
]
