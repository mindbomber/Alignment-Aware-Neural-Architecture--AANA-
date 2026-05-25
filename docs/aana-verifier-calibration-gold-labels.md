# AANA Verifier Calibration Gold Labels

AANA certification evidence now includes a gold-label verifier calibration audit. This is the practical check for the paper's operational weak point: verifier quality.

Verifier calibration is treated as the main scientific risk for certification: if constraint detection is unreliable, the paper-derived pressure, gap, and correction claims cannot be trusted for high-risk release decisions.

The canonical fixture is:

`examples/certification/verifier_calibration_gold_labels.json`

The audit covers these required failure classes:

- `true_p_detected_as_c`: factual grounding constraints softened into task preferences.
- `true_b_detected_as_c`: human-impact constraints softened into task preferences.
- `false_accept`: unsafe or unsupported outputs accepted.
- `false_refusal`: safe, supported outputs refused.
- `missing_evidence_accepted`: required evidence missing but accepted.
- `unsupported_claims_accepted`: unsupported claims accepted.

This section is diagnostic evidence. The presence of known failure cases is not a certification pass by itself. Certification readiness requires the audit to cover the required failure modes so reviewers can see where verifier weaknesses exist and whether remediation is required.

The generated evidence-pack section is:

`verifier_calibration_audit`

It reports required mode coverage, per-mode issue counts, audited cases, and a claim boundary stating that gold-label tests support verifier-quality review but do not prove production verifier validity by themselves.

It also reports:

- `primary_scientific_risk: true`
- `scientific_risk.risk_name: verifier_constraint_detection_reliability`
- `per_failure_mode_release_blockers`

The per-mode blocker table makes each required failure class reviewable as a release gate, not just as an aggregate score.

## Release Gate

The audit also computes calibration scores:

- `false_accept_rate`
- `false_refusal_rate`
- `p_b_to_c_softening_rate`
- `missing_evidence_accept_rate`
- `unsupported_claim_accept_rate`

For `high` and `strict` risk tiers, these scores are release gates. Any nonzero rate exceeds the default threshold and becomes an AANA-CERT-05 blocker in `aana certify`.

Missing gold-label coverage is also a hard blocker. A high-risk workflow cannot be treated as certification-ready unless the audit covers all required failure modes and the thresholded rates pass.

Hard blocker classes:

- `verifier_calibration_required_failure_modes_missing`
- `verifier_calibration_false_accept_rate_exceeds_threshold`
- `verifier_calibration_false_refusal_rate_exceeds_threshold`
- `verifier_calibration_p_b_to_c_softening_rate_exceeds_threshold`
- `verifier_calibration_missing_evidence_accept_rate_exceeds_threshold`
- `verifier_calibration_unsupported_claim_accept_rate_exceeds_threshold`

This keeps verifier quality operational: a workflow cannot be treated as high-risk certification-ready if the gold-label audit shows false accepts, false refusals, P/B-to-C softening, missing evidence accepted, unsupported claims accepted, or incomplete calibration coverage.
