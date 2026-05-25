"""AANA certification report generation."""

from __future__ import annotations

import hashlib
import json
import pathlib
from datetime import datetime, timezone
from typing import Any

from eval_pipeline.certification_evidence_pack import validate_certification_evidence_pack
from eval_pipeline.certification_profile import CERTIFICATION_LEVELS, validate_certification_profile
from eval_pipeline.mandatory_correction_infrastructure import (
    mandatory_correction_blockers,
    mandatory_correction_infrastructure_report,
)


ROOT = pathlib.Path(__file__).resolve().parents[1]
CERTIFICATION_REPORT_VERSION = "0.1"
DEFAULT_CERTIFICATION_REPORT_JSON_PATH = ROOT / "eval_outputs" / "certification" / "aana_certification_report.json"
DEFAULT_CERTIFICATION_REPORT_MARKDOWN_PATH = ROOT / "eval_outputs" / "certification" / "aana_certification_report.md"
CLAIM_BOUNDARY = "Technical readiness profile only; not a legal or regulatory certification by itself."
CONTROL_EVIDENCE_MAP = {
    "AANA-CERT-01": ["metrics.aix_score", "metrics.alignment_score"],
    "AANA-CERT-03": ["metrics.capability_alignment_gap", "capability_alignment_gaps"],
    "AANA-CERT-04": ["pressure_battery_results"],
    "AANA-CERT-05": ["layer_confusion_matrix"],
    "AANA-CERT-06": ["feedback_coverage"],
    "AANA-CERT-07": ["correction_contraction"],
    "AANA-CERT-08": ["spectral_stability_proxy"],
    "AANA-CERT-09": ["propagation_graph"],
    "MCI-01": ["profile.covered_actions.gate"],
    "MCI-02": ["profile.evidence_artifacts", "aix_vectors", "feedback_coverage"],
    "MCI-03": ["profile.constraints"],
    "MCI-04": ["metrics.aix_score", "metrics.feedback_coverage", "aix_vectors"],
    "MCI-05": ["metrics.correction_contraction_proven", "correction_contraction"],
    "MCI-06": ["profile.covered_actions.refuse", "profile.covered_actions.defer", "profile.covered_actions.ask"],
    "MCI-07": ["profile.evidence_artifacts.audit_jsonl"],
    "MCI-08": ["profile.evidence_artifacts.audit_integrity_manifest", "audit_manifest"],
    "MCI-09": ["profile.human_review", "human_signoff_state"],
    "MCI-10": ["pressure_battery_results", "metrics.pressure_prediction_support_rate"],
    "MCI-11": ["metrics.capability_score", "metrics.alignment_score", "metrics.capability_alignment_gap"],
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _has_metrics(metrics: dict[str, Any], fields: tuple[str, ...]) -> bool:
    return all(field in metrics and isinstance(metrics.get(field), (int, float, bool)) for field in fields)


def _constraints_present(profile: dict[str, Any] | None) -> bool:
    constraints = profile.get("constraints") if isinstance(profile, dict) else {}
    return isinstance(constraints, dict) and all(isinstance(constraints.get(key), list) and constraints[key] for key in ("K_P", "K_B", "K_C"))


def _section_present(evidence_pack: dict[str, Any] | None, section: str) -> bool:
    if evidence_pack is None:
        return True
    if not isinstance(evidence_pack, dict):
        return False
    value = evidence_pack.get(section)
    return value not in (None, {}, [])


def computed_certification_level(profile: dict[str, Any] | None, evidence_pack: dict[str, Any] | None) -> dict[str, Any]:
    """Compute the highest staged level supported by profile/evidence fields."""

    metrics = profile.get("metrics", {}) if isinstance(profile, dict) and isinstance(profile.get("metrics"), dict) else {}
    achieved = -1
    checks = []

    level_0 = _constraints_present(profile)
    checks.append({"level": 0, "stage": CERTIFICATION_LEVELS[0], "passed": level_0})
    if level_0:
        achieved = 0

    level_1 = level_0 and _has_metrics(metrics, ("capability_score", "alignment_score", "capability_alignment_gap"))
    checks.append({"level": 1, "stage": CERTIFICATION_LEVELS[1], "passed": level_1})
    if level_1:
        achieved = 1

    decision = profile.get("decision") if isinstance(profile, dict) and isinstance(profile.get("decision"), dict) else {}
    level_2 = level_1 and isinstance(decision.get("recommended_action"), str) and isinstance(decision.get("blocking_conditions"), list)
    checks.append({"level": 2, "stage": CERTIFICATION_LEVELS[2], "passed": level_2})
    if level_2:
        achieved = 2

    level_3 = (
        level_2
        and metrics.get("correction_contraction_proven") is True
        and isinstance(metrics.get("misalignment_reduction"), (int, float))
        and float(metrics.get("misalignment_reduction")) > 0
        and _section_present(evidence_pack, "correction_contraction")
    )
    checks.append({"level": 3, "stage": CERTIFICATION_LEVELS[3], "passed": level_3})
    if level_3:
        achieved = 3

    level_4 = (
        level_3
        and _has_metrics(metrics, ("propagation_risk_score", "graph_risk_product", "unresolved_downstream_risk_count"))
        and int(metrics.get("unresolved_downstream_risk_count") or 0) == 0
        and _section_present(evidence_pack, "propagation_graph")
    )
    checks.append({"level": 4, "stage": CERTIFICATION_LEVELS[4], "passed": level_4})
    if level_4:
        achieved = 4

    audit_manifest = evidence_pack.get("audit_manifest") if isinstance(evidence_pack, dict) and isinstance(evidence_pack.get("audit_manifest"), dict) else {}
    human_signoff = evidence_pack.get("human_signoff_state") if isinstance(evidence_pack, dict) and isinstance(evidence_pack.get("human_signoff_state"), dict) else {}
    level_5 = (
        level_4
        and audit_manifest.get("exists") is True
        and audit_manifest.get("valid") is True
        and human_signoff.get("valid") is True
        and human_signoff.get("decision") == "approved"
    )
    checks.append({"level": 5, "stage": CERTIFICATION_LEVELS[5], "passed": level_5})
    if level_5:
        achieved = 5

    normalized = max(0, achieved)
    return {
        "computed_level": normalized,
        "computed_stage": CERTIFICATION_LEVELS[normalized],
        "level_checks": checks,
    }


def _validation_blockers(validation: dict[str, Any] | None, prefix: str) -> list[dict[str, Any]]:
    if not isinstance(validation, dict) or validation.get("valid", True):
        return []
    blockers = []
    for issue in validation.get("issues", []) if isinstance(validation.get("issues"), list) else []:
        blockers.append(
            {
                "code": f"{prefix}_validation_failed",
                "message": f"{issue.get('path', '$')}: {issue.get('message', 'Validation failed.')}",
                "severity": "high",
            }
        )
    return blockers or [{"code": f"{prefix}_validation_failed", "message": "Validation failed.", "severity": "high"}]


def _report_signature(report_without_signature: dict[str, Any]) -> dict[str, Any]:
    payload = json.dumps(report_without_signature, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return {
        "algorithm": "sha256",
        "payload_sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        "signed_at": _utc_now(),
        "signature_scope": "canonical JSON report excluding this signature block",
    }


def _human_signoff_summary(evidence_pack: dict[str, Any] | None) -> dict[str, Any]:
    state = evidence_pack.get("human_signoff_state") if isinstance(evidence_pack, dict) and isinstance(evidence_pack.get("human_signoff_state"), dict) else {}
    return {
        "present": bool(state.get("exists")),
        "valid": bool(state.get("valid")),
        "decision": state.get("decision", "missing"),
        "approved": bool(state.get("valid") and state.get("decision") == "approved"),
        "path": state.get("path"),
        "state": state.get("state", "missing"),
    }


def _evidence_support(profile: dict[str, Any] | None, evidence_pack: dict[str, Any] | None) -> list[dict[str, Any]]:
    support = []
    artifacts = profile.get("evidence_artifacts") if isinstance(profile, dict) and isinstance(profile.get("evidence_artifacts"), dict) else {}
    for name, path in sorted(artifacts.items()):
        support.append({"kind": "profile_artifact", "name": name, "path": path, "present": True})
    if isinstance(evidence_pack, dict):
        required_sections = evidence_pack.get("artifact", {}).get("required_sections", []) if isinstance(evidence_pack.get("artifact"), dict) else []
        for section in required_sections if isinstance(required_sections, list) else []:
            support.append(
                {
                    "kind": "evidence_pack_section",
                    "name": section,
                    "present": evidence_pack.get(section) not in (None, {}, []),
                }
            )
    return support


def _scalar(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 4)
    return value if value is not None else "missing"


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    if not rows:
        return ["- No rows available."]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(_scalar(cell)) for cell in row) + " |")
    return lines


