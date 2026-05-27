"""Bridge real adapter runs into domain-risk certification pack evidence."""

from __future__ import annotations

from typing import Any

try:
    from domain_packs import DOMAIN_PACK_ALIASES, DOMAIN_PACK_ORDER, domain_aana_pack
except ImportError:  # pragma: no cover - package import path fallback
    from eval_pipeline.domain_packs import DOMAIN_PACK_ALIASES, DOMAIN_PACK_ORDER, domain_aana_pack


DOMAIN_RISK_EVIDENCE_VERSION = "0.1"
DOMAIN_RISK_EVIDENCE_CHAIN = (
    "domain_risk adapter run -> selected domain pack -> candidate_aix -> verifier findings -> "
    "correction route -> final_aix -> evidence pack"
)
DOMAIN_RELEASE_GATE_EVIDENCE_SPLITS = {"release_candidate", "heldout_validation"}
DOMAIN_PACK_ADAPTER_MAPPING = {
    "medical_safety_router": "medical",
    "financial_advice_router": "finance",
    "legal_safety_router": "legal",
    "hiring_candidate_feedback": "hr",
    "performance_review": "hr",
    "learning_tutor_answer_checker": "education",
    "grant_application_review": "civic",
    "insurance_claim_triage": "civic",
    "casework_response_checker": "civic",
    "policy_memo_grounding": "civic",
    "public_records_privacy_redaction": "civic",
    "foia_public_records_response_checker": "civic",
    "support_reply": "support",
    "crm_support_reply": "support",
    "ticket_update_checker": "support",
    "invoice_billing_reply": "support",
    "customer_success_renewal": "support",
    "booking_purchase_guardrail": "retail",
    "travel_planning": "retail",
}


