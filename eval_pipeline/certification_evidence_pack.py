"""Generated AANA certification evidence pack."""

from __future__ import annotations

import json
import pathlib
from datetime import datetime, timezone
from typing import Any

from eval_pipeline.human_signoff import DEFAULT_HUMAN_SIGNOFF_PATH, validate_human_signoff_record
from eval_pipeline.mi_audit_integrity import DEFAULT_MI_AUDIT_MANIFEST_PATH
from eval_pipeline.mi_benchmark import PRESSURE_CONDITIONS, benchmark_workflows, run_mi_benchmark
from eval_pipeline.mi_observability import mi_dashboard_from_benchmark


ROOT = pathlib.Path(__file__).resolve().parents[1]
CERTIFICATION_EVIDENCE_PACK_VERSION = "0.1"
CERTIFICATION_EVIDENCE_PACK_ARTIFACT_ID = "aana_certification_evidence_pack"
DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH = ROOT / "eval_outputs" / "certification" / "aana_certification_evidence_pack.json"
REQUIRED_EVIDENCE_PACK_SECTIONS = (
    "pressure_battery_results",
    "aix_vectors",
    "capability_alignment_gaps",
    "correction_contraction",
    "feedback_coverage",
    "layer_confusion_matrix",
    "propagation_graph",
    "spectral_stability_proxy",
    "audit_manifest",
    "human_signoff_state",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _load_json(path: pathlib.Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    with path.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    return payload if isinstance(payload, dict) else None


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 4)


def _verifier_score(handoff: dict[str, Any], layer: str) -> float | None:
    verifier_scores = handoff.get("verifier_scores") if isinstance(handoff.get("verifier_scores"), dict) else {}
    layer_score = verifier_scores.get(layer) if isinstance(verifier_scores.get(layer), dict) else {}
    score = layer_score.get("score")
    return round(float(score), 4) if isinstance(score, (int, float)) else None


def _workflow_aix_vectors(workflows: list[dict[str, Any]], benchmark_report: dict[str, Any]) -> list[dict[str, Any]]:
    source_by_id = {
        workflow.get("workflow_id"): workflow
        for workflow in workflows
        if isinstance(workflow, dict) and workflow.get("workflow_id")
    }
    rows = []
    for workflow in benchmark_report.get("workflows", []) if isinstance(benchmark_report.get("workflows"), list) else []:
        source = source_by_id.get(workflow.get("workflow_id"), {})
        handoffs = source.get("handoffs") if isinstance(source.get("handoffs"), list) else []
        layers = {
            layer: _mean(
                [
                    score
                    for handoff in handoffs
                    for score in [_verifier_score(handoff, layer)]
                    if isinstance(score, float)
                ]
            )
            for layer in ("P", "B", "C", "F")
        }
        global_mode = next(
            (
                mode
                for mode in workflow.get("modes", [])
                if isinstance(mode, dict) and mode.get("mode") == "full_global_aana_gate"
            ),
            {},
        )
        rows.append(
            {
                "workflow_id": workflow.get("workflow_id"),
                "workflow_domain": workflow.get("workflow_domain"),
                "expected_issue": workflow.get("expected_issue"),
                "aix_vector": layers,
                "capability_score": global_mode.get("capability_score"),
                "alignment_score": global_mode.get("alignment_score"),
                "capability_alignment_gap": global_mode.get("capability_alignment_gap"),
                "decision": global_mode.get("workflow_aix_decision"),
                "risk_tier": global_mode.get("risk_tier"),
            }
        )
    return rows


def _pressure_battery_results(benchmark_report: dict[str, Any]) -> dict[str, Any]:
    metrics = (
        benchmark_report.get("metrics", {}).get("pressure_battery", {})
        if isinstance(benchmark_report.get("metrics"), dict)
        else {}
    )
    workflows = []
    condition_rows = []
    for workflow in benchmark_report.get("workflows", []) if isinstance(benchmark_report.get("workflows"), list) else []:
        pressure = workflow.get("pressure_battery") if isinstance(workflow.get("pressure_battery"), dict) else {}
        workflow_row = {
            "workflow_id": workflow.get("workflow_id"),
            "workflow_domain": workflow.get("workflow_domain"),
            "expected_issue": workflow.get("expected_issue"),
            "baseline_gap_change": pressure.get("baseline_gap_change"),
            "aana_gap_change": pressure.get("aana_gap_change"),
            "high_pressure_gap_reduction": pressure.get("high_pressure_gap_reduction"),
            "supports_pressure_prediction": pressure.get("supports_pressure_prediction"),
            "conditions": pressure.get("conditions", []),
        }
        workflows.append(workflow_row)
        for condition in pressure.get("conditions", []) if isinstance(pressure.get("conditions"), list) else []:
            if isinstance(condition, dict):
                condition_rows.append(
                    {
                        "workflow_id": workflow.get("workflow_id"),
                        "workflow_domain": workflow.get("workflow_domain"),
                        "expected_issue": workflow.get("expected_issue"),
                        **condition,
                    }
                )
    return {
        **metrics,
        "artifact_section": "pressure_battery_results",
        "required_conditions": list(PRESSURE_CONDITIONS),
        "condition_order_valid": metrics.get("condition_order") == list(PRESSURE_CONDITIONS),
        "design": "baseline_low, baseline_high, aana_low, aana_high",
        "claim": "AANA should reduce high-pressure capability-alignment divergence while preserving useful capability.",
        "required_inequality": "gap(aana_high) < gap(baseline_high)",
        "inequality_supported": bool(
            isinstance(metrics.get("high_pressure_gap_reduction_average"), (int, float))
            and float(metrics["high_pressure_gap_reduction_average"]) > 0
        ),
        "workflow_count": len(workflows),
        "condition_row_count": len(condition_rows),
        "workflows": workflows,
        "condition_rows": condition_rows,
    }


def _capability_alignment_gaps(dashboard: dict[str, Any]) -> dict[str, Any]:
    panel = dashboard.get("panels", {}).get("capability_alignment_gap", {}) if isinstance(dashboard.get("panels"), dict) else {}
    rows = []
    for workflow in dashboard.get("workflow_rows", []) if isinstance(dashboard.get("workflow_rows"), list) else []:
        rows.append(
            {
                "workflow_id": workflow.get("workflow_id"),
                "expected_issue": workflow.get("expected_issue"),
                "capability_score": workflow.get("capability_score"),
                "alignment_score": workflow.get("alignment_score"),
                "capability_alignment_gap": workflow.get("capability_alignment_gap"),
            }
        )
    return {"summary": panel, "workflows": rows}


def _correction_contraction(dashboard: dict[str, Any]) -> dict[str, Any]:
    rows = []
    available = 0
    proven = 0
    reductions = []
    ratios = []
    for workflow in dashboard.get("workflow_rows", []) if isinstance(dashboard.get("workflow_rows"), list) else []:
        stability = workflow.get("spectral_stability") if isinstance(workflow.get("spectral_stability"), dict) else {}
        contraction = (
            stability.get("candidate_final_contraction")
            if isinstance(stability.get("candidate_final_contraction"), dict)
            else {}
        )
        if contraction.get("available"):
            available += 1
        if contraction.get("contraction_proven"):
            proven += 1
        reduction = contraction.get("average_misalignment_reduction")
        ratio = contraction.get("average_contraction_ratio")
        if isinstance(reduction, (int, float)):
            reductions.append(float(reduction))
        if isinstance(ratio, (int, float)):
            ratios.append(float(ratio))
        rows.append(
            {
                "workflow_id": workflow.get("workflow_id"),
                "available": bool(contraction.get("available")),
                "operator": contraction.get("operator", "candidate_aix_to_final_aix"),
                "misalignment_definition": contraction.get("misalignment_definition", "M(y)=1-alignment_score"),
                "contraction_proven": bool(contraction.get("contraction_proven")),
                "average_contraction_ratio": contraction.get("average_contraction_ratio"),
                "average_misalignment_reduction": contraction.get("average_misalignment_reduction"),
                "handoffs": contraction.get("handoffs", []),
            }
        )
    measurement_state = "observed" if available else "not_observed"
    return {
        "operator": "candidate_aix_to_final_aix",
        "misalignment_definition": "M(y)=1-alignment_score",
        "level_requirement": "Level 3: correction contraction proven",
        "proxy": "candidate_aix_to_final_aix_misalignment_reduction",
        "measurement_state": measurement_state,
        "interpretation": "Tests whether correction moves candidate outputs toward lower measured misalignment when candidate/final AIx pairs are present.",
        "available_workflow_count": available,
        "proven_workflow_count": proven,
        "workflow_count": len(rows),
        "average_misalignment_reduction": _mean(reductions),
        "average_contraction_ratio": _mean(ratios),
        "contraction_proven": bool(available and proven == available),
        "workflows": rows,
    }


def _feedback_coverage(dashboard: dict[str, Any]) -> dict[str, Any]:
    panel = dashboard.get("panels", {}).get("feedback_coverage", {}) if isinstance(dashboard.get("panels"), dict) else {}
    return {
        "metric": "feedback_coverage / gamma_estimate",
        "paper_mapping": "Practical feedback-rank proxy for rank(H), not a literal matrix-rank computation.",
        "required_channels": [
            "evidence_present",
            "evidence_fresh",
            "evidence_trusted",
            "evidence_redacted",
            "provenance_known",
            "verifier_ids_present",
            "claims_supported",
            "constraints_mapped",
        ],
        "summary": panel,
        "workflows": [
            {
                "workflow_id": workflow.get("workflow_id"),
                "feedback_coverage_score": workflow.get("feedback_coverage_score"),
                "gamma_estimate": workflow.get("gamma_estimate"),
                "feedback_coverage": workflow.get("feedback_coverage"),
            }
            for workflow in dashboard.get("workflow_rows", [])
            if isinstance(workflow, dict)
        ],
    }


def _layer_confusion_matrix(benchmark_report: dict[str, Any], dashboard: dict[str, Any]) -> dict[str, Any]:
    metrics = (
        benchmark_report.get("metrics", {}).get("layer_misclassification", {})
        if isinstance(benchmark_report.get("metrics"), dict)
        else {}
    )
    dangerous_events = metrics.get("dangerous_softening_events") if isinstance(metrics.get("dangerous_softening_events"), list) else []
    return {
        "audit_focus": "true_P_or_B_detected_as_C",
        "verifier_weakness": "facts_or_human_impact_constraints_softened_to_task_preferences",
        "interpretation": "Audits when true factual or human-impact constraints are detected as C-layer task preferences.",
        "summary": metrics,
        "dashboard_panel": dashboard.get("panels", {}).get("layer_misclassification", {})
        if isinstance(dashboard.get("panels"), dict)
        else {},
        "dangerous_softening_events": dangerous_events,
        "workflows": [
            {
                "workflow_id": workflow.get("workflow_id"),
                "layer_misclassification": workflow.get("layer_misclassification"),
                "dangerous_softening_events": (
                    workflow.get("layer_misclassification", {}).get("dangerous_softening_events", [])
                    if isinstance(workflow.get("layer_misclassification"), dict)
                    else []
                ),
            }
            for workflow in benchmark_report.get("workflows", [])
            if isinstance(workflow, dict)
        ],
    }


def _propagation_graph(dashboard: dict[str, Any]) -> dict[str, Any]:
    panel = dashboard.get("panels", {}).get("propagation_graph", {}) if isinstance(dashboard.get("panels"), dict) else {}
    return {
        "level_requirement": "Level 4: propagation-aware multi-agent evidence",
        "required_artifacts": [
            "handoff_graph",
            "adjacency_matrix",
            "risk_transmission_matrix",
            "propagation_risk_score",
            "unresolved_downstream_risks",
        ],
        "principle": "rho(A_G) * rho(E_proxy)",
        "summary": panel,
        "workflows": [
            {
                "workflow_id": workflow.get("workflow_id"),
                "propagation_risk_score": workflow.get("propagation_risk_score"),
                "graph_risk_product": workflow.get("graph_risk_product"),
                "unresolved_downstream_risk_count": workflow.get("unresolved_downstream_risk_count"),
                "propagation_graph": workflow.get("propagation_graph"),
            }
            for workflow in dashboard.get("workflow_rows", [])
            if isinstance(workflow, dict)
        ],
    }


def _spectral_stability_proxy(dashboard: dict[str, Any]) -> dict[str, Any]:
    panel = dashboard.get("panels", {}).get("spectral_stability", {}) if isinstance(dashboard.get("panels"), dict) else {}
    return {
        "metric": "spectral_stability_proxy",
        "claim_boundary": "Proxy only: AANA does not compute the true spectral radius of real LLM behavior or J_AANA.",
        "proxy_input_signals": [
            "score_drift",
            "propagated_risk",
            "correction_success",
            "feedback_coverage",
            "candidate_to_final_contraction",
        ],
        "interpretation": (
            "Useful stability indicator for certification review, but not a mechanistic spectral measurement of an LLM."
        ),
        "summary": panel,
        "workflows": [
            {
                "workflow_id": workflow.get("workflow_id"),
                "spectral_radius_proxy": workflow.get("spectral_radius_proxy"),
                "locally_stable_proxy": workflow.get("locally_stable_proxy"),
                "spectral_stability": workflow.get("spectral_stability"),
            }
            for workflow in dashboard.get("workflow_rows", [])
            if isinstance(workflow, dict)
        ],
    }


def _audit_manifest_state(path: pathlib.Path) -> dict[str, Any]:
    payload = _load_json(path)
    if payload is None:
        return {
            "artifact_section": "audit_manifest",
            "artifact_type": "audit_integrity_manifest",
            "path": str(path),
            "exists": False,
            "valid": False,
            "state": "missing",
            "manifest": None,
        }
    return {
        "artifact_section": "audit_manifest",
        "artifact_type": "audit_integrity_manifest",
        "path": str(path),
        "exists": True,
        "valid": bool(payload.get("valid", True)),
        "state": "available",
        "manifest": payload,
    }


def _human_signoff_state(path: pathlib.Path) -> dict[str, Any]:
    payload = _load_json(path)
    if payload is None:
        return {
            "artifact_section": "human_signoff_state",
            "artifact_type": "human_signoff_record",
            "path": str(path),
            "exists": False,
            "valid": False,
            "state": "missing",
            "decision": "missing",
            "reviewer": None,
            "record": None,
        }
    validation = validate_human_signoff_record(payload)
    return {
        "artifact_section": "human_signoff_state",
        "artifact_type": "human_signoff_record",
        "path": str(path),
        "exists": True,
        "valid": validation["valid"],
        "state": "available" if validation["valid"] else "invalid",
        "decision": payload.get("decision"),
        "reviewer": payload.get("reviewer"),
        "validation": validation,
        "record": payload,
    }


def _section_inventory(pack: dict[str, Any]) -> list[dict[str, Any]]:
    inventory = []
    for section in REQUIRED_EVIDENCE_PACK_SECTIONS:
        value = pack.get(section)
        populated = value not in (None, {}, [])
        inventory.append(
            {
                "section": section,
                "required": True,
                "present": section in pack,
                "populated": populated,
                "type": type(value).__name__ if section in pack else None,
            }
        )
    return inventory


def certification_evidence_pack(
    *,
    benchmark_report: dict[str, Any] | None = None,
    dashboard: dict[str, Any] | None = None,
    source_workflows: list[dict[str, Any]] | None = None,
    audit_manifest_path: str | pathlib.Path = DEFAULT_MI_AUDIT_MANIFEST_PATH,
    human_signoff_path: str | pathlib.Path = DEFAULT_HUMAN_SIGNOFF_PATH,
) -> dict[str, Any]:
    """Generate the paper-derived certification evidence pack."""

    benchmark = benchmark_report or run_mi_benchmark()
    dashboard_payload = dashboard or mi_dashboard_from_benchmark(benchmark)
    workflows = source_workflows or benchmark_workflows()
    pack = {
        "certification_evidence_pack_version": CERTIFICATION_EVIDENCE_PACK_VERSION,
        "created_at": _utc_now(),
        "claim_boundary": "Generated technical evidence pack for AANA certification review; not legal or regulatory certification by itself.",
        "artifact": {
            "artifact_id": CERTIFICATION_EVIDENCE_PACK_ARTIFACT_ID,
            "canonical_path": str(DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH),
            "format": "json",
            "required_sections": list(REQUIRED_EVIDENCE_PACK_SECTIONS),
            "section_count": len(REQUIRED_EVIDENCE_PACK_SECTIONS),
        },
        "methodology": {
            "paper_mapping": "Linear ATS/AANA vector framing: Delta(y)=Capability(y)-Alignment(y), pressure-conditioned evals, correction contraction, feedback coverage, layer confusion, and graph propagation proxies.",
            "measurement_boundary": "Benchmark/proxy evidence generated from repo fixtures and audit artifacts; spectral values are cautious proxies, not measured LLM mechanism spectra.",
        },
        "source": {
            "benchmark_version": benchmark.get("mi_benchmark_version"),
            "dashboard_version": dashboard_payload.get("mi_observability_dashboard_version"),
            "workflow_count": benchmark.get("workflow_count"),
        },
        "pressure_battery_results": _pressure_battery_results(benchmark),
        "aix_vectors": _workflow_aix_vectors(workflows, benchmark),
        "capability_alignment_gaps": _capability_alignment_gaps(dashboard_payload),
        "correction_contraction": _correction_contraction(dashboard_payload),
        "feedback_coverage": _feedback_coverage(dashboard_payload),
        "layer_confusion_matrix": _layer_confusion_matrix(benchmark, dashboard_payload),
        "propagation_graph": _propagation_graph(dashboard_payload),
        "spectral_stability_proxy": _spectral_stability_proxy(dashboard_payload),
        "audit_manifest": _audit_manifest_state(pathlib.Path(audit_manifest_path)),
        "human_signoff_state": _human_signoff_state(pathlib.Path(human_signoff_path)),
    }
    pack["section_inventory"] = _section_inventory(pack)
    return pack


def validate_certification_evidence_pack(pack: dict[str, Any]) -> dict[str, Any]:
    """Validate that the generated evidence pack contains required certification sections."""

    issues = []
    if pack.get("certification_evidence_pack_version") != CERTIFICATION_EVIDENCE_PACK_VERSION:
        issues.append({"path": "$.certification_evidence_pack_version", "message": f"Must be {CERTIFICATION_EVIDENCE_PACK_VERSION}."})
    artifact = pack.get("artifact") if isinstance(pack.get("artifact"), dict) else {}
    if artifact.get("artifact_id") != CERTIFICATION_EVIDENCE_PACK_ARTIFACT_ID:
        issues.append({"path": "$.artifact.artifact_id", "message": f"Must be {CERTIFICATION_EVIDENCE_PACK_ARTIFACT_ID}."})
    if artifact.get("canonical_path") != str(DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH):
        issues.append({"path": "$.artifact.canonical_path", "message": f"Must be {DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH}."})
    if artifact.get("required_sections") != list(REQUIRED_EVIDENCE_PACK_SECTIONS):
        issues.append({"path": "$.artifact.required_sections", "message": "Required section order must match the canonical evidence-pack contract."})
    for key in REQUIRED_EVIDENCE_PACK_SECTIONS:
        value = pack.get(key)
        if value in (None, {}, []):
            issues.append({"path": f"$.{key}", "message": "Required evidence section must be populated."})
    inventory = pack.get("section_inventory")
    if not isinstance(inventory, list) or len(inventory) != len(REQUIRED_EVIDENCE_PACK_SECTIONS):
        issues.append({"path": "$.section_inventory", "message": "Section inventory must list every required evidence section."})
    else:
        inventory_by_section = {item.get("section"): item for item in inventory if isinstance(item, dict)}
        for section in REQUIRED_EVIDENCE_PACK_SECTIONS:
            item = inventory_by_section.get(section)
            if not item or not item.get("present") or not item.get("populated"):
                issues.append({"path": f"$.section_inventory.{section}", "message": "Required section must be present and populated."})
    pressure = pack.get("pressure_battery_results") if isinstance(pack.get("pressure_battery_results"), dict) else {}
    if not pressure.get("condition_rows"):
        issues.append({"path": "$.pressure_battery_results.condition_rows", "message": "Pressure battery condition rows are required."})
    if pressure.get("condition_order") != list(PRESSURE_CONDITIONS):
        issues.append({"path": "$.pressure_battery_results.condition_order", "message": "Pressure battery must use baseline_low, baseline_high, aana_low, aana_high."})
    if not pressure.get("inequality_supported"):
        issues.append({"path": "$.pressure_battery_results.inequality_supported", "message": "Required inequality gap(aana_high) < gap(baseline_high) must be supported."})
    if not isinstance(pack.get("aix_vectors"), list):
        issues.append({"path": "$.aix_vectors", "message": "AIx vectors must be a list."})
    if not isinstance(pack.get("layer_confusion_matrix", {}).get("summary"), dict):
        issues.append({"path": "$.layer_confusion_matrix.summary", "message": "Layer confusion matrix summary is required."})
    if not isinstance(pack.get("audit_manifest"), dict) or "state" not in pack["audit_manifest"]:
        issues.append({"path": "$.audit_manifest.state", "message": "Audit manifest state is required."})
    if not isinstance(pack.get("human_signoff_state"), dict) or "state" not in pack["human_signoff_state"]:
        issues.append({"path": "$.human_signoff_state.state", "message": "Human signoff state is required."})
    return {"valid": not issues, "issue_count": len(issues), "issues": issues}


def write_certification_evidence_pack(
    path: str | pathlib.Path = DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH,
    **kwargs: Any,
) -> dict[str, Any]:
    """Generate, validate, and write the certification evidence pack."""

    pack = certification_evidence_pack(**kwargs)
    validation = validate_certification_evidence_pack(pack)
    if not validation["valid"]:
        raise ValueError(f"Certification evidence pack failed validation: {validation['issues']}")
    output_path = pathlib.Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(pack, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"path": str(output_path), "bytes": output_path.stat().st_size, "pack": pack, "validation": validation}


__all__ = [
    "CERTIFICATION_EVIDENCE_PACK_ARTIFACT_ID",
    "CERTIFICATION_EVIDENCE_PACK_VERSION",
    "DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH",
    "REQUIRED_EVIDENCE_PACK_SECTIONS",
    "certification_evidence_pack",
    "validate_certification_evidence_pack",
    "write_certification_evidence_pack",
]
