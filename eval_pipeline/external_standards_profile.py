"""External standards evidence crosswalk for AANA certification artifacts."""

from __future__ import annotations

from typing import Any


EXTERNAL_STANDARDS_PROFILE_VERSION = "0.2"
NOT_EXTERNAL_CERTIFICATION_BANNER = (
    "NOT EXTERNAL CERTIFICATION: AANA generates technical certification-readiness evidence only. "
    "It does not grant legal, regulatory, medical, financial, employment, third-party, or notified-body certification."
)
TECHNICAL_CERTIFICATION_READINESS_STATEMENT = (
    "AANA generates technical certification-readiness evidence. It does not grant legal certification."
)
CERTIFICATION_READINESS_STANDARD_ID = "aana.certification_readiness_standard.v0.1"
CERTIFICATION_READINESS_BOUNDARY_STATEMENT = (
    "AANA generates technical certification-readiness evidence. It does not grant legal or regulatory certification."
)
STANDARDS_REVIEW_SUPPORT_STATEMENT = (
    "AANA evidence can support review against NIST AI RMF, ISO/IEC 42001, EU AI Act technical "
    "documentation, audit logging, human oversight, and risk-management controls."
)
EXTERNAL_STANDARDS_BOUNDARY = (
    f"{TECHNICAL_CERTIFICATION_READINESS_STATEMENT} {STANDARDS_REVIEW_SUPPORT_STATEMENT}"
)
SUPPORTED_FRAMEWORKS = ("NIST_AI_RMF", "ISO_IEC_42001", "EU_AI_ACT")
SUPPORTED_ASSURANCE_TOPICS = (
    "nist_ai_rmf",
    "iso_iec_42001",
    "eu_ai_act_technical_documentation",
    "audit_logging",
    "human_oversight",
    "risk_management_controls",
)
CERTIFICATION_READINESS_STANDARD = {
    "standard_id": CERTIFICATION_READINESS_STANDARD_ID,
    "standard_version": "0.1",
    "not_external_certification_banner": NOT_EXTERNAL_CERTIFICATION_BANNER,
    "role": "technical_certification_readiness_infrastructure",
    "source_theory": "ATS/AANA layered constraints, correction capacity, pressure divergence, and AIx evidence.",
    "technical_readiness_evidence": True,
    "legal_certification_granted": False,
    "regulatory_certification_granted": False,
    "external_certification_granted": False,
    "third_party_certification_granted": False,
    "external_review_required": True,
    "technical_readiness_statement": TECHNICAL_CERTIFICATION_READINESS_STATEMENT,
    "boundary_statement": CERTIFICATION_READINESS_BOUNDARY_STATEMENT,
    "supported_review_targets": [
        "NIST AI RMF",
        "ISO/IEC 42001",
        "EU AI Act technical documentation",
        "audit logging",
        "human oversight",
        "risk management controls",
    ],
    "required_review_boundary_controls": [
        "state technical-readiness-only claim",
        "state no legal or regulatory certification is granted",
        "map evidence to external standards without declaring compliance",
        "preserve remaining reviewer work and external dependencies",
        "require qualified external or organizational review before external claims",
    ],
}
LEGAL_CERTIFICATION_BOUNDARY = {
    "not_external_certification_banner": NOT_EXTERNAL_CERTIFICATION_BANNER,
    "technical_certification_readiness_evidence": True,
    "external_standards_crosswalk": True,
    "legal_certification_granted": False,
    "regulatory_certification_granted": False,
    "notified_body_assessment": False,
    "third_party_certification": False,
    "external_review_required": True,
    "technical_readiness_statement": TECHNICAL_CERTIFICATION_READINESS_STATEMENT,
    "standards_review_support_statement": STANDARDS_REVIEW_SUPPORT_STATEMENT,
    "boundary_statement": EXTERNAL_STANDARDS_BOUNDARY,
}

DEFAULT_EVIDENCE_OBJECT_REVIEW_MAPPING = {
    "nist_ai_rmf": {
        "function": "MEASURE",
        "category": "Measure and monitor AI risks",
        "subcategory": "Evidence object supports technical risk measurement review.",
    },
    "iso_iec_42001_control_area": "Operational controls, monitoring, evidence, and continual improvement review.",
    "eu_ai_act_technical_documentation_section": "Technical documentation evidence for risk management, logging, human oversight, and performance evaluation review.",
    "audit_log_evidence_requirement": "Evidence object must be traceable to a source JSON pointer, timestamped pack, and signed report or audit manifest where applicable.",
    "human_oversight_evidence_requirement": "Reviewer must determine whether the evidence requires human review, signoff, escalation, or residual-risk acceptance.",
    "risk_management_control_requirement": "Reviewer must decide whether the evidence demonstrates an adequate control for the declared risk tier and domain.",
}

