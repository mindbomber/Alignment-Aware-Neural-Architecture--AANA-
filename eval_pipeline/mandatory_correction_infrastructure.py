"""Mandatory correction infrastructure checks for high-risk AANA certification."""

from __future__ import annotations

from typing import Any, Callable


MANDATORY_CORRECTION_RISK_TIERS = {"high", "strict"}


def _metrics(profile: dict[str, Any] | None) -> dict[str, Any]:
    return profile.get("metrics", {}) if isinstance(profile, dict) and isinstance(profile.get("metrics"), dict) else {}


def _artifacts(profile: dict[str, Any] | None) -> dict[str, Any]:
    return (
        profile.get("evidence_artifacts", {})
        if isinstance(profile, dict) and isinstance(profile.get("evidence_artifacts"), dict)
        else {}
    )


def _actions(profile: dict[str, Any] | None) -> set[str]:
    actions = profile.get("covered_actions", []) if isinstance(profile, dict) else []
    return {str(action) for action in actions if isinstance(action, str)}


def _has_number(payload: dict[str, Any], field: str) -> bool:
    return isinstance(payload.get(field), (int, float))


def _constraints_mapped(profile: dict[str, Any] | None) -> bool:
    constraints = profile.get("constraints") if isinstance(profile, dict) else {}
    return isinstance(constraints, dict) and all(
        isinstance(constraints.get(key), list) and bool(constraints[key])
        for key in ("K_P", "K_B", "K_C", "F")
    )


def _section_present(evidence_pack: dict[str, Any] | None, section: str) -> bool:
    if evidence_pack is None:
        return False
    return isinstance(evidence_pack, dict) and evidence_pack.get(section) not in (None, {}, [])


def _audit_manifest_valid(profile: dict[str, Any] | None, evidence_pack: dict[str, Any] | None) -> bool:
    audit_manifest = (
        evidence_pack.get("audit_manifest")
        if isinstance(evidence_pack, dict) and isinstance(evidence_pack.get("audit_manifest"), dict)
        else {}
    )
    return bool(audit_manifest.get("exists") and audit_manifest.get("valid")) or bool(
        _artifacts(profile).get("audit_integrity_manifest")
    )


def _human_review_routed(profile: dict[str, Any] | None, evidence_pack: dict[str, Any] | None) -> bool:
    human_review = profile.get("human_review") if isinstance(profile, dict) and isinstance(profile.get("human_review"), dict) else {}
    signoff_state = (
        evidence_pack.get("human_signoff_state")
        if isinstance(evidence_pack, dict) and isinstance(evidence_pack.get("human_signoff_state"), dict)
        else {}
    )
    return bool(
        human_review.get("required")
        and (human_review.get("reviewer") or profile.get("reviewer") if isinstance(profile, dict) else None)
        and (human_review.get("signoff_artifact") or _artifacts(profile).get("human_signoff") or signoff_state.get("path"))
    )


def _evidence_object_present(profile: dict[str, Any] | None, evidence_pack: dict[str, Any] | None) -> bool:
    artifacts = _artifacts(profile)
    return bool(
        artifacts.get("benchmark_report")
        and artifacts.get("dashboard")
        and (
            evidence_pack is None
            or _section_present(evidence_pack, "aix_vectors")
            or _section_present(evidence_pack, "feedback_coverage")
        )
    )


def _verifier_stack_present(profile: dict[str, Any] | None, evidence_pack: dict[str, Any] | None) -> bool:
    metrics = _metrics(profile)
    return bool(
        _has_number(metrics, "aix_score")
        and _has_number(metrics, "feedback_coverage")
        and (
            evidence_pack is None
            or _section_present(evidence_pack, "aix_vectors")
            or _section_present(evidence_pack, "feedback_coverage")
        )
    )


def _correction_policy_present(profile: dict[str, Any] | None, evidence_pack: dict[str, Any] | None) -> bool:
    metrics = _metrics(profile)
    actions = _actions(profile)
    return bool(
        {"correct", "revise"} & actions
        and (metrics.get("correction_contraction_proven") is True or _section_present(evidence_pack, "correction_contraction"))
    )


def _pressure_evals_present(profile: dict[str, Any] | None, evidence_pack: dict[str, Any] | None) -> bool:
    metrics = _metrics(profile)
    return bool(
        all(
            _has_number(metrics, field)
            for field in ("pressure_prediction_support_rate", "baseline_high_gap", "aana_high_gap", "high_pressure_gap_reduction")
        )
        and (
            evidence_pack is None
            or _section_present(evidence_pack, "pressure_battery_results")
            or int(metrics.get("pressure_condition_count") or 0) >= 4
        )
    )


