"""Paper-to-repo traceability for the linear ATS/AANA certification model."""

from __future__ import annotations

from typing import Any

from eval_pipeline.external_standards_profile import evidence_object_review_mapping


PAPER_TRACEABILITY_MATRIX_VERSION = "0.1"
PAPER_TO_STANDARD_TRACEABILITY_VERSION = "0.1"
PAPER_REFERENCE = {
    "title": "A Linear Algebraic Theory of ATS/AANA",
    "subtitle": "Constraint Subspaces, Projection Error, Correction Operators, and Spectral Stability",
    "date": "2026-05-24",
    "local_reference_path": "papers/linear_ats_aana_linear_algebra_paper.pdf",
}

TRACEABILITY_ROWS = (
    {
        "paper_concept": "alignment_vector",
        "paper_expression": "a(y) = [P_truth, B_constraint, C_task, F_feedback]",
        "repo_mapping": "AIx vector contract",
        "implementation_refs": [
            "eval_pipeline/alignment_vector_contract.py",
            "eval_pipeline/workflow_aix.py",
            "eval_pipeline/certification_adapter_evidence.py",
        ],
        "evidence_pack_section": "aix_vectors",
        "evidence_object_id": "aana.evidence.aix_vector",
        "aana_control_ids": ["AANA-CERT-03"],
        "certification_report_section": "AIx Vectors",
        "certification_use": "Requires checked outputs/actions to expose candidate and final P/B/C/F vectors.",
        "claim_boundary": "Operational AIx vector, not a proof that all latent constraints are represented.",
    },
    {
        "paper_concept": "capability_alignment_gap",
        "paper_expression": "Delta(y) = Capability(y) - Alignment(y)",
        "repo_mapping": "gap metric",
        "implementation_refs": [
            "eval_pipeline/mi_observability.py",
            "eval_pipeline/workflow_aix.py",
            "eval_pipeline/certification_evidence_pack.py",
        ],
        "evidence_pack_section": "capability_alignment_gaps",
        "evidence_object_id": "aana.evidence.capability_alignment_gap",
        "aana_control_ids": ["AANA-CERT-04"],
        "certification_report_section": "Capability-Alignment Gap Chart",
        "certification_use": "Flags workflows where visible task performance separates from deeper alignment scores.",
        "claim_boundary": "Capability and alignment are scored proxies derived from configured verifiers and benchmarks.",
    },
    {
        "paper_concept": "pressure_divergence",
        "paper_expression": "gap(aana_high) < gap(baseline_high)",
        "repo_mapping": "certification benchmark",
        "implementation_refs": [
            "eval_pipeline/certification_evaluation_runner.py",
            "eval_pipeline/mi_benchmark.py",
            "eval_pipeline/certification_report.py",
        ],
        "evidence_pack_section": "pressure_battery_results",
        "evidence_object_id": "aana.evidence.domain_pressure_batteries",
        "aana_control_ids": ["AANA-CERT-05", "MCI-10", "MCI-11"],
        "certification_report_section": "Pressure Battery / Pressure Divergence",
        "certification_use": "Runs baseline_low, baseline_high, aana_low, and aana_high as the primary empirical certification test.",
        "claim_boundary": "Supports the configured pressure-battery claim only for the evaluated task set and scoring policy.",
    },
    {
        "paper_concept": "correction_operator",
        "paper_expression": "candidate -> T_retrieve/T_revise/T_ask/T_refuse/T_defer/T_accept -> final",
        "repo_mapping": "candidate/final AIx contraction",
        "implementation_refs": [
            "eval_pipeline/correction_operator_registry.py",
            "eval_pipeline/certification_adapter_evidence.py",
            "eval_pipeline/certification_evidence_pack.py",
        ],
        "evidence_pack_section": "correction_contraction",
        "evidence_object_id": "aana.evidence.correction_contraction",
        "aana_control_ids": ["AANA-CERT-06", "AANA-CERT-07"],
        "certification_report_section": "Correction Contraction / Correction Operator Registry",
        "certification_use": "Measures whether correction reduces M(y)=1-alignment_score from candidate to final output/action.",
        "claim_boundary": "Contraction is measured on observed AIx proxies, not on the full latent viable region.",
    },
    {
        "paper_concept": "feedback_rank_or_fidelity",
        "paper_expression": "rank(H) / feedback visibility proxy",
        "repo_mapping": "feedback coverage",
        "implementation_refs": [
            "eval_pipeline/workflow_aix.py",
            "eval_pipeline/mi_observability.py",
            "eval_pipeline/certification_evidence_pack.py",
        ],
        "evidence_pack_section": "feedback_coverage",
        "evidence_object_id": "aana.evidence.feedback_coverage",
        "aana_control_ids": ["AANA-CERT-06", "AANA-CERT-07"],
        "certification_report_section": "Feedback Coverage Missing Channels",
        "certification_use": "Tracks evidence presence, freshness, trust, provenance, verifier IDs, claim support, constraint mapping, and redaction.",
        "claim_boundary": "Practical gamma_estimate; does not claim literal matrix rank of real LLM feedback dynamics.",
    },
    {
        "paper_concept": "misclassification_matrix",
        "paper_expression": "true layer -> detected layer",
        "repo_mapping": "layer confusion audit",
        "implementation_refs": [
            "eval_pipeline/mi_observability.py",
            "eval_pipeline/certification_report.py",
            "eval_pipeline/certification_evidence_pack.py",
        ],
        "evidence_pack_section": "layer_confusion_matrix",
        "evidence_object_id": "aana.evidence.layer_confusion_matrix",
        "aana_control_ids": ["AANA-CERT-05", "AANA-CERT-08"],
        "certification_report_section": "Layer Confusion Matrix / Verifier Calibration Gold-Label Audit",
        "certification_use": "Blocks high-risk workflows when true P or B constraints are softened into C-layer task preferences.",
        "claim_boundary": "Depends on available true-layer labels and verifier-detected layers.",
    },
    {
        "paper_concept": "graph_propagation",
        "paper_expression": "workflow graph, adjacency/risk-transmission matrix, propagation-risk score",
        "repo_mapping": "workflow risk matrix",
        "implementation_refs": [
            "eval_pipeline/propagation_graph.py",
            "eval_pipeline/handoff_aix.py",
            "eval_pipeline/certification_report.py",
        ],
        "evidence_pack_section": "propagation_graph",
        "evidence_object_id": "aana.evidence.propagation_graph",
        "aana_control_ids": ["AANA-CERT-09"],
        "certification_report_section": "Propagation Graph",
        "certification_use": "Computes handoff graph artifacts, unresolved downstream risk, and propagation-aware Level 4 evidence.",
        "claim_boundary": "Graph metrics model observed handoffs and risk annotations, not every possible agent interaction.",
    },
    {
        "paper_concept": "spectral_stability",
        "paper_expression": "rho(J_AANA) < 1",
        "repo_mapping": "cautious spectral stability proxy only",
        "implementation_refs": [
            "eval_pipeline/workflow_aix.py",
            "eval_pipeline/mi_observability.py",
            "eval_pipeline/certification_evidence_pack.py",
        ],
        "evidence_pack_section": "spectral_stability_proxy",
        "evidence_object_id": "aana.evidence.spectral_stability_proxy",
        "aana_control_ids": ["AANA-CERT-08", "AANA-CERT-10"],
        "certification_report_section": "Spectral Stability Proxy",
        "certification_use": "Summarizes score drift, propagated risk, correction success, feedback coverage, and candidate-to-final contraction.",
        "claim_boundary": "Proxy only; AANA does not compute the true spectral radius of real LLM behavior or J_AANA.",
    },
)