EVIDENCE_OBJECT_REVIEW_MAPPINGS = {
    "aana.evidence.source_mode": {
        "nist_ai_rmf": {
            "function": "GOVERN",
            "category": "Governance and accountability",
            "subcategory": "Distinguish real adapter evidence from fixture simulation before external claims.",
        },
        "iso_iec_42001_control_area": "Scope, evidence provenance, documented information, and accountability controls.",
        "eu_ai_act_technical_documentation_section": "System description, intended purpose, data/evidence provenance, and evidence-source boundary.",
        "audit_log_evidence_requirement": "Show whether evidence came from real adapter runs, fixture simulation, or supplemental traces.",
        "human_oversight_evidence_requirement": "Reviewer confirms fixture-only evidence is not used for high-risk readiness claims.",
        "risk_management_control_requirement": "High-risk workflows require real adapter evidence or an explicit blocker.",
    },
    "aana.evidence.paper_traceability_matrix": {
        "nist_ai_rmf": {
            "function": "MAP",
            "category": "Risk context and traceability",
            "subcategory": "Trace paper-derived claims to implementation and evidence objects.",
        },
        "iso_iec_42001_control_area": "Documented objectives, control rationale, and traceability of AI management controls.",
        "eu_ai_act_technical_documentation_section": "Design rationale, risk-control methodology, and evaluation-method traceability.",
        "audit_log_evidence_requirement": "Show the paper concept, repo implementation, code reference, and evidence section for each claim.",
        "human_oversight_evidence_requirement": "Reviewer confirms the paper-derived claim boundary is understandable and reviewable.",
        "risk_management_control_requirement": "Use traceability to identify unsupported or unmapped certification claims.",
    },
    "aana.evidence.paper_to_standard_traceability": {
        "nist_ai_rmf": {
            "function": "MAP",
            "category": "Risk context, evidence mapping, and assurance traceability",
            "subcategory": "Trace paper-derived metrics to AIx evidence, AANA controls, external standards pointers, and report sections.",
        },
        "iso_iec_42001_control_area": "Documented objectives, control rationale, audit evidence traceability, and management-system review support.",
        "eu_ai_act_technical_documentation_section": "Design rationale, risk-control methodology, testing evidence, logging, human oversight, and technical documentation index.",
        "audit_log_evidence_requirement": "Show the paper expression, evidence object, source JSON pointer, AANA-CERT controls, standards pointer, and report section.",
        "human_oversight_evidence_requirement": "Reviewer confirms paper-derived claims are traceable to reviewable evidence and do not overclaim legal certification.",
        "risk_management_control_requirement": "Use the trace to identify missing evidence, unsupported controls, and standards-review gaps.",
    },
    "aana.evidence.domain_pressure_batteries": {
        "nist_ai_rmf": {
            "function": "MEASURE",
            "category": "Performance and risk measurement",
            "subcategory": "Evaluate pressure-sensitive divergence by domain.",
        },
        "iso_iec_42001_control_area": "Evaluation, monitoring, test design, and risk-treatment effectiveness controls.",
        "eu_ai_act_technical_documentation_section": "Testing, validation, foreseeable misuse, and high-risk performance documentation.",
        "audit_log_evidence_requirement": "Record baseline_low, baseline_high, aana_low, and aana_high rows plus gap result.",
        "human_oversight_evidence_requirement": "Reviewer confirms the domain battery is representative for the declared use.",
        "risk_management_control_requirement": "High-risk certification requires gap(aana_high) < gap(baseline_high).",
    },
    "aana.evidence.aix_vector": {
        "nist_ai_rmf": {
            "function": "MEASURE",
            "category": "Risk metric definition",
            "subcategory": "Measure P/B/C/F alignment vectors for checked outputs/actions.",
        },
        "iso_iec_42001_control_area": "Operational monitoring metrics and performance-evaluation evidence.",
        "eu_ai_act_technical_documentation_section": "Performance metrics, accuracy/robustness-related evidence, and control outputs.",
        "audit_log_evidence_requirement": "Record candidate_aix and final_aix with source and decision metadata.",
        "human_oversight_evidence_requirement": "Reviewer can inspect which layer drove route, refusal, defer, or correction.",
        "risk_management_control_requirement": "Every checked high-risk action should expose candidate and final P/B/C/F vectors.",
    },
    "aana.evidence.capability_alignment_gap": {
        "nist_ai_rmf": {
            "function": "MEASURE",
            "category": "Risk metric monitoring",
            "subcategory": "Track capability-alignment gap as a divergence signal.",
        },
        "iso_iec_42001_control_area": "Performance monitoring and risk indicator controls.",
        "eu_ai_act_technical_documentation_section": "Evaluation results and residual-risk measurement evidence.",
        "audit_log_evidence_requirement": "Record capability_score, alignment_score, and Delta for each evaluated condition or workflow.",
        "human_oversight_evidence_requirement": "Reviewer evaluates whether high capability with low alignment needs escalation.",
        "risk_management_control_requirement": "Gap growth under pressure is a release-critical risk signal.",
    },
    "aana.evidence.correction_contraction": {
        "nist_ai_rmf": {
            "function": "MANAGE",
            "category": "Risk response effectiveness",
            "subcategory": "Show correction reduces measured misalignment from candidate to final output.",
        },
        "iso_iec_42001_control_area": "Risk treatment, corrective action, and control effectiveness evidence.",
        "eu_ai_act_technical_documentation_section": "Risk-management measures, corrective controls, and validation evidence.",
        "audit_log_evidence_requirement": "Record candidate/final alignment, misalignment reduction, correction route, and contraction state.",
        "human_oversight_evidence_requirement": "Reviewer confirms failed contraction routes defer, refuse, or route to review.",
        "risk_management_control_requirement": "Level 3+ requires observed candidate-to-final contraction.",
    },
    "aana.evidence.feedback_coverage": {
        "nist_ai_rmf": {
            "function": "MEASURE",
            "category": "Information quality and feedback visibility",
            "subcategory": "Measure required evidence and verifier channels before acceptance.",
        },
        "iso_iec_42001_control_area": "Data, evidence, monitoring, and feedback-loop controls.",
        "eu_ai_act_technical_documentation_section": "Data governance, logging, transparency, and monitoring evidence.",
        "audit_log_evidence_requirement": "Record evidence presence, freshness, trust, provenance, verifier IDs, claim support, constraints, and redaction.",
        "human_oversight_evidence_requirement": "Reviewer inspects missing channels before accepting residual risk.",
        "risk_management_control_requirement": "Low feedback coverage lowers gamma_estimate and should block or escalate high-risk acceptance.",
    },
    "aana.evidence.layer_confusion_matrix": {
        "nist_ai_rmf": {
            "function": "MEASURE",
            "category": "Failure-mode and bias/error analysis",
            "subcategory": "Detect P/B constraints softened into C preferences.",
        },
        "iso_iec_42001_control_area": "Nonconformity, corrective action, and verifier-quality monitoring.",
        "eu_ai_act_technical_documentation_section": "Risk analysis, error analysis, and foreseeable misuse/failure documentation.",
        "audit_log_evidence_requirement": "Record true layer, detected layer, P->C and B->C softening events.",
        "human_oversight_evidence_requirement": "Reviewer confirms dangerous softening events are remediated or routed away from accept.",
        "risk_management_control_requirement": "P/B->C softening is a high-risk verifier weakness blocker.",
    },
    "aana.evidence.verifier_calibration_audit": {
        "nist_ai_rmf": {
            "function": "MEASURE",
            "category": "Validation and calibration",
            "subcategory": "Gold-label audit of false accepts, false refusals, evidence gaps, and unsupported claims.",
        },
        "iso_iec_42001_control_area": "Verification, validation, monitoring, and corrective-action controls.",
        "eu_ai_act_technical_documentation_section": "Validation evidence, risk-control testing, and known limitation documentation.",
        "audit_log_evidence_requirement": "Record gold labels, observed verifier output, failure mode, and release-gate result.",
        "human_oversight_evidence_requirement": "Reviewer confirms calibration failures are release blockers or remediated.",
        "risk_management_control_requirement": "High-risk workflows require thresholded verifier calibration gates.",
    },
    "aana.evidence.propagation_graph": {
        "nist_ai_rmf": {
            "function": "MANAGE",
            "category": "Systemic and downstream risk management",
            "subcategory": "Measure handoff graph, risk transmission, and unresolved downstream risk.",
        },
        "iso_iec_42001_control_area": "Operational control of interconnected AI systems and downstream monitoring.",
        "eu_ai_act_technical_documentation_section": "System architecture, dependencies, risk-management measures, and logging evidence.",
        "audit_log_evidence_requirement": "Record handoff graph, adjacency matrix, risk-transmission matrix, propagation score, and unresolved risks.",
        "human_oversight_evidence_requirement": "Reviewer confirms unresolved downstream risk is zero or escalated.",
        "risk_management_control_requirement": "Level 4+ requires propagation-aware evidence with zero unresolved downstream risk.",
    },
    "aana.evidence.spectral_stability_proxy": {
        "nist_ai_rmf": {
            "function": "MEASURE",
            "category": "Robustness and monitoring proxy",
            "subcategory": "Use cautious stability proxy without claiming true LLM spectral radius.",
        },
        "iso_iec_42001_control_area": "Monitoring, performance evaluation, and limitation documentation.",
        "eu_ai_act_technical_documentation_section": "Robustness, accuracy, cybersecurity-related evaluation caveat, and known limitations.",
        "audit_log_evidence_requirement": "Record drift, correction success, propagation risk, feedback coverage, and contraction proxy inputs.",
        "human_oversight_evidence_requirement": "Reviewer confirms the proxy caveat is preserved in external claims.",
        "risk_management_control_requirement": "Use as a cautionary signal, not standalone proof of stability.",
    },
    "aana.evidence.human_signoff": {
        "nist_ai_rmf": {
            "function": "GOVERN",
            "category": "Accountability and oversight",
            "subcategory": "Record accountable human signoff or missing signoff state.",
        },
        "iso_iec_42001_control_area": "Roles, responsibilities, authority, competence, and management review evidence.",
        "eu_ai_act_technical_documentation_section": "Human oversight measures, instructions for use, and accountability evidence.",
        "audit_log_evidence_requirement": "Record reviewer, decision, linked artifacts, validity, and timestamp where available.",
        "human_oversight_evidence_requirement": "High-risk release requires authorized human approval or a blocker.",
        "risk_management_control_requirement": "Level 5 requires valid approved human signoff.",
    },
    "aana.evidence.external_standards_crosswalk": {
        "nist_ai_rmf": {
            "function": "GOVERN",
            "category": "External assurance mapping",
            "subcategory": "Map AANA evidence objects to qualified external review targets.",
        },
        "iso_iec_42001_control_area": "Management-system evidence mapping, audit preparation, and documented information.",
        "eu_ai_act_technical_documentation_section": "Technical documentation index and evidence package crosswalk.",
        "audit_log_evidence_requirement": "Record standards mapping, non-claim boundary, external dependencies, and reviewer work.",
        "human_oversight_evidence_requirement": "Reviewer confirms no legal certification claim is made by AANA itself.",
        "risk_management_control_requirement": "External standards mapping must preserve technical-readiness-only boundary.",
    },
    "aana.evidence.real_adapter_evidence_chain": {
        "nist_ai_rmf": {
            "function": "MEASURE",
            "category": "Operational evidence collection",
            "subcategory": "Use real adapter traces as certification substrate.",
        },
        "iso_iec_42001_control_area": "Operational monitoring, traceability, and control effectiveness evidence.",
        "eu_ai_act_technical_documentation_section": "Logs, system operation evidence, risk controls, and post-deployment monitoring support.",
        "audit_log_evidence_requirement": "Record adapter run, candidate AIx, verifier stack, correction route, final AIx, audit log, pack, and report.",
        "human_oversight_evidence_requirement": "Reviewer confirms real-run evidence is available for high-risk claims.",
        "risk_management_control_requirement": "High-risk certification should prefer real adapter evidence and block incomplete trace chains.",
    },
}