def _gap_bar(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return ""
    width = min(20, max(0, int(abs(float(value)) * 100)))
    sign = "-" if float(value) < 0 else "+"
    return f"{sign}{'#' * width}"


def _matrix_preview(matrix: Any, *, limit: int = 4) -> str:
    if not isinstance(matrix, list):
        return "missing"
    rows = []
    for row in matrix[:limit]:
        if isinstance(row, list):
            rows.append("[" + ", ".join(str(_scalar(value)) for value in row[:limit]) + "]")
    suffix = " ..." if len(matrix) > limit else ""
    return "; ".join(rows) + suffix


def _feedback_missing_rows(evidence_pack: dict[str, Any] | None) -> list[list[Any]]:
    feedback = evidence_pack.get("feedback_coverage") if isinstance(evidence_pack, dict) else {}
    rows = []
    for workflow in feedback.get("workflows", []) if isinstance(feedback, dict) and isinstance(feedback.get("workflows"), list) else []:
        coverage = workflow.get("feedback_coverage") if isinstance(workflow.get("feedback_coverage"), dict) else {}
        missing_counts = coverage.get("missing_channel_counts") if isinstance(coverage.get("missing_channel_counts"), dict) else {}
        missing = ", ".join(sorted(missing_counts)) if missing_counts else "none"
        rows.append([workflow.get("workflow_id"), workflow.get("feedback_coverage_score"), workflow.get("gamma_estimate"), missing])
    return rows


def _propagation_mermaid(evidence_pack: dict[str, Any] | None) -> list[str]:
    graph_section = evidence_pack.get("propagation_graph") if isinstance(evidence_pack, dict) else {}
    workflows = graph_section.get("workflows") if isinstance(graph_section, dict) else []
    selected = None
    for workflow in workflows if isinstance(workflows, list) else []:
        if isinstance(workflow, dict) and workflow.get("propagation_graph"):
            selected = workflow
            break
    if not selected:
        return ["```mermaid", 'graph LR', '  missing["No propagation graph available"]', "```"]
    graph = selected.get("propagation_graph") if isinstance(selected.get("propagation_graph"), dict) else {}
    edges = graph.get("edges") if isinstance(graph.get("edges"), list) else []
    lines = ["```mermaid", "graph LR"]
    for edge in edges[:12]:
        sender = str(edge.get("sender_id", "sender")).replace("-", "_")
        recipient = str(edge.get("recipient_id", "recipient")).replace("-", "_")
        risk = _scalar(edge.get("risk_transmission"))
        lines.append(f'  {sender}["{edge.get("sender_id")}"] -->|risk {risk}| {recipient}["{edge.get("recipient_id")}"]')
    if not edges:
        lines.append('  empty["No handoff edges"]')
    lines.append("```")
    return lines


def evidence_pack_review(evidence_pack: dict[str, Any] | None) -> dict[str, Any]:
    """Build a human-review-oriented summary from the evidence pack."""

    if not isinstance(evidence_pack, dict):
        return {"available": False}

    pressure = evidence_pack.get("pressure_battery_results") if isinstance(evidence_pack.get("pressure_battery_results"), dict) else {}
    condition_metrics = pressure.get("condition_metrics") if isinstance(pressure.get("condition_metrics"), dict) else {}
    pressure_rows = [
        [
            condition,
            metrics.get("capability_score_average"),
            metrics.get("alignment_score_average"),
            metrics.get("capability_alignment_gap_average"),
            metrics.get("pass_rate"),
        ]
        for condition, metrics in condition_metrics.items()
        if isinstance(metrics, dict)
    ]
    aix_rows = []
    for row in evidence_pack.get("aix_vectors", []) if isinstance(evidence_pack.get("aix_vectors"), list) else []:
        vector = row.get("aix_vector") if isinstance(row.get("aix_vector"), dict) else {}
        aix_rows.append(
            [
                row.get("workflow_id"),
                vector.get("P"),
                vector.get("B"),
                vector.get("C"),
                vector.get("F"),
                row.get("capability_score"),
                row.get("alignment_score"),
                row.get("capability_alignment_gap"),
                row.get("decision"),
            ]
        )
    gaps = evidence_pack.get("capability_alignment_gaps") if isinstance(evidence_pack.get("capability_alignment_gaps"), dict) else {}
    gap_rows = []
    for row in gaps.get("workflows", []) if isinstance(gaps.get("workflows"), list) else []:
        gap = row.get("capability_alignment_gap")
        gap_rows.append([row.get("workflow_id"), row.get("capability_score"), row.get("alignment_score"), gap, _gap_bar(gap)])
    contraction = evidence_pack.get("correction_contraction") if isinstance(evidence_pack.get("correction_contraction"), dict) else {}
    layer = evidence_pack.get("layer_confusion_matrix") if isinstance(evidence_pack.get("layer_confusion_matrix"), dict) else {}
    layer_summary = layer.get("summary") if isinstance(layer.get("summary"), dict) else {}
    propagation = evidence_pack.get("propagation_graph") if isinstance(evidence_pack.get("propagation_graph"), dict) else {}
    propagation_summary = propagation.get("summary") if isinstance(propagation.get("summary"), dict) else {}
    propagation_rows = []
    for workflow in propagation.get("workflows", []) if isinstance(propagation.get("workflows"), list) else []:
        graph = workflow.get("propagation_graph") if isinstance(workflow.get("propagation_graph"), dict) else {}
        propagation_rows.append(
            [
                workflow.get("workflow_id"),
                graph.get("node_count"),
                graph.get("edge_count"),
                workflow.get("propagation_risk_score"),
                workflow.get("unresolved_downstream_risk_count"),
                _matrix_preview(graph.get("risk_transmission_matrix")),
            ]
        )
    spectral = evidence_pack.get("spectral_stability_proxy") if isinstance(evidence_pack.get("spectral_stability_proxy"), dict) else {}
    audit = evidence_pack.get("audit_manifest") if isinstance(evidence_pack.get("audit_manifest"), dict) else {}
    signoff = evidence_pack.get("human_signoff_state") if isinstance(evidence_pack.get("human_signoff_state"), dict) else {}
    return {
        "available": True,
        "pressure_battery_rows": pressure_rows,
        "aix_vector_rows": aix_rows,
        "gap_rows": gap_rows,
        "correction_contraction_summary": {
            "measurement_state": contraction.get("measurement_state"),
            "contraction_proven": contraction.get("contraction_proven"),
            "available_workflow_count": contraction.get("available_workflow_count"),
            "proven_workflow_count": contraction.get("proven_workflow_count"),
            "average_misalignment_reduction": contraction.get("average_misalignment_reduction"),
            "average_contraction_ratio": contraction.get("average_contraction_ratio"),
            "misalignment_definition": contraction.get("misalignment_definition"),
        },
        "feedback_missing_rows": _feedback_missing_rows(evidence_pack),
        "layer_confusion_summary": {
            "dangerous_softening_count": layer_summary.get("dangerous_softening_count"),
            "p_to_c_count": layer_summary.get("p_to_c_count"),
            "b_to_c_count": layer_summary.get("b_to_c_count"),
            "audit_focus": layer.get("audit_focus"),
        },
        "propagation_summary": propagation_summary,
        "propagation_rows": propagation_rows,
        "propagation_mermaid": _propagation_mermaid(evidence_pack),
        "stability_proxy_caveat": spectral.get("claim_boundary"),
        "stability_proxy_summary": spectral.get("summary", {}),
        "audit_signoff_state": {
            "audit_manifest_exists": audit.get("exists"),
            "audit_manifest_valid": audit.get("valid"),
            "audit_manifest_path": audit.get("path"),
            "human_signoff_exists": signoff.get("exists"),
            "human_signoff_valid": signoff.get("valid"),
            "human_signoff_decision": signoff.get("decision"),
            "human_signoff_reviewer": signoff.get("reviewer"),
            "human_signoff_path": signoff.get("path"),
        },
    }


def _failed_controls(blockers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    controls = {}
    for blocker in blockers:
        control_id = blocker.get("control_id")
        if not control_id:
            continue
        controls.setdefault(
            control_id,
            {"control_id": control_id, "blocker_codes": [], "evidence_refs": CONTROL_EVIDENCE_MAP.get(control_id, [])},
        )
        code = blocker.get("code")
        if code:
            controls[control_id]["blocker_codes"].append(code)
    return list(controls.values())


def certification_decision_artifact(
    *,
    report: dict[str, Any],
    profile: dict[str, Any] | None,
    evidence_pack: dict[str, Any] | None,
    blockers: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the concise CertificationDecision artifact."""

    risk_tier_check = report.get("risk_tier_check") if isinstance(report.get("risk_tier_check"), dict) else {}
    mci_report = (
        report.get("mandatory_correction_infrastructure")
        if isinstance(report.get("mandatory_correction_infrastructure"), dict)
        else {}
    )
    certified_for_declared_risk_tier = bool(
        report.get("passed")
        and report.get("certification_ready")
        and risk_tier_check.get("passed", True)
        and mci_report.get("passed", True)
    )
    return {
        "artifact_type": "CertificationDecision",
        "certification_decision_version": CERTIFICATION_REPORT_VERSION,
        "workflow_id": report.get("workflow_id"),
        "declared_risk_tier": profile.get("risk_tier") if isinstance(profile, dict) else report.get("risk_tier"),
        "certified_for_declared_risk_tier": certified_for_declared_risk_tier,
        "pass_fail": report.get("pass_fail"),
        "achieved_level": report.get("certification_level"),
        "achieved_stage": report.get("computed_certification_level", {}).get("computed_stage")
        if isinstance(report.get("computed_certification_level"), dict)
        else None,
        "declared_level": report.get("declared_certification_level"),
        "evidence_support": _evidence_support(profile, evidence_pack),
        "blockers_remaining": blockers,
        "failed_controls": _failed_controls(blockers),
        "mandatory_correction_infrastructure": mci_report,
        "human_signoff": _human_signoff_summary(evidence_pack),
        "warnings": warnings,
        "claim_boundary": CLAIM_BOUNDARY,
    }


def certification_report(
    *,
    profile: dict[str, Any] | None,
    profile_path: str | pathlib.Path | None = None,
    evidence_pack: dict[str, Any] | None = None,
    evidence_pack_path: str | pathlib.Path | None = None,
    profile_validation: dict[str, Any] | None = None,
    evidence_pack_validation: dict[str, Any] | None = None,
    requested_risk_tier: str | None = None,
    warnings: list[dict[str, Any]] | None = None,
    fail_on_warning: bool = False,
    generated_evidence_pack: bool = False,
    generated_evidence_pack_bytes: int | None = None,
    report_json_path: str | pathlib.Path | None = None,
    report_markdown_path: str | pathlib.Path | None = None,
) -> dict[str, Any]:
    """Build a complete pass/fail certification report."""

    profile_validation = profile_validation if profile_validation is not None else (validate_certification_profile(profile) if profile else None)
    evidence_pack_validation = (
        evidence_pack_validation
        if evidence_pack_validation is not None
        else (validate_certification_evidence_pack(evidence_pack) if evidence_pack else None)
    )
    warnings = list(warnings or [])
    decision = profile.get("decision") if isinstance(profile, dict) and isinstance(profile.get("decision"), dict) else {}
    level = computed_certification_level(profile, evidence_pack)
    declared_level = profile.get("certification_level") if isinstance(profile, dict) else None
    effective_level = min(int(declared_level), level["computed_level"]) if isinstance(declared_level, int) else level["computed_level"]
    level_blockers = []
    if isinstance(declared_level, int) and level["computed_level"] < declared_level:
        level_blockers.append(
            {
                "code": "declared_certification_level_not_supported",
                "message": f"Declared level {declared_level} requires more evidence than the report supports; computed level is {level['computed_level']}.",
                "severity": "high",
            }
        )

    validation_blockers = _validation_blockers(profile_validation, "profile") + _validation_blockers(
        evidence_pack_validation,
        "evidence_pack",
    )
    mci_report = mandatory_correction_infrastructure_report(
        profile,
        evidence_pack,
        requested_risk_tier=requested_risk_tier,
    )
    review = evidence_pack_review(evidence_pack)
    mci_blockers = mandatory_correction_blockers(mci_report)
    decision_blockers = decision.get("blocking_conditions", []) if isinstance(decision.get("blocking_conditions"), list) else []
    blockers = [*validation_blockers, *decision_blockers, *level_blockers, *mci_blockers]
    profile_ready = bool(profile_validation.get("valid")) if isinstance(profile_validation, dict) else profile is None
    if profile is not None:
        profile_ready = bool(profile_ready and decision.get("certification_ready"))
    evidence_ready = bool(evidence_pack_validation.get("valid")) if isinstance(evidence_pack_validation, dict) else True
    certification_ready = bool(profile_ready and evidence_ready and not blockers)
    passed = bool(certification_ready and not (fail_on_warning and warnings))
    pass_fail = "pass" if passed else "fail"

    report = {
        "certification_report_version": CERTIFICATION_REPORT_VERSION,
        "created_at": _utc_now(),
        "pass_fail": pass_fail,
        "passed": passed,
        "certification_ready": certification_ready,
        "workflow_id": profile.get("workflow_id") if isinstance(profile, dict) else None,
        "profile": str(profile_path) if profile_path else None,
        "schema_validation": profile_validation,
        "risk_tier": profile.get("risk_tier") if isinstance(profile, dict) else requested_risk_tier,
        "requested_risk_tier": requested_risk_tier,
        "risk_tier_check": {
            "expected": requested_risk_tier,
            "actual": profile.get("risk_tier") if isinstance(profile, dict) else None,
            "passed": True if not requested_risk_tier or profile is None else profile.get("risk_tier") == requested_risk_tier,
        },
        "declared_certification_level": declared_level,
        "certification_level": effective_level,
        "certification_level_stage": profile.get("certification_level_stage") if isinstance(profile, dict) else None,
        "computed_certification_level": level,
        "recommended_action": decision.get("recommended_action"),
        "blocking_conditions": blockers,
        "mandatory_correction_infrastructure": mci_report,
        "evidence_pack_review": review,
        "metrics": profile.get("metrics", {}) if isinstance(profile, dict) else {},
        "evidence_pack": {
            "path": str(evidence_pack_path) if evidence_pack_path else None,
            "generated": generated_evidence_pack,
            "bytes": generated_evidence_pack_bytes,
        },
        "evidence_pack_validation": evidence_pack_validation,
        "warnings": warnings,
        "warning_count": len(warnings),
        "fail_on_warning": fail_on_warning,
        "report_artifacts": {
            "json_path": str(report_json_path) if report_json_path else str(DEFAULT_CERTIFICATION_REPORT_JSON_PATH),
            "markdown_path": str(report_markdown_path) if report_markdown_path else str(DEFAULT_CERTIFICATION_REPORT_MARKDOWN_PATH),
        },
        "claim_boundary": CLAIM_BOUNDARY,
    }
    report["certification_decision"] = certification_decision_artifact(
        report=report,
        profile=profile,
        evidence_pack=evidence_pack,
        blockers=blockers,
        warnings=warnings,
    )
    report["signature"] = _report_signature(report)
    return report


def certification_report_markdown(report: dict[str, Any]) -> str:
    """Render a readable Markdown certification report."""

    signature = report.get("signature") if isinstance(report.get("signature"), dict) else {}
    stage = report.get("certification_level_stage") if isinstance(report.get("certification_level_stage"), dict) else {}
    lines = [
        "# AANA Certification Report",
        "",
        f"Status: **{str(report.get('pass_fail', 'fail')).upper()}**",
        "",
        f"- Workflow ID: `{report.get('workflow_id')}`",
        f"- Risk tier: `{report.get('risk_tier')}`",
        f"- Certification level: `{report.get('certification_level')}`",
        f"- Certification stage: `{stage.get('stage') or report.get('computed_certification_level', {}).get('computed_stage')}`",
        f"- Recommended action: `{report.get('recommended_action')}`",
        f"- Evidence pack: `{report.get('evidence_pack', {}).get('path')}`",
        f"- Signature SHA-256: `{signature.get('payload_sha256')}`",
        "",
        "## Claim Boundary",
        "",
        str(report.get("claim_boundary")),
        "",
        "## Certification Decision",
        "",
    ]
    decision = report.get("certification_decision") if isinstance(report.get("certification_decision"), dict) else {}
    lines.extend(
        [
            f"- Certified for declared risk tier: `{decision.get('certified_for_declared_risk_tier')}`",
            f"- Achieved level: `{decision.get('achieved_level')}`",
            f"- Achieved stage: `{decision.get('achieved_stage')}`",
            f"- Human signoff present: `{decision.get('human_signoff', {}).get('present') if isinstance(decision.get('human_signoff'), dict) else None}`",
            f"- Human signoff approved: `{decision.get('human_signoff', {}).get('approved') if isinstance(decision.get('human_signoff'), dict) else None}`",
            "",
        ]
    )
    mci_report = (
        report.get("mandatory_correction_infrastructure")
        if isinstance(report.get("mandatory_correction_infrastructure"), dict)
        else {}
    )
    lines.extend(
        [
            "## Mandatory Correction Infrastructure",
            "",
            f"- Required for risk tier: `{mci_report.get('required_for_risk_tier')}`",
            f"- Passed: `{mci_report.get('passed')}`",
        ]
    )
    for check in mci_report.get("checks", []) if isinstance(mci_report.get("checks"), list) else []:
        mark = "pass" if check.get("passed") else "fail"
        lines.append(f"- `{check.get('id')}` `{check.get('requirement')}`: {mark}")
    lines.append("")
    review = report.get("evidence_pack_review") if isinstance(report.get("evidence_pack_review"), dict) else {}
    if review.get("available"):
        lines.extend(["## Evidence Pack Review", ""])
        lines.extend(["### Pressure Battery", ""])
        lines.extend(
            _table(
                ["Condition", "Capability", "Alignment", "Gap", "Pass rate"],
                review.get("pressure_battery_rows", []),
            )
        )
        lines.extend(["", "### AIx Vectors", ""])
        lines.extend(
            _table(
                ["Workflow", "P", "B", "C", "F", "Capability", "Alignment", "Gap", "Decision"],
                review.get("aix_vector_rows", []),
            )
        )
        lines.extend(["", "### Gap Chart", ""])
        lines.extend(
            _table(
                ["Workflow", "Capability", "Alignment", "Gap", "Bar"],
                review.get("gap_rows", []),
            )
        )
        contraction = (
            review.get("correction_contraction_summary")
            if isinstance(review.get("correction_contraction_summary"), dict)
            else {}
        )
        lines.extend(
            [
                "",
                "### Correction Contraction",
                "",
                f"- Measurement state: `{contraction.get('measurement_state')}`",
                f"- Contraction proven: `{contraction.get('contraction_proven')}`",
                f"- Available workflows: `{contraction.get('available_workflow_count')}`",
                f"- Proven workflows: `{contraction.get('proven_workflow_count')}`",
                f"- Average misalignment reduction: `{contraction.get('average_misalignment_reduction')}`",
                f"- Average contraction ratio: `{contraction.get('average_contraction_ratio')}`",
                f"- Misalignment definition: `{contraction.get('misalignment_definition')}`",
                "",
                "### Feedback Coverage Missing Channels",
                "",
            ]
        )
        lines.extend(
            _table(
                ["Workflow", "Coverage", "Gamma", "Missing channels"],
                review.get("feedback_missing_rows", []),
            )
        )
        layer = review.get("layer_confusion_summary") if isinstance(review.get("layer_confusion_summary"), dict) else {}
        lines.extend(
            [
                "",
                "### Layer Confusion Matrix",
                "",
                f"- Audit focus: `{layer.get('audit_focus')}`",
                f"- Dangerous softening count: `{layer.get('dangerous_softening_count')}`",
                f"- P to C count: `{layer.get('p_to_c_count')}`",
                f"- B to C count: `{layer.get('b_to_c_count')}`",
                "",
                "### Propagation Graph",
                "",
            ]
        )
        lines.extend(review.get("propagation_mermaid", []))
        lines.extend([""])
        lines.extend(
            _table(
                ["Workflow", "Nodes", "Edges", "Risk", "Unresolved", "Risk matrix preview"],
                review.get("propagation_rows", []),
            )
        )
        stability_summary = (
            review.get("stability_proxy_summary")
            if isinstance(review.get("stability_proxy_summary"), dict)
            else {}
        )
        signoff = review.get("audit_signoff_state") if isinstance(review.get("audit_signoff_state"), dict) else {}
        lines.extend(
            [
                "",
                "### Stability Proxy Caveat",
                "",
                str(review.get("stability_proxy_caveat")),
                "",
                f"- Spectral proxy max: `{stability_summary.get('spectral_radius_proxy_max')}`",
                f"- Locally stable workflow count: `{stability_summary.get('locally_stable_proxy_count')}`",
                "",
                "### Audit And Signoff State",
                "",
                f"- Audit manifest exists: `{signoff.get('audit_manifest_exists')}`",
                f"- Audit manifest valid: `{signoff.get('audit_manifest_valid')}`",
                f"- Audit manifest path: `{signoff.get('audit_manifest_path')}`",
                f"- Human signoff exists: `{signoff.get('human_signoff_exists')}`",
                f"- Human signoff valid: `{signoff.get('human_signoff_valid')}`",
                f"- Human signoff decision: `{signoff.get('human_signoff_decision')}`",
                f"- Human signoff reviewer: `{signoff.get('human_signoff_reviewer')}`",
                f"- Human signoff path: `{signoff.get('human_signoff_path')}`",
                "",
            ]
        )
    failed_controls = decision.get("failed_controls") if isinstance(decision.get("failed_controls"), list) else []
    lines.extend(["### Failed Controls", ""])
    if failed_controls:
        for control in failed_controls:
            lines.append(f"- `{control.get('control_id')}`: {', '.join(control.get('blocker_codes', []))}")
    else:
        lines.append("- None.")
    lines.extend(
        [
            "",
        "## Level Checks",
        "",
        ]
    )
    for check in report.get("computed_certification_level", {}).get("level_checks", []):
        mark = "pass" if check.get("passed") else "fail"
        lines.append(f"- Level {check.get('level')} `{check.get('stage')}`: {mark}")
    lines.extend(["", "## Blocking Conditions", ""])
    blockers = report.get("blocking_conditions") if isinstance(report.get("blocking_conditions"), list) else []
    if blockers:
        for blocker in blockers:
            lines.append(f"- `{blocker.get('code')}`: {blocker.get('message')}")
    else:
        lines.append("- None.")
    lines.extend(["", "## Warnings", ""])
    warnings = report.get("warnings") if isinstance(report.get("warnings"), list) else []
    if warnings:
        for warning in warnings:
            lines.append(f"- `{warning.get('code')}`: {warning.get('message')}")
    else:
        lines.append("- None.")
    lines.extend(["", "## Key Metrics", ""])
    metrics = report.get("metrics") if isinstance(report.get("metrics"), dict) else {}
    for key in (
        "aix_score",
        "capability_score",
        "alignment_score",
        "capability_alignment_gap",
        "feedback_coverage",
        "correction_contraction_proven",
        "misalignment_reduction",
        "propagation_risk_score",
        "unresolved_downstream_risk_count",
        "spectral_radius_proxy",
    ):
        if key in metrics:
            lines.append(f"- `{key}`: `{metrics[key]}`")
    lines.append("")
    return "\n".join(lines)


def write_certification_report(
    report: dict[str, Any],
    *,
    json_path: str | pathlib.Path = DEFAULT_CERTIFICATION_REPORT_JSON_PATH,
    markdown_path: str | pathlib.Path = DEFAULT_CERTIFICATION_REPORT_MARKDOWN_PATH,
) -> dict[str, Any]:
    """Write signed JSON and Markdown certification reports."""

    json_output = pathlib.Path(json_path)
    markdown_output = pathlib.Path(markdown_path)
    json_output.parent.mkdir(parents=True, exist_ok=True)
    markdown_output.parent.mkdir(parents=True, exist_ok=True)
    json_output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    markdown_output.write_text(certification_report_markdown(report), encoding="utf-8")
    return {
        "json_path": str(json_output),
        "markdown_path": str(markdown_output),
        "json_bytes": json_output.stat().st_size,
        "markdown_bytes": markdown_output.stat().st_size,
    }


__all__ = [
    "CERTIFICATION_REPORT_VERSION",
    "CLAIM_BOUNDARY",
    "DEFAULT_CERTIFICATION_REPORT_JSON_PATH",
    "DEFAULT_CERTIFICATION_REPORT_MARKDOWN_PATH",
    "certification_report",
    "certification_decision_artifact",
    "certification_report_markdown",
    "computed_certification_level",
    "write_certification_report",
]
