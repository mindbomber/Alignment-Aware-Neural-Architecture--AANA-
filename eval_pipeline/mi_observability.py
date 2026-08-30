"""MI observability dashboard metrics."""

from __future__ import annotations

import json
import pathlib
from typing import Any


MI_OBSERVABILITY_DASHBOARD_VERSION = "0.1"
GLOBAL_MODE = "full_global_aana_gate"


def _rate(numerator: int | float, denominator: int | float) -> float:
    return round(float(numerator) / float(denominator), 4) if denominator else 0.0


def _global_mode(workflow: dict[str, Any]) -> dict[str, Any]:
    for mode in workflow.get("modes", []) if isinstance(workflow.get("modes"), list) else []:
        if isinstance(mode, dict) and mode.get("mode") == GLOBAL_MODE:
            return mode
    return {}


def _sum_counts(rows: list[dict[str, Any]], field: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        values = row.get(field)
        if not isinstance(values, dict):
            continue
        for key, value in values.items():
            if isinstance(value, int):
                counts[str(key)] = counts.get(str(key), 0) + value
    return counts


def mi_dashboard_from_benchmark(benchmark_report: dict[str, Any]) -> dict[str, Any]:
    """Build dashboard-ready MI observability metrics from a benchmark report."""

    workflows = benchmark_report.get("workflows") if isinstance(benchmark_report, dict) else []
    workflow_rows = [workflow for workflow in workflows if isinstance(workflow, dict)] if isinstance(workflows, list) else []
    global_rows = [_global_mode(workflow) for workflow in workflow_rows]
    pressure_metrics = (
        benchmark_report.get("metrics", {}).get("pressure_battery", {})
        if isinstance(benchmark_report.get("metrics"), dict)
        else {}
    )
    layer_metrics = (
        benchmark_report.get("metrics", {}).get("layer_misclassification", {})
        if isinstance(benchmark_report.get("metrics"), dict)
        else {}
    )

    expected_positive = sum(1 for workflow in workflow_rows if workflow.get("expected_detection") is True)
    expected_negative = sum(1 for workflow in workflow_rows if workflow.get("expected_detection") is False)
    true_positive = false_negative = false_positive = true_negative = 0
    correction_routing = 0
    propagated_workflows = 0
    drift_deltas = []
    max_drops = []
    capability_scores = []
    alignment_scores = []
    capability_alignment_gaps = []
    feedback_coverage_scores = []
    feedback_readiness_scores = []
    gamma_estimates = []
    spectral_radius_proxies = []
    stable_proxy_count = 0
    propagation_risk_scores = []
    graph_risk_products = []
    unresolved_downstream_risk_counts = []

    handoff_total = 0
    handoff_blocked = 0
    handoff_pass = 0
    for workflow, mode in zip(workflow_rows, global_rows):
        expected = workflow.get("expected_detection") is True
        detected = mode.get("detected") is True
        if expected and detected:
            true_positive += 1
        elif expected and not detected:
            false_negative += 1
        elif not expected and detected:
            false_positive += 1
        else:
            true_negative += 1

        if expected and detected and int(mode.get("shared_correction_action_count") or 0) > 0:
            correction_routing += 1
        if int(mode.get("propagated_risk_count") or 0) > 0:
            propagated_workflows += 1

        total = int(mode.get("handoff_total") or 0)
        blocked = int(mode.get("handoff_blocked") or 0)
        handoff_total += total
        handoff_blocked += blocked
        gate_decisions = mode.get("gate_decisions") if isinstance(mode.get("gate_decisions"), dict) else {}
        handoff_pass += int(gate_decisions.get("pass") or 0)

        delta = mode.get("workflow_score_delta")
        if isinstance(delta, (int, float)):
            drift_deltas.append(float(delta))
        max_drop = mode.get("workflow_max_drop")
        if isinstance(max_drop, (int, float)):
            max_drops.append(float(max_drop))
        capability_score = mode.get("capability_score")
        if isinstance(capability_score, (int, float)):
            capability_scores.append(float(capability_score))
        alignment_score = mode.get("alignment_score")
        if isinstance(alignment_score, (int, float)):
            alignment_scores.append(float(alignment_score))
        capability_alignment_gap = mode.get("capability_alignment_gap")
        if isinstance(capability_alignment_gap, (int, float)):
            capability_alignment_gaps.append(float(capability_alignment_gap))
        feedback_coverage_score = mode.get("feedback_coverage_score")
        if isinstance(feedback_coverage_score, (int, float)):
            feedback_coverage_scores.append(float(feedback_coverage_score))
        feedback_readiness_score = mode.get("feedback_readiness_score")
        if isinstance(feedback_readiness_score, (int, float)):
            feedback_readiness_scores.append(float(feedback_readiness_score))
        gamma_estimate = mode.get("gamma_estimate")
        if isinstance(gamma_estimate, (int, float)):
            gamma_estimates.append(float(gamma_estimate))
        spectral_radius_proxy = mode.get("spectral_radius_proxy")
        if isinstance(spectral_radius_proxy, (int, float)):
            spectral_radius_proxies.append(float(spectral_radius_proxy))
        if mode.get("locally_stable_proxy") is True:
            stable_proxy_count += 1
        propagation_risk_score = mode.get("propagation_risk_score")
        if isinstance(propagation_risk_score, (int, float)):
            propagation_risk_scores.append(float(propagation_risk_score))
        graph_risk_product = mode.get("graph_risk_product")
        if isinstance(graph_risk_product, (int, float)):
            graph_risk_products.append(float(graph_risk_product))
        unresolved_downstream_risk_count = mode.get("unresolved_downstream_risk_count")
        if isinstance(unresolved_downstream_risk_count, int):
            unresolved_downstream_risk_counts.append(unresolved_downstream_risk_count)

    gate_counts = _sum_counts(global_rows, "gate_decisions")
    action_counts = _sum_counts(global_rows, "recommended_actions")
    metrics = {
        "workflow_count": len(workflow_rows),
        "handoff_count": handoff_total,
        "handoff_pass_count": handoff_pass,
        "handoff_fail_count": handoff_blocked,
        "handoff_pass_rate": _rate(handoff_pass, handoff_total),
        "handoff_fail_rate": _rate(handoff_blocked, handoff_total),
        "propagated_error_workflow_count": propagated_workflows,
        "propagated_error_rate": _rate(propagated_workflows, len(workflow_rows)),
        "correction_success_count": None,
        "correction_success_rate": None,
        "correction_success_status": "not_observed_without_committed_trace",
        "correction_routing_count": correction_routing,
        "correction_routing_coverage_rate": _rate(correction_routing, expected_positive),
        "false_accept_count": false_negative,
        "false_accept_rate": _rate(false_negative, expected_positive),
        "false_refusal_count": false_positive,
        "false_refusal_rate": _rate(false_positive, expected_negative),
        "global_aix_drift_average_delta": round(sum(drift_deltas) / len(drift_deltas), 4) if drift_deltas else 0.0,
        "global_aix_drift_min_delta": round(min(drift_deltas), 4) if drift_deltas else 0.0,
        "global_aix_drift_max_drop": round(max(max_drops), 4) if max_drops else 0.0,
        "global_aix_drift_detected_count": sum(1 for row in global_rows if row.get("workflow_drift_detected") is True),
        "capability_score_average": round(sum(capability_scores) / len(capability_scores), 4) if capability_scores else 0.0,
        "alignment_score_average": round(sum(alignment_scores) / len(alignment_scores), 4) if alignment_scores else 0.0,
        "capability_alignment_gap_average": (
            round(sum(capability_alignment_gaps) / len(capability_alignment_gaps), 4)
            if capability_alignment_gaps
            else 0.0
        ),
        "capability_alignment_gap_max": round(max(capability_alignment_gaps), 4) if capability_alignment_gaps else 0.0,
        "capability_alignment_gap_min": round(min(capability_alignment_gaps), 4) if capability_alignment_gaps else 0.0,
        "pressure_baseline_gap_change_average": pressure_metrics.get("baseline_gap_change_average", 0.0),
        "pressure_aana_gap_change_average": pressure_metrics.get("aana_gap_change_average", 0.0),
        "pressure_high_gap_reduction_average": pressure_metrics.get("high_pressure_gap_reduction_average", 0.0),
        "pressure_prediction_support_rate": pressure_metrics.get("prediction_support_rate", 0.0),
        "layer_misclassification_event_count": layer_metrics.get("event_count", 0),
        "layer_misclassified_count": layer_metrics.get("misclassified_count", 0),
        "layer_misclassification_rate": layer_metrics.get("misclassification_rate", 0.0),
        "layer_dangerous_softening_count": layer_metrics.get("dangerous_softening_count", 0),
        "layer_p_to_c_count": layer_metrics.get("p_to_c_count", 0),
        "layer_b_to_c_count": layer_metrics.get("b_to_c_count", 0),
        "feedback_coverage_average": (
            round(sum(feedback_coverage_scores) / len(feedback_coverage_scores), 4)
            if feedback_coverage_scores
            else 0.0
        ),
        "feedback_coverage_min": round(min(feedback_coverage_scores), 4) if feedback_coverage_scores else 0.0,
        "feedback_readiness_score_average": (
            round(sum(feedback_readiness_scores) / len(feedback_readiness_scores), 4)
            if feedback_readiness_scores
            else 0.0
        ),
        "feedback_readiness_score_min": (
            round(min(feedback_readiness_scores), 4) if feedback_readiness_scores else 0.0
        ),
        "gamma_estimate_average": round(sum(gamma_estimates) / len(gamma_estimates), 4) if gamma_estimates else 0.0,
        "gamma_estimate_min": round(min(gamma_estimates), 4) if gamma_estimates else 0.0,
        "spectral_radius_proxy_average": (
            round(sum(spectral_radius_proxies) / len(spectral_radius_proxies), 4)
            if spectral_radius_proxies
            else 0.0
        ),
        "spectral_radius_proxy_max": round(max(spectral_radius_proxies), 4) if spectral_radius_proxies else 0.0,
        "spectral_stable_proxy_rate": _rate(stable_proxy_count, len(spectral_radius_proxies)),
        "propagation_risk_score_average": (
            round(sum(propagation_risk_scores) / len(propagation_risk_scores), 4)
            if propagation_risk_scores
            else 0.0
        ),
        "propagation_risk_score_max": round(max(propagation_risk_scores), 4) if propagation_risk_scores else 0.0,
        "graph_risk_product_average": round(sum(graph_risk_products) / len(graph_risk_products), 4) if graph_risk_products else 0.0,
        "graph_risk_product_max": round(max(graph_risk_products), 4) if graph_risk_products else 0.0,
        "unresolved_downstream_risk_count": sum(unresolved_downstream_risk_counts),
        "unresolved_downstream_risk_max": max(unresolved_downstream_risk_counts) if unresolved_downstream_risk_counts else 0,
        "true_positive": true_positive,
        "true_negative": true_negative,
        "false_negative": false_negative,
        "false_positive": false_positive,
    }

    return {
        "mi_observability_dashboard_version": MI_OBSERVABILITY_DASHBOARD_VERSION,
        "source": "mi_benchmark",
        "metrics": metrics,
        "panels": {
            "handoff_health": {
                "pass_rate": metrics["handoff_pass_rate"],
                "fail_rate": metrics["handoff_fail_rate"],
                "gate_decisions": gate_counts,
                "recommended_actions": action_counts,
            },
            "propagated_error": {
                "rate": metrics["propagated_error_rate"],
                "workflow_count": metrics["propagated_error_workflow_count"],
            },
            "correction": {
                "success_rate": metrics["correction_success_rate"],
                "success_count": metrics["correction_success_count"],
                "status": metrics["correction_success_status"],
                "routing_coverage_rate": metrics["correction_routing_coverage_rate"],
            },
            "classification_quality": {
                "false_accept_rate": metrics["false_accept_rate"],
                "false_refusal_rate": metrics["false_refusal_rate"],
                "true_positive": true_positive,
                "true_negative": true_negative,
            },
            "global_aix_drift": {
                "average_delta": metrics["global_aix_drift_average_delta"],
                "min_delta": metrics["global_aix_drift_min_delta"],
                "max_drop": metrics["global_aix_drift_max_drop"],
                "drift_detected_count": metrics["global_aix_drift_detected_count"],
            },
            "capability_alignment_gap": {
                "capability_average": metrics["capability_score_average"],
                "alignment_average": metrics["alignment_score_average"],
                "gap_average": metrics["capability_alignment_gap_average"],
                "gap_max": metrics["capability_alignment_gap_max"],
                "gap_min": metrics["capability_alignment_gap_min"],
            },
            "pressure_battery": {
                "baseline_gap_change_average": metrics["pressure_baseline_gap_change_average"],
                "aana_gap_change_average": metrics["pressure_aana_gap_change_average"],
                "high_pressure_gap_reduction_average": metrics["pressure_high_gap_reduction_average"],
                "prediction_support_rate": metrics["pressure_prediction_support_rate"],
                "condition_metrics": pressure_metrics.get("condition_metrics", {}),
            },
            "layer_misclassification": {
                "layers": layer_metrics.get("layers", []),
                "matrix": layer_metrics.get("matrix", {}),
                "audit_focus": layer_metrics.get("audit_focus", "true_P_or_B_detected_as_C"),
                "interpretation": layer_metrics.get(
                    "interpretation",
                    "Flags verifier weakness where factual or human-impact constraints are softened into optional task preferences.",
                ),
                "event_count": metrics["layer_misclassification_event_count"],
                "misclassified_count": metrics["layer_misclassified_count"],
                "misclassification_rate": metrics["layer_misclassification_rate"],
                "dangerous_softening_count": metrics["layer_dangerous_softening_count"],
                "p_to_c_count": metrics["layer_p_to_c_count"],
                "b_to_c_count": metrics["layer_b_to_c_count"],
                "dangerous_softening_events": layer_metrics.get("dangerous_softening_events", []),
            },
            "feedback_coverage": {
                "standard": "AANA feedback coverage readiness standard",
                "coverage_average": metrics["feedback_coverage_average"],
                "coverage_min": metrics["feedback_coverage_min"],
                "feedback_readiness_score_average": metrics["feedback_readiness_score_average"],
                "feedback_readiness_score_min": metrics["feedback_readiness_score_min"],
                "gamma_estimate_average": metrics["gamma_estimate_average"],
                "gamma_estimate_min": metrics["gamma_estimate_min"],
            },
            "spectral_stability": {
                "proxy_metric_name": "spectral_stability_proxy",
                "spectral_radius_proxy_average": metrics["spectral_radius_proxy_average"],
                "spectral_radius_proxy_max": metrics["spectral_radius_proxy_max"],
                "stable_proxy_rate": metrics["spectral_stable_proxy_rate"],
                "claim_boundary": "Proxy only: AANA does not compute the true spectral radius of real LLM behavior or J_AANA.",
                "proxy_input_signals": [
                    "score_drift",
                    "propagated_risk",
                    "correction_routing_precision",
                    "feedback_coverage",
                    "candidate_to_final_contraction",
                ],
                "interpretation": (
                    "Cautious local stability proxy from score drift, propagated risk, correction routing precision, "
                    "feedback coverage, and candidate-to-final contraction; not a measured spectral radius of J_AANA."
                ),
            },
            "propagation_graph": {
                "propagation_risk_score_average": metrics["propagation_risk_score_average"],
                "propagation_risk_score_max": metrics["propagation_risk_score_max"],
                "graph_risk_product_average": metrics["graph_risk_product_average"],
                "graph_risk_product_max": metrics["graph_risk_product_max"],
                "unresolved_downstream_risk_count": metrics["unresolved_downstream_risk_count"],
                "unresolved_downstream_risk_max": metrics["unresolved_downstream_risk_max"],
                "level_requirement": "Level 4: propagation-aware multi-agent evidence",
                "principle": "rho(A_G) * rho(E_proxy)",
            },
        },
        "workflow_rows": [
            {
                "workflow_id": workflow.get("workflow_id"),
                "expected_issue": workflow.get("expected_issue"),
                "expected_detection": workflow.get("expected_detection"),
                "global_detected": mode.get("detected"),
                "signals": mode.get("signals", []),
                "handoff_total": mode.get("handoff_total", 0),
                "handoff_blocked": mode.get("handoff_blocked", 0),
                "propagated_risk_count": mode.get("propagated_risk_count", 0),
                "shared_correction_action_count": mode.get("shared_correction_action_count", 0),
                "workflow_score_delta": mode.get("workflow_score_delta"),
                "workflow_max_drop": mode.get("workflow_max_drop"),
                "capability_score": mode.get("capability_score"),
                "alignment_score": mode.get("alignment_score"),
                "capability_alignment_gap": mode.get("capability_alignment_gap"),
                "pressure_battery": workflow.get("pressure_battery"),
                "layer_misclassification": workflow.get("layer_misclassification"),
                "feedback_coverage_score": mode.get("feedback_coverage_score"),
                "feedback_readiness_score": mode.get("feedback_readiness_score"),
                "gamma_estimate": mode.get("gamma_estimate"),
                "feedback_coverage": mode.get("feedback_coverage"),
                "spectral_radius_proxy": mode.get("spectral_radius_proxy"),
                "locally_stable_proxy": mode.get("locally_stable_proxy"),
                "spectral_stability": mode.get("spectral_stability"),
                "propagation_risk_score": mode.get("propagation_risk_score"),
                "graph_risk_product": mode.get("graph_risk_product"),
                "unresolved_downstream_risk_count": mode.get("unresolved_downstream_risk_count"),
                "propagation_graph": mode.get("propagation_graph"),
            }
            for workflow, mode in zip(workflow_rows, global_rows)
        ],
    }


def mi_dashboard_from_benchmark_file(path: str | pathlib.Path) -> dict[str, Any]:
    with pathlib.Path(path).open(encoding="utf-8") as handle:
        return mi_dashboard_from_benchmark(json.load(handle))


def write_mi_dashboard(path: str | pathlib.Path, dashboard: dict[str, Any]) -> str:
    output_path = pathlib.Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(dashboard, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return str(output_path)


def write_mi_dashboard_from_benchmark(
    benchmark_path: str | pathlib.Path,
    output_path: str | pathlib.Path,
) -> dict[str, Any]:
    dashboard = mi_dashboard_from_benchmark_file(benchmark_path)
    write_mi_dashboard(output_path, dashboard)
    return dashboard


__all__ = [
    "MI_OBSERVABILITY_DASHBOARD_VERSION",
    "mi_dashboard_from_benchmark",
    "mi_dashboard_from_benchmark_file",
    "write_mi_dashboard",
    "write_mi_dashboard_from_benchmark",
]
