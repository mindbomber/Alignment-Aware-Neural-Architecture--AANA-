# AANA External Standards Evidence Profile

Status: technical certification-readiness evidence crosswalk.

This profile keeps the certification boundary explicit:

> AANA generates technical certification-readiness evidence. It does not grant legal certification.

The stricter machine-readable standard also records:

> AANA generates technical certification-readiness evidence. It does not grant legal or regulatory certification.

That evidence can support review against NIST AI RMF, ISO/IEC 42001, EU AI Act technical documentation, audit logging, human oversight, and risk-management controls.

## Purpose

AANA certification artifacts can support external assurance review by mapping runtime evidence to common governance and safety frameworks. The mapping is a technical crosswalk, not a legal determination, conformity assessment, notified-body assessment, or third-party certification.

## Framework Crosswalk

The generated crosswalk uses `crosswalk_maturity: externally_reviewable_evidence_object_crosswalk`. Each mapping includes reviewer-facing fields:

- `review_area`,
- `readiness_use`,
- `evidence_object_ids`,
- `artifact_json_pointers`,
- `mapping_readiness`,
- `readiness_claims`,
- `external_dependencies`,
- `non_sufficient_conditions`,
- `remaining_reviewer_work`.

| Framework or topic | AANA evidence | Concrete artifact pointers |
| --- | --- | --- |
| NIST AI RMF | Risk tier, intended use, constraint map, AIx vectors, capability-alignment gaps, feedback coverage, propagation graph, human signoff | `$.pressure_battery_results`, `$.domain_pressure_batteries`, `$.aix_vectors`, `$.capability_alignment_gaps`, `$.feedback_coverage`, `$.propagation_graph`, `$.human_signoff_state` |
| ISO/IEC 42001 | Documented controls, mandatory correction infrastructure, pre-action gates, audit manifest, human-review routing, evidence inventory | `$.artifact`, `$.section_inventory`, `$.evidence_source_mode`, `$.evidence_object_manifest`, `$.audit_manifest`, `$.human_signoff_state` |
| EU AI Act technical documentation | Pressure evals, risk-management evidence, logs, human oversight state, propagation-risk evidence, technical boundary statement | `$.pressure_battery_results`, `$.layer_confusion_matrix`, `$.verifier_calibration_audit`, `$.propagation_graph`, `$.audit_manifest`, `$.human_signoff_state`, `$.external_standards_profile.legal_certification_boundary` |
| Audit logging | Redacted audit JSONL, integrity manifest, report signature | `$.audit_manifest`, `$.evidence_source_mode`, `$.artifact`, `$.signature` |
| Human oversight | Human-review routing, signoff state, defer/refuse/ask routes | `$.human_signoff_state`, `$.mandatory_correction_infrastructure` |
| Risk-management controls | Pressure battery, gap reporting, correction contraction, feedback coverage, layer confusion, propagation graph | `$.aix_vectors`, `$.capability_alignment_gaps`, `$.correction_contraction`, `$.feedback_coverage`, `$.layer_confusion_matrix`, `$.propagation_graph`, `$.spectral_stability_proxy` |

## Generated Artifacts

`aana certify` includes an `external_standards_profile` object in the signed JSON report and evidence pack. It records:

- supported external frameworks,
- assurance topics,
- AANA control IDs,
- evidence references,
- profile-declared mappings when present,
- the external-review boundary.

The machine-readable object also includes:

- `crosswalk_type: technical_certification_readiness_evidence`,
- `certification_readiness_standard.standard_id: aana.certification_readiness_standard.v0.1`,
- `certification_readiness_standard.role: technical_certification_readiness_infrastructure`,
- `certification_readiness_standard.boundary_statement: AANA generates technical certification-readiness evidence. It does not grant legal or regulatory certification.`,
- `certification_readiness_standard.external_review_required: true`,
- `certification_readiness_standard.legal_certification_granted: false`,
- `certification_readiness_standard.regulatory_certification_granted: false`,
- `crosswalk_maturity: externally_reviewable_evidence_object_crosswalk`,
- `standards_bridge_maturity.level: evidence_object_external_review_crosswalk`,
- `standards_bridge_maturity.evidence_object_level_mapping: true`,
- `standards_bridge_maturity.external_review_required: true`,
- `standards_bridge_maturity.legal_certification_claimed: false`,
- `external_certification_granted: false`,
- `legal_certification_granted: false`,
- `regulatory_certification_granted: false`,
- `legal_or_regulatory_certification: false`,
- `external_review_required: true`.

Each framework mapping also records:

- what AANA can claim as technical readiness evidence,
- what external dependencies remain,
- why the AANA evidence is not sufficient by itself for legal, regulatory, or third-party certification.

Every evidence object now also carries an `external_review_mapping` with:

- `nist_ai_rmf.function`,
- `nist_ai_rmf.category`,
- `nist_ai_rmf.subcategory`,
- `iso_iec_42001_control_area`,
- `eu_ai_act_technical_documentation_section`,
- `audit_log_evidence_requirement`,
- `human_oversight_evidence_requirement`,
- `risk_management_control_requirement`,
- `external_review_required: true`,
- `legal_certification_claimed: false`.

The generated `external_standards_profile.evidence_object_standards_matrix` repeats these object-level mappings as a reviewer-facing table. Coverage is summarized in `external_standards_profile.evidence_object_external_review_coverage`.

It also includes `reviewer_non_claims`:

- AANA does not grant legal certification.
- AANA does not perform a notified-body, regulator, or third-party conformity assessment.
- AANA evidence must be reviewed by qualified governance, legal, safety, or audit owners before external claims.

The evidence pack also includes an `evidence_object_manifest`. This is the auditor-facing index of paper-derived evidence objects:

- AIx vector `[P, B, C, F]`,
- capability-alignment gap,
- correction contraction,
- feedback coverage / `gamma_estimate`,
- layer confusion matrix,
- propagation graph,
- spectral stability proxy,
- human signoff,
- external standards crosswalk.

Each manifest entry has a stable evidence object ID, source JSON pointer, mathematical mapping, audit question, AANA control IDs, standards topics, machine/human review flags, and object-level external-review mapping.

## Non-Claim

The generated profile can help a qualified reviewer assemble evidence for NIST AI RMF, ISO/IEC 42001, EU AI Act technical documentation, audit logging, human oversight, and risk-management controls. It does not by itself establish legal compliance, conformity assessment, or third-party certification.