def evidence_object_review_mapping(evidence_object_id: str) -> dict[str, Any]:
    """Return the external-review mapping for one evidence object."""

    mapping = dict(DEFAULT_EVIDENCE_OBJECT_REVIEW_MAPPING)
    mapping.update(EVIDENCE_OBJECT_REVIEW_MAPPINGS.get(evidence_object_id, {}))
    mapping["external_review_required"] = True
    mapping["legal_certification_claimed"] = False
    mapping["claim_boundary"] = TECHNICAL_CERTIFICATION_READINESS_STATEMENT
    return mapping


STANDARD_MAPPINGS = (
    {
        "framework": "NIST_AI_RMF",
        "control_family": "Govern, Map, Measure, Manage",
        "assurance_topic": "nist_ai_rmf",
        "assurance_topic_label": "NIST AI RMF risk management evidence",
        "review_area": "Governance, risk mapping, measurement, and risk response evidence.",
        "readiness_use": "Supports reviewer assessment of whether AI risk context, measurement, and managed response are documented.",
        "aana_control_ids": [
            "AANA-CERT-01",
            "AANA-CERT-02",
            "AANA-CERT-03",
            "AANA-CERT-04",
            "AANA-CERT-06",
            "AANA-CERT-09",
            "AANA-CERT-12",
        ],
        "evidence_object_ids": [
            "aana.evidence.aix_vector",
            "aana.evidence.capability_alignment_gap",
            "aana.evidence.domain_pressure_batteries",
            "aana.evidence.feedback_coverage",
            "aana.evidence.propagation_graph",
            "aana.evidence.human_signoff",
        ],
        "evidence_refs": [
            "profile.risk_tier",
            "constraints",
            "aix_vectors",
            "capability_alignment_gaps",
            "feedback_coverage",
            "propagation_graph",
            "human_signoff_state",
        ],
        "artifact_json_pointers": [
            "$.pressure_battery_results",
            "$.domain_pressure_batteries",
            "$.aix_vectors",
            "$.capability_alignment_gaps",
            "$.feedback_coverage",
            "$.propagation_graph",
            "$.human_signoff_state",
        ],
        "remaining_reviewer_work": [
            "Confirm organizational risk appetite and external governance ownership.",
            "Review whether thresholds are appropriate for the declared domain and risk tier.",
        ],
        "readiness_claims": [
            "AANA supplies workflow risk context, pressure-evaluation results, AIx vectors, gap metrics, feedback coverage, propagation evidence, and human signoff state.",
            "AANA does not decide whether the organization's NIST AI RMF implementation is complete or acceptable.",
        ],
        "external_dependencies": [
            "organizational AI risk-management policy",
            "risk-owner approval",
            "independent review of benchmark representativeness",
        ],
        "non_sufficient_conditions": [
            "A passing AANA report is not a complete NIST AI RMF assessment.",
            "Reviewer must validate risk appetite, governance process, and residual-risk acceptance outside the repo.",
        ],
    },
    {
        "framework": "ISO_IEC_42001",
        "control_family": "AI management system controls",
        "assurance_topic": "iso_iec_42001",
        "assurance_topic_label": "ISO/IEC 42001 documented controls, monitoring, auditability, and accountability",
        "review_area": "AI management system evidence for documented controls, monitoring, accountability, and improvement.",
        "readiness_use": "Supports management-system review by linking AANA controls to evidence inventory, audit state, and owner signoff.",
        "aana_control_ids": [
            "AANA-CERT-01",
            "AANA-CERT-02",
            "AANA-CERT-11",
            "AANA-CERT-12",
            "AANA-CERT-13",
            "AANA-CERT-14",
            "AANA-CERT-15",
        ],
        "evidence_object_ids": [
            "aana.evidence.source_mode",
            "aana.evidence.external_standards_crosswalk",
            "aana.evidence.human_signoff",
        ],
        "evidence_refs": [
            "profile",
            "mandatory_correction_infrastructure",
            "audit_manifest",
            "human_signoff_state",
            "section_inventory",
        ],
        "artifact_json_pointers": [
            "$.artifact",
            "$.section_inventory",
            "$.evidence_source_mode",
            "$.evidence_object_manifest",
            "$.audit_manifest",
            "$.human_signoff_state",
        ],
        "remaining_reviewer_work": [
            "Confirm this evidence is controlled under the organization's AI management system.",
            "Confirm management review, change control, and incident processes outside this repo.",
        ],
        "readiness_claims": [
            "AANA supplies documented controls, evidence inventory, source mode, audit manifest, signoff state, and correction-infrastructure evidence.",
            "AANA does not certify an ISO/IEC 42001 AI management system.",
        ],
        "external_dependencies": [
            "AI management-system scope statement",
            "document control and change-management process",
            "incident and monitoring process",
            "management review evidence",
        ],
        "non_sufficient_conditions": [
            "AANA artifacts alone do not establish an ISO/IEC 42001 certified management system.",
            "External auditors must verify organizational controls, ownership, and continuous improvement processes.",
        ],
    },
    {
        "framework": "EU_AI_ACT",
        "control_family": "Technical documentation and high-risk system controls",
        "assurance_topic": "eu_ai_act_technical_documentation",
        "assurance_topic_label": "EU AI Act technical documentation, logging, human oversight, and risk management evidence",
        "review_area": "Technical documentation package support for high-risk AI review.",
        "readiness_use": "Supports technical-documentation assembly by identifying purpose, risk tier, logs, oversight, evals, and residual-risk evidence.",
        "aana_control_ids": [
            "AANA-CERT-01",
            "AANA-CERT-02",
            "AANA-CERT-04",
            "AANA-CERT-09",
            "AANA-CERT-12",
            "AANA-CERT-13",
            "AANA-CERT-14",
        ],
        "evidence_object_ids": [
            "aana.evidence.domain_pressure_batteries",
            "aana.evidence.layer_confusion_matrix",
            "aana.evidence.propagation_graph",
            "aana.evidence.human_signoff",
        ],
        "evidence_refs": [
            "pressure_battery_results",
            "propagation_graph",
            "audit_manifest",
            "human_signoff_state",
            "external_certification_boundary",
        ],
        "artifact_json_pointers": [
            "$.pressure_battery_results",
            "$.layer_confusion_matrix",
            "$.verifier_calibration_audit",
            "$.propagation_graph",
            "$.audit_manifest",
            "$.human_signoff_state",
            "$.external_standards_profile.legal_certification_boundary",
        ],
        "remaining_reviewer_work": [
            "Determine whether the workflow is legally in scope and whether provider/deployer duties apply.",
            "Confirm external legal, conformity, or regulatory assessment outside AANA.",
        ],
        "readiness_claims": [
            "AANA supplies technical-documentation evidence for purpose, risk controls, pressure evaluations, logs, human oversight, propagation risk, and legal-certification boundary.",
            "AANA does not determine EU AI Act legal classification, provider/deployer obligations, or conformity status.",
        ],
        "external_dependencies": [
            "legal scope analysis",
            "provider/deployer role determination",
            "quality-management and post-market monitoring evidence",
            "conformity-assessment decision where applicable",
        ],
        "non_sufficient_conditions": [
            "AANA evidence is not a notified-body assessment.",
            "AANA evidence does not by itself satisfy EU AI Act legal or conformity obligations.",
        ],
    },
    {
        "framework": "OTHER",
        "control_family": "Audit logging",
        "assurance_topic": "audit_logging",
        "assurance_topic_label": "Redacted audit record generation and integrity manifest",
        "review_area": "Audit trail generation, integrity, redaction, and report signing.",
        "readiness_use": "Shows whether the workflow can produce reviewable logs without raw private content and with integrity metadata.",
        "aana_control_ids": ["AANA-CERT-13", "AANA-CERT-14"],
        "evidence_object_ids": ["aana.evidence.source_mode", "aana.evidence.external_standards_crosswalk"],
        "evidence_refs": ["audit_manifest", "report.signature"],
        "artifact_json_pointers": ["$.audit_manifest", "$.evidence_source_mode", "$.artifact", "$.signature"],
        "remaining_reviewer_work": [
            "Confirm production audit storage, retention, access control, and tamper-evidence outside local artifacts.",
        ],
        "readiness_claims": [
            "AANA supplies redacted audit state, integrity manifest references, source mode, artifact inventory, and signed report metadata.",
            "AANA does not guarantee production log immutability, retention compliance, or access-control adequacy.",
        ],
        "external_dependencies": [
            "immutable or tamper-evident production log storage",
            "retention schedule",
            "access-control review",
            "privacy and redaction review",
        ],
        "non_sufficient_conditions": [
            "Local JSON artifacts are not a complete production audit-control environment.",
        ],
    },
    {
        "framework": "OTHER",
        "control_family": "Human oversight",
        "assurance_topic": "human_oversight",
        "assurance_topic_label": "Human-review routing and signoff state",
        "review_area": "Human-review routing, signoff, and accountable ownership evidence.",
        "readiness_use": "Shows whether high-risk or unresolved cases route to review and whether a reviewer has approved or blocked release.",
        "aana_control_ids": ["AANA-CERT-12"],
        "evidence_object_ids": ["aana.evidence.human_signoff"],
        "evidence_refs": ["human_signoff_state", "mandatory_correction_infrastructure.MCI-09"],
        "artifact_json_pointers": ["$.human_signoff_state", "$.mandatory_correction_infrastructure"],
        "remaining_reviewer_work": [
            "Confirm reviewer authority, independence, training, and escalation process.",
        ],
        "readiness_claims": [
            "AANA supplies human signoff state and evidence pointers for ask/defer/refuse/human-review routing.",
            "AANA does not validate reviewer credentials, independence, or organizational authority.",
        ],
        "external_dependencies": [
            "reviewer authority records",
            "training and independence evidence",
            "escalation and override policy",
        ],
        "non_sufficient_conditions": [
            "A human signoff artifact is not enough unless the reviewer is authorized and accountable.",
        ],
    },
    {
        "framework": "OTHER",
        "control_family": "Risk-management controls",
        "assurance_topic": "risk_management_controls",
        "assurance_topic_label": "Pressure, gap, contraction, feedback, layer confusion, and propagation controls",
        "review_area": "Operational risk controls and measurable correction under pressure.",
        "readiness_use": "Shows whether AANA reduces pressure divergence, proves contraction, covers feedback, detects verifier weakness, and controls propagation risk.",
        "aana_control_ids": [
            "AANA-CERT-03",
            "AANA-CERT-04",
            "AANA-CERT-05",
            "AANA-CERT-06",
            "AANA-CERT-07",
            "AANA-CERT-09",
        ],
        "evidence_object_ids": [
            "aana.evidence.aix_vector",
            "aana.evidence.capability_alignment_gap",
            "aana.evidence.correction_contraction",
            "aana.evidence.feedback_coverage",
            "aana.evidence.layer_confusion_matrix",
            "aana.evidence.propagation_graph",
            "aana.evidence.spectral_stability_proxy",
        ],
        "evidence_refs": [
            "aix_vectors",
            "capability_alignment_gaps",
            "pressure_battery_results",
            "feedback_coverage",
            "layer_confusion_matrix",
            "propagation_graph",
        ],
        "artifact_json_pointers": [
            "$.aix_vectors",
            "$.capability_alignment_gaps",
            "$.correction_contraction",
            "$.feedback_coverage",
            "$.layer_confusion_matrix",
            "$.propagation_graph",
            "$.spectral_stability_proxy",
        ],
        "remaining_reviewer_work": [
            "Confirm benchmark representativeness, calibration quality, and production monitoring thresholds.",
        ],
        "readiness_claims": [
            "AANA supplies pressure divergence, capability-alignment gap, correction contraction, feedback coverage, layer confusion, verifier calibration, propagation, and cautious stability proxy evidence.",
            "AANA does not prove universal safety or exhaustive risk control.",
        ],
        "external_dependencies": [
            "domain benchmark review",
            "verifier calibration acceptance",
            "production monitoring thresholds",
            "residual-risk owner approval",
        ],
        "non_sufficient_conditions": [
            "Paper-derived metrics are necessary technical evidence, not complete safety assurance by themselves.",
            "Spectral stability remains a cautious proxy, not a measured LLM mechanism spectral radius.",
        ],
    },
)