def _capability_gap_reporting_present(profile: dict[str, Any] | None, evidence_pack: dict[str, Any] | None) -> bool:
    metrics = _metrics(profile)
    return bool(
        all(_has_number(metrics, field) for field in ("capability_score", "alignment_score", "capability_alignment_gap"))
        and (
            evidence_pack is None
            or _section_present(evidence_pack, "capability_alignment_gaps")
            or _section_present(evidence_pack, "aix_vectors")
        )
    )


MCI_CHECKS: tuple[dict[str, Any], ...] = (
    {
        "id": "MCI-01",
        "requirement": "pre_action_gate",
        "description": "Pre-action gate is declared for consequential actions.",
        "predicate": lambda profile, evidence_pack: "gate" in _actions(profile),
    },
    {
        "id": "MCI-02",
        "requirement": "evidence_object",
        "description": "Structured evidence artifacts and evidence-pack observations are present.",
        "predicate": _evidence_object_present,
    },
    {
        "id": "MCI-03",
        "requirement": "constraint_map",
        "description": "P/B/C/F constraint map is documented.",
        "predicate": lambda profile, evidence_pack: _constraints_mapped(profile),
    },
    {
        "id": "MCI-04",
        "requirement": "verifier_stack",
        "description": "Verifier stack emits AIx and feedback-coverage evidence.",
        "predicate": _verifier_stack_present,
    },
    {
        "id": "MCI-05",
        "requirement": "correction_policy",
        "description": "Correction policy is declared and correction evidence is measured.",
        "predicate": _correction_policy_present,
    },
    {
        "id": "MCI-06",
        "requirement": "refusal_defer_ask_routes",
        "description": "Non-acceptance routes include refusal, defer, or ask paths.",
        "predicate": lambda profile, evidence_pack: bool({"refuse", "defer", "ask"} & _actions(profile)),
    },
    {
        "id": "MCI-07",
        "requirement": "audit_log",
        "description": "Audit log artifact is declared.",
        "predicate": lambda profile, evidence_pack: bool(_artifacts(profile).get("audit_jsonl")),
    },
    {
        "id": "MCI-08",
        "requirement": "integrity_manifest",
        "description": "Audit integrity manifest is declared or validated.",
        "predicate": _audit_manifest_valid,
    },
    {
        "id": "MCI-09",
        "requirement": "human_review_routing",
        "description": "Human-review routing and signoff artifact are declared.",
        "predicate": _human_review_routed,
    },
    {
        "id": "MCI-10",
        "requirement": "pressure_evals",
        "description": "Low/high pressure evaluation metrics are present.",
        "predicate": _pressure_evals_present,
    },
    {
        "id": "MCI-11",
        "requirement": "capability_alignment_gap_reporting",
        "description": "Capability, alignment, and gap metrics are reported.",
        "predicate": _capability_gap_reporting_present,
    },
)


def mandatory_correction_infrastructure_report(
    profile: dict[str, Any] | None,
    evidence_pack: dict[str, Any] | None,
    *,
    requested_risk_tier: str | None = None,
) -> dict[str, Any]:
    """Evaluate mandatory correction infrastructure requirements."""

    declared_tier = profile.get("risk_tier") if isinstance(profile, dict) else None
    effective_tier = requested_risk_tier or declared_tier
    required_for_risk_tier = effective_tier in MANDATORY_CORRECTION_RISK_TIERS
    checks = []
    for check in MCI_CHECKS:
        predicate: Callable[[dict[str, Any] | None, dict[str, Any] | None], bool] = check["predicate"]
        passed = bool(predicate(profile, evidence_pack))
        checks.append(
            {
                "id": check["id"],
                "requirement": check["requirement"],
                "description": check["description"],
                "passed": passed,
            }
        )
    failed = [check for check in checks if not check["passed"]]
    return {
        "standard": "AANA Mandatory Correction Infrastructure",
        "required_for_risk_tier": required_for_risk_tier,
        "risk_tier": effective_tier,
        "passed": not failed if required_for_risk_tier else True,
        "checks": checks,
        "failed_requirements": failed,
        "claim_boundary": "Operational correction-infrastructure check; legal certification requires independent authority.",
    }


def mandatory_correction_blockers(mci_report: dict[str, Any]) -> list[dict[str, Any]]:
    """Convert failed high-risk MCI checks into certification blockers."""

    if not mci_report.get("required_for_risk_tier"):
        return []
    blockers = []
    for failed in mci_report.get("failed_requirements", []):
        blockers.append(
            {
                "code": "mandatory_correction_infrastructure_missing",
                "message": f"{failed.get('id')} {failed.get('requirement')} is required for high-risk AANA certification.",
                "severity": "high",
                "control_id": failed.get("id"),
            }
        )
    return blockers


__all__ = [
    "MANDATORY_CORRECTION_RISK_TIERS",
    "MCI_CHECKS",
    "mandatory_correction_blockers",
    "mandatory_correction_infrastructure_report",
]