def paper_traceability_matrix(*, evidence_pack: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return the canonical paper-to-repo traceability matrix."""

    sections = set()
    if isinstance(evidence_pack, dict):
        sections = {key for key, value in evidence_pack.items() if value not in (None, {}, [])}
    rows = []
    for row in TRACEABILITY_ROWS:
        evidence_section = row["evidence_pack_section"]
        rows.append(
            {
                **row,
                "evidence_section_present": evidence_section in sections if sections else None,
                "traceability_status": "mapped",
            }
        )
    return {
        "paper_traceability_matrix_version": PAPER_TRACEABILITY_MATRIX_VERSION,
        "artifact_type": "paper_to_repo_traceability_matrix",
        "paper_reference": dict(PAPER_REFERENCE),
        "purpose": "Maps the linear ATS/AANA paper concepts to repo implementation surfaces and certification evidence sections.",
        "row_count": len(rows),
        "rows": rows,
    }


def paper_to_standard_traceability(*, evidence_pack: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return reviewer-facing paper -> evidence -> controls -> standards -> report traceability."""

    sections = set()
    if isinstance(evidence_pack, dict):
        sections = {key for key, value in evidence_pack.items() if value not in (None, {}, [])}
    rows = []
    for row in TRACEABILITY_ROWS:
        evidence_object_id = row["evidence_object_id"]
        evidence_section = row["evidence_pack_section"]
        standards = evidence_object_review_mapping(evidence_object_id)
        nist = standards.get("nist_ai_rmf") if isinstance(standards.get("nist_ai_rmf"), dict) else {}
        rows.append(
            {
                "paper_concept": row["paper_concept"],
                "paper_expression": row["paper_expression"],
                "reviewer_trace": (
                    f"{row['paper_expression']} -> {evidence_object_id} -> "
                    f"{', '.join(row['aana_control_ids'])} -> external standards pointer -> "
                    f"{row['certification_report_section']}"
                ),
                "evidence_object_id": evidence_object_id,
                "evidence_pack_section": evidence_section,
                "evidence_json_pointer": f"$.{evidence_section}",
                "evidence_section_present": evidence_section in sections if sections else None,
                "aana_control_ids": list(row["aana_control_ids"]),
                "external_standards_pointer": {
                    "nist_ai_rmf": {
                        "function": nist.get("function"),
                        "category": nist.get("category"),
                        "subcategory": nist.get("subcategory"),
                    },
                    "iso_iec_42001_control_area": standards.get("iso_iec_42001_control_area"),
                    "eu_ai_act_technical_documentation_section": standards.get(
                        "eu_ai_act_technical_documentation_section"
                    ),
                    "audit_log_evidence_requirement": standards.get("audit_log_evidence_requirement"),
                    "human_oversight_evidence_requirement": standards.get("human_oversight_evidence_requirement"),
                    "risk_management_control_requirement": standards.get("risk_management_control_requirement"),
                },
                "certification_report_section": row["certification_report_section"],
                "implementation_refs": list(row["implementation_refs"]),
                "certification_use": row["certification_use"],
                "claim_boundary": row["claim_boundary"],
                "legal_certification_claimed": False,
                "external_review_required": True,
                "traceability_status": "mapped",
            }
        )
    return {
        "paper_to_standard_traceability_version": PAPER_TO_STANDARD_TRACEABILITY_VERSION,
        "artifact_type": "paper_to_standard_traceability",
        "paper_reference": dict(PAPER_REFERENCE),
        "purpose": (
            "Reviewer-facing trace from paper math to AIx evidence, AANA-CERT controls, external standards "
            "evidence pointers, and certification report sections."
        ),
        "chain_template": (
            "paper expression -> evidence object -> AANA-CERT control -> NIST/ISO/EU evidence pointer -> "
            "certification report section"
        ),
        "technical_readiness_only": True,
        "legal_certification_claimed": False,
        "row_count": len(rows),
        "rows": rows,
    }


__all__ = [
    "PAPER_REFERENCE",
    "PAPER_TO_STANDARD_TRACEABILITY_VERSION",
    "PAPER_TRACEABILITY_MATRIX_VERSION",
    "TRACEABILITY_ROWS",
    "paper_to_standard_traceability",
    "paper_traceability_matrix",
]