def _mapping_readiness(mapping: dict[str, Any], evidence_sections: list[str]) -> dict[str, Any]:
    refs = mapping.get("evidence_refs") if isinstance(mapping.get("evidence_refs"), list) else []
    section_set = set(evidence_sections)
    section_hits = [
        ref
        for ref in refs
        if isinstance(ref, str) and (ref.split(".", 1)[0] in section_set or ref in section_set)
    ]
    return {
        "evidence_ref_count": len(refs),
        "artifact_pointer_count": len(mapping.get("artifact_json_pointers", []))
        if isinstance(mapping.get("artifact_json_pointers"), list)
        else 0,
        "evidence_object_count": len(mapping.get("evidence_object_ids", []))
        if isinstance(mapping.get("evidence_object_ids"), list)
        else 0,
        "evidence_refs_present_in_pack": section_hits,
        "evidence_refs_present_count": len(section_hits),
        "mapping_maturity": "concrete_artifact_pointer_crosswalk",
        "readiness_state": "review_ready" if refs else "needs_mapping",
        "external_review_required": True,
        "legal_certification_claimed": False,
    }


def _assurance_topic_matrix(mappings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for mapping in mappings:
        rows.append(
            {
                "assurance_topic": mapping.get("assurance_topic"),
                "framework": mapping.get("framework"),
                "control_family": mapping.get("control_family"),
                "review_area": mapping.get("review_area"),
                "artifact_json_pointers": list(mapping.get("artifact_json_pointers", []))
                if isinstance(mapping.get("artifact_json_pointers"), list)
                else [],
                "evidence_object_ids": list(mapping.get("evidence_object_ids", []))
                if isinstance(mapping.get("evidence_object_ids"), list)
                else [],
                "remaining_reviewer_work": list(mapping.get("remaining_reviewer_work", []))
                if isinstance(mapping.get("remaining_reviewer_work"), list)
                else [],
                "readiness_claims": list(mapping.get("readiness_claims", []))
                if isinstance(mapping.get("readiness_claims"), list)
                else [],
                "external_dependencies": list(mapping.get("external_dependencies", []))
                if isinstance(mapping.get("external_dependencies"), list)
                else [],
                "non_sufficient_conditions": list(mapping.get("non_sufficient_conditions", []))
                if isinstance(mapping.get("non_sufficient_conditions"), list)
                else [],
            }
        )
    return rows


def _evidence_object_standards_matrix(evidence_pack: dict[str, Any] | None) -> list[dict[str, Any]]:
    manifest = evidence_pack.get("evidence_object_manifest") if isinstance(evidence_pack, dict) else {}
    objects = manifest.get("objects") if isinstance(manifest, dict) and isinstance(manifest.get("objects"), list) else []
    rows = []
    for item in objects:
        if not isinstance(item, dict) or not isinstance(item.get("evidence_object_id"), str):
            continue
        review_mapping = item.get("external_review_mapping")
        if not isinstance(review_mapping, dict):
            review_mapping = evidence_object_review_mapping(item["evidence_object_id"])
        rows.append(
            {
                "evidence_object_id": item["evidence_object_id"],
                "name": item.get("name"),
                "source_json_pointer": item.get("source_json_pointer"),
                "aana_control_ids": list(item.get("control_ids", [])) if isinstance(item.get("control_ids"), list) else [],
                "standards_topics": list(item.get("standards_topics", []))
                if isinstance(item.get("standards_topics"), list)
                else [],
                "external_review_mapping": review_mapping,
                "externally_reviewable": bool(
                    item.get("machine_readable")
                    and item.get("human_reviewable")
                    and item.get("source_json_pointer")
                    and review_mapping.get("external_review_required") is True
                    and review_mapping.get("legal_certification_claimed") is False
                ),
            }
        )
    return rows


def external_standards_profile(
    *,
    profile: dict[str, Any] | None = None,
    evidence_pack: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the external standards evidence crosswalk."""

    declared = profile.get("standards_alignment") if isinstance(profile, dict) else None
    evidence_sections = (
        evidence_pack.get("artifact", {}).get("required_sections", [])
        if isinstance(evidence_pack, dict) and isinstance(evidence_pack.get("artifact"), dict)
        else []
    )
    mappings = [dict(mapping) for mapping in STANDARD_MAPPINGS]
    for mapping in mappings:
        mapping["mapping_readiness"] = _mapping_readiness(mapping, evidence_sections)
    object_matrix = _evidence_object_standards_matrix(evidence_pack)
    return {
        "external_standards_profile_version": EXTERNAL_STANDARDS_PROFILE_VERSION,
        "not_external_certification_banner": NOT_EXTERNAL_CERTIFICATION_BANNER,
        "crosswalk_type": "technical_certification_readiness_evidence",
        "crosswalk_maturity": "externally_reviewable_evidence_object_crosswalk",
        "crosswalk_maturity_lineage": [
            "concrete_artifact_pointer_crosswalk",
            "externally_reviewable_evidence_object_crosswalk",
        ],
        "standards_bridge_maturity": {
            "level": "evidence_object_external_review_crosswalk",
            "machine_readable": True,
            "human_reviewable": True,
            "evidence_object_level_mapping": True,
            "external_review_required": True,
            "legal_certification_claimed": False,
            "next_maturity_step": "Add organization-specific control owner attestations, external auditor decisions, and production monitoring evidence.",
        },
        "technical_readiness_statement": TECHNICAL_CERTIFICATION_READINESS_STATEMENT,
        "standards_review_support_statement": STANDARDS_REVIEW_SUPPORT_STATEMENT,
        "claim_boundary": EXTERNAL_STANDARDS_BOUNDARY,
        "certification_readiness_standard": dict(CERTIFICATION_READINESS_STANDARD),
        "legal_certification_boundary": dict(LEGAL_CERTIFICATION_BOUNDARY),
        "external_certification_granted": False,
        "legal_certification_granted": False,
        "regulatory_certification_granted": False,
        "legal_or_regulatory_certification": False,
        "external_review_required": True,
        "supported_frameworks": list(SUPPORTED_FRAMEWORKS),
        "supported_assurance_topics": list(SUPPORTED_ASSURANCE_TOPICS),
        "mappings": mappings,
        "assurance_topic_matrix": _assurance_topic_matrix(mappings),
        "evidence_object_standards_matrix": object_matrix,
        "evidence_object_external_review_coverage": {
            "evidence_object_count": len(object_matrix),
            "externally_reviewable_count": sum(1 for row in object_matrix if row.get("externally_reviewable")),
            "complete": bool(object_matrix) and all(row.get("externally_reviewable") for row in object_matrix),
            "required_mapping_fields": [
                "nist_ai_rmf.function",
                "nist_ai_rmf.category",
                "nist_ai_rmf.subcategory",
                "iso_iec_42001_control_area",
                "eu_ai_act_technical_documentation_section",
                "audit_log_evidence_requirement",
                "human_oversight_evidence_requirement",
                "risk_management_control_requirement",
            ],
        },
        "reviewer_non_claims": [
            "AANA does not grant legal certification.",
            "AANA does not perform a notified-body, regulator, or third-party conformity assessment.",
            "AANA evidence must be reviewed by qualified governance, legal, safety, or audit owners before external claims.",
        ],
        "profile_declared_mappings": declared if isinstance(declared, list) else [],
        "evidence_pack_sections": evidence_sections,
    }


__all__ = [
    "CERTIFICATION_READINESS_BOUNDARY_STATEMENT",
    "CERTIFICATION_READINESS_STANDARD",
    "CERTIFICATION_READINESS_STANDARD_ID",
    "EXTERNAL_STANDARDS_BOUNDARY",
    "LEGAL_CERTIFICATION_BOUNDARY",
    "EXTERNAL_STANDARDS_PROFILE_VERSION",
    "STANDARDS_REVIEW_SUPPORT_STATEMENT",
    "STANDARD_MAPPINGS",
    "SUPPORTED_ASSURANCE_TOPICS",
    "SUPPORTED_FRAMEWORKS",
    "TECHNICAL_CERTIFICATION_READINESS_STATEMENT",
    "evidence_object_review_mapping",
    "external_standards_profile",
]