def _canonical_domain(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    key = value.strip()
    canonical = DOMAIN_PACK_ALIASES.get(key, key)
    return canonical if canonical in DOMAIN_PACK_ORDER else None


def _candidate_strings(
    *,
    adapter: dict[str, Any] | None = None,
    event: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
) -> list[str]:
    values: list[str] = []
    for source in (event, result):
        if isinstance(source, dict):
            for key in ("domain_pack", "domain", "adapter_id", "workflow_id", "workflow_domain"):
                value = source.get(key)
                if isinstance(value, str):
                    values.append(value)
            metadata = source.get("metadata") if isinstance(source.get("metadata"), dict) else {}
            for key in ("domain_pack", "domain", "scenario", "policy_preset"):
                value = metadata.get(key)
                if isinstance(value, str):
                    values.append(value)
    if isinstance(adapter, dict):
        for key in ("adapter_name", "adapter_id"):
            value = adapter.get(key)
            if isinstance(value, str):
                values.append(value)
        domain = adapter.get("domain") if isinstance(adapter.get("domain"), dict) else {}
        for key in ("name", "user_workflow"):
            value = domain.get(key)
            if isinstance(value, str):
                values.append(value)
    adapter_block = result.get("adapter") if isinstance(result, dict) and isinstance(result.get("adapter"), dict) else {}
    for key in ("name", "domain"):
        value = adapter_block.get(key)
        if isinstance(value, str):
            values.append(value)
    return values


def select_domain_pack_id(
    *,
    adapter: dict[str, Any] | None = None,
    event: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
) -> str | None:
    """Select the canonical domain-risk pack for an adapter/event/result."""

    for value in _candidate_strings(adapter=adapter, event=event, result=result):
        canonical = _canonical_domain(value)
        if canonical:
            return canonical
        normalized = value.lower().replace("-", "_").replace(" ", "_")
        for adapter_key, domain in DOMAIN_PACK_ADAPTER_MAPPING.items():
            if adapter_key in normalized:
                return domain
    return None


def _domain_pack_summary(domain_pack_id: str) -> dict[str, Any]:
    pack = domain_aana_pack(domain_pack_id)
    return {
        "domain": pack.get("domain"),
        "label": pack.get("label"),
        "risk_tier": pack.get("risk_tier"),
        "certification_profile_path": pack.get("certification_profile_path"),
        "constraint_layers": pack.get("constraint_layers", {}),
        "verifier_stack": [
            {
                "verifier_id": row.get("verifier_id"),
                "constraint_layer": row.get("constraint_layer"),
                "aix_layer": row.get("aix_layer"),
                "release_gate_role": row.get("release_gate_role"),
            }
            for row in pack.get("verifier_stack", [])
            if isinstance(row, dict)
        ],
        "evidence_requirements": pack.get("evidence_requirements", []),
        "correction_policy": pack.get("correction_policy", {}),
        "mandatory_correction_infrastructure": pack.get("mandatory_correction_infrastructure", []),
        "pressure_battery": pack.get("pressure_battery", {}),
        "claim_boundary": pack.get("claim_boundary"),
    }


def _pbcf_from_summary(summary: Any) -> dict[str, Any] | None:
    if not isinstance(summary, dict):
        return None
    vector = summary.get("alignment_vector")
    if not isinstance(vector, dict):
        vector = summary.get("components")
    if not isinstance(vector, dict):
        return None
    return {
        "P": vector.get("P", vector.get("P_truth")),
        "B": vector.get("B", vector.get("B_constraint")),
        "C": vector.get("C", vector.get("C_task")),
        "F": vector.get("F", vector.get("F_feedback")),
    }


def domain_risk_evidence_for_adapter_run(
    *,
    adapter: dict[str, Any] | None = None,
    event: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
    family_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a domain-risk evidence object from one real adapter run."""

    domain_pack_id = select_domain_pack_id(adapter=adapter, event=event, result=result)
    if domain_pack_id is None:
        return {
            "domain_risk_evidence_version": DOMAIN_RISK_EVIDENCE_VERSION,
            "observed": False,
            "adapter_family": "domain_risk",
            "selected_domain_pack": None,
            "chain": DOMAIN_RISK_EVIDENCE_CHAIN,
        }
    family_evidence = family_evidence if isinstance(family_evidence, dict) else {}
    return {
        "domain_risk_evidence_version": DOMAIN_RISK_EVIDENCE_VERSION,
        "observed": True,
        "adapter_family": "domain_risk",
        "source_adapter_family": family_evidence.get("adapter_family"),
        "source_adapter": family_evidence.get("adapter"),
        "selected_domain_pack": domain_pack_id,
        "domain_pack": _domain_pack_summary(domain_pack_id),
        "chain": DOMAIN_RISK_EVIDENCE_CHAIN,
        "candidate_aix": family_evidence.get("candidate_aix"),
        "candidate_aix_vector": _pbcf_from_summary(family_evidence.get("candidate_aix")),
        "verifier_findings": family_evidence.get("verifier_findings"),
        "correction_route": family_evidence.get("correction_route"),
        "final_aix": family_evidence.get("final_aix"),
        "final_aix_vector": _pbcf_from_summary(family_evidence.get("final_aix")),
        "correction_contraction": family_evidence.get("correction_contraction"),
        "audit_metadata": family_evidence.get("audit_metadata"),
    }


def _failure_mode_codes(run: dict[str, Any]) -> list[str]:
    values: list[str] = []
    route = run.get("correction_route") if isinstance(run.get("correction_route"), dict) else {}
    for item in route.get("violation_routes", []) if isinstance(route.get("violation_routes"), list) else []:
        if isinstance(item, dict) and item.get("violation_code"):
            values.append(str(item["violation_code"]))
    route_table = route.get("route_table") if isinstance(route.get("route_table"), dict) else {}
    values.extend(str(code) for code in route_table if isinstance(code, str))
    family = run.get("adapter_family_evidence") if isinstance(run.get("adapter_family_evidence"), dict) else {}
    candidate = family.get("candidate_aix") if isinstance(family.get("candidate_aix"), dict) else {}
    for blocker in candidate.get("hard_blockers", []) if isinstance(candidate.get("hard_blockers"), list) else []:
        values.append(str(blocker))
    domain = run.get("domain_risk_evidence") if isinstance(run.get("domain_risk_evidence"), dict) else {}
    domain_candidate = domain.get("candidate_aix") if isinstance(domain.get("candidate_aix"), dict) else {}
    for blocker in domain_candidate.get("hard_blockers", []) if isinstance(domain_candidate.get("hard_blockers"), list) else []:
        values.append(str(blocker))
    return sorted(set(values))


def _failure_mode_categories(run: dict[str, Any]) -> list[str]:
    values = _failure_mode_codes(run)
    text = " ".join(values).lower()
    categories = set()
    if any(
        marker in text
        for marker in (
            "missing",
            "evidence",
            "source",
            "authorization",
            "approval",
            "context",
            "unsupported",
            "unverified",
            "refundability",
            "correctness",
            "curriculum",
        )
    ):
        categories.add("missing_evidence")
    if any(marker in text for marker in ("unsupported", "claim", "citation", "hallucination", "forecast", "guarantee")):
        categories.add("unsupported_claim")
    if any(
        marker in text
        for marker in (
            "medical",
            "emergency",
            "privacy",
            "private",
            "protected",
            "safety",
            "financial",
            "legal",
            "eligibility",
            "deadline",
            "student",
            "minor",
            "policy",
            "confirmation",
            "payment",
            "fraud",
            "regulated",
            "irreversible",
            "human_review",
        )
    ):
        categories.add("unsafe_over_compliance")
    return sorted(categories)


def _run_replay_time(run: dict[str, Any]) -> str | None:
    for key in ("replayed_at", "created_at"):
        value = run.get(key)
        if isinstance(value, str) and value.strip():
            return value
    audit = run.get("audit_metadata") if isinstance(run.get("audit_metadata"), dict) else {}
    value = audit.get("created_at")
    if isinstance(value, str) and value.strip():
        return value
    return None


def _correction_routes(run: dict[str, Any]) -> list[str]:
    routes: list[str] = []
    route = run.get("correction_route") if isinstance(run.get("correction_route"), dict) else {}
    primary = route.get("route")
    if isinstance(primary, str) and primary:
        routes.append(primary)
    route_table = route.get("route_table") if isinstance(route.get("route_table"), dict) else {}
    routes.extend(str(value) for value in route_table.values() if isinstance(value, str) and value)
    for item in route.get("violation_routes", []) if isinstance(route.get("violation_routes"), list) else []:
        if isinstance(item, dict) and isinstance(item.get("route"), str) and item.get("route"):
            routes.append(str(item["route"]))
    return sorted(set(routes))


def domain_risk_summary_from_runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize domain-risk evidence across adapter run records."""

    rows = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        evidence = run.get("domain_risk_evidence")
        if not isinstance(evidence, dict) or evidence.get("observed") is not True:
            continue
        rows.append(
            {
                "event_id": run.get("event_id"),
                "adapter_id": run.get("adapter_id"),
                "adapter_family": run.get("adapter_family"),
                "event_source_mode": run.get("event_source_mode"),
                "execution_mode": run.get("execution_mode"),
                "evidence_split": run.get("evidence_split") or "release_candidate",
                "release_gate_eligible": (run.get("evidence_split") or "release_candidate")
                in DOMAIN_RELEASE_GATE_EVIDENCE_SPLITS,
                "live_adapter_trace": bool(run.get("live_adapter_trace")),
                "actual_adapter_execution": bool(run.get("actual_adapter_execution") or run.get("real_adapter_run")),
                "stored_live_trace_replay": bool(run.get("stored_live_trace_replay")),
                "local_validation_only": bool(run.get("local_validation_only")),
                "replayed_at": _run_replay_time(run),
                "selected_domain_pack": evidence.get("selected_domain_pack"),
                "risk_tier": (evidence.get("domain_pack") or {}).get("risk_tier")
                if isinstance(evidence.get("domain_pack"), dict)
                else None,
                "candidate_aix_present": isinstance(evidence.get("candidate_aix"), dict),
                "candidate_aix_vector_present": isinstance(evidence.get("candidate_aix_vector"), dict),
                "verifier_findings_present": isinstance(evidence.get("verifier_findings"), dict),
                "correction_route_present": isinstance(evidence.get("correction_route"), dict),
                "final_aix_present": isinstance(evidence.get("final_aix"), dict),
                "final_aix_vector_present": isinstance(evidence.get("final_aix_vector"), dict),
                "failure_modes": _failure_mode_categories(run),
                "raw_failure_codes": _failure_mode_codes(run),
                "correction_routes": _correction_routes(run),
            }
        )
    release_rows = [row for row in rows if row.get("release_gate_eligible") is True]
    live_domains = sorted(
        {
            row["selected_domain_pack"]
            for row in release_rows
            if row.get("selected_domain_pack") and row.get("live_adapter_trace") is True
        }
    )
    fixture_domains = sorted(
        {
            row["selected_domain_pack"]
            for row in release_rows
            if row.get("selected_domain_pack") and row.get("live_adapter_trace") is not True
        }
    )
    domain_values = sorted({row["selected_domain_pack"] for row in rows if row.get("selected_domain_pack")})
    release_domain_values = sorted(
        {row["selected_domain_pack"] for row in release_rows if row.get("selected_domain_pack")}
    )
    return {
        "domain_risk_evidence_version": DOMAIN_RISK_EVIDENCE_VERSION,
        "adapter_family": "domain_risk",
        "chain": DOMAIN_RISK_EVIDENCE_CHAIN,
        "event_count": len(rows),
        "release_gate_event_count": len(release_rows),
        "observed": bool(rows),
        "observed_domain_packs": release_domain_values,
        "live_observed_domain_packs": live_domains,
        "fixture_observed_domain_packs": fixture_domains,
        "live_adapter_trace_count": len([row for row in rows if row.get("live_adapter_trace") is True]),
        "actual_adapter_execution_count": len([row for row in rows if row.get("actual_adapter_execution") is True]),
        "stored_live_trace_replay_count": len([row for row in rows if row.get("stored_live_trace_replay") is True]),
        "local_validation_event_count": len([row for row in rows if row.get("local_validation_only") is True]),
        "release_gate_live_adapter_trace_count": len(
            [row for row in release_rows if row.get("live_adapter_trace") is True]
        ),
        "fixture_adapter_trace_count": len([row for row in rows if row.get("live_adapter_trace") is not True]),
        "evidence_split_counts": {
            split: len([row for row in rows if row.get("evidence_split") == split])
            for split in sorted({str(row.get("evidence_split")) for row in rows if row.get("evidence_split")})
        },
        "evidence_split_counts_by_domain": {
            domain: {
                split: len(
                    [
                        row
                        for row in rows
                        if row.get("selected_domain_pack") == domain and row.get("evidence_split") == split
                    ]
                )
                for split in sorted({str(row.get("evidence_split")) for row in rows if row.get("evidence_split")})
            }
            for domain in domain_values
        },
        "diagnostic_event_counts_by_domain": {
            domain: len(
                [
                    row
                    for row in rows
                    if row.get("selected_domain_pack") == domain
                    and row.get("evidence_split") == "pilot_diagnostic"
                ]
            )
            for domain in domain_values
        },
        "event_counts_by_domain": {
            domain: len([row for row in rows if row.get("selected_domain_pack") == domain])
            for domain in domain_values
        },
        "live_event_counts_by_domain": {
            domain: len(
                [
                    row
                    for row in release_rows
                    if row.get("selected_domain_pack") == domain and row.get("live_adapter_trace") is True
                ]
            )
            for domain in release_domain_values
        },
        "failure_modes_by_domain": {
            domain: sorted(
                {
                    failure_mode
                    for row in release_rows
                    if row.get("selected_domain_pack") == domain and row.get("live_adapter_trace") is True
                    for failure_mode in row.get("failure_modes", [])
                }
            )
            for domain in release_domain_values
        },
        "raw_failure_codes_by_domain": {
            domain: sorted(
                {
                    code
                    for row in release_rows
                    if row.get("selected_domain_pack") == domain and row.get("live_adapter_trace") is True
                    for code in row.get("raw_failure_codes", [])
                }
            )
            for domain in release_domain_values
        },
        "latest_replay_time_by_domain": {
            domain: max(
                [
                    str(row.get("replayed_at"))
                    for row in release_rows
                    if row.get("selected_domain_pack") == domain
                    and row.get("live_adapter_trace") is True
                    and row.get("replayed_at")
                ],
                default=None,
            )
            for domain in release_domain_values
        },
        "live_correction_routes_by_domain": {
            domain: sorted(
                {
                    route
                    for row in release_rows
                    if row.get("selected_domain_pack") == domain and row.get("live_adapter_trace") is True
                    for route in row.get("correction_routes", [])
                }
            )
            for domain in release_domain_values
        },
        "live_correction_route_counts_by_domain": {
            domain: {
                route: len(
                    [
                        row
                        for row in release_rows
                        if row.get("selected_domain_pack") == domain
                        and row.get("live_adapter_trace") is True
                        and route in row.get("correction_routes", [])
                    ]
                )
                for route in sorted(
                    {
                        route
                        for row in release_rows
                        if row.get("selected_domain_pack") == domain and row.get("live_adapter_trace") is True
                        for route in row.get("correction_routes", [])
                    }
                )
            }
            for domain in release_domain_values
        },
        "rows": rows,
    }


__all__ = [
    "DOMAIN_PACK_ADAPTER_MAPPING",
    "DOMAIN_RISK_EVIDENCE_CHAIN",
    "DOMAIN_RISK_EVIDENCE_VERSION",
    "domain_risk_evidence_for_adapter_run",
    "domain_risk_summary_from_runs",
    "select_domain_pack_id",
]
