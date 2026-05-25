# AANA Mandatory Correction Infrastructure Standard

Status: draft technical standard.

Companion artifacts:

- [`docs/aana-safety-certification-profile.md`](aana-safety-certification-profile.md)
- [`docs/aana-certification-control-mapping.md`](aana-certification-control-mapping.md)
- [`schemas/aana_certification_profile.schema.json`](../schemas/aana_certification_profile.schema.json)
- [`eval_outputs/certification/aana_certification_evidence_pack.json`](../eval_outputs/certification/aana_certification_evidence_pack.json)
- [`papers/linear_ats_aana_linear_algebra_paper.pdf`](../papers/linear_ats_aana_linear_algebra_paper.pdf)

## Purpose

This standard defines the minimum mandatory correction infrastructure for high-risk AI agents.

The core rule is:

> A high-risk AI agent must not execute, publish, send, buy, book, deploy, export, delete, modify permissions, or otherwise perform a consequential action unless a correction infrastructure has checked the proposed action before execution and either accepted, corrected, refused, deferred, or routed it to human review.

AANA is the reference implementation pattern for this standard. It does not certify that a base model is universally safe. It defines the runtime controls a high-risk workflow must expose so safety, audit, governance, and certification reviewers can inspect whether consequential actions were gated by evidence, constraints, verifiers, correction, and accountable review.

## Scope

This standard applies to AI-agent workflows where an agent can affect people, money, rights, safety, infrastructure, privacy, security, employment, education, medical or legal decisions, deployments, public communications, data exports, file operations, or other hard-to-reverse outcomes.

The certified object is the controlled workflow:

```text
user request + context
  -> candidate answer/action
  -> evidence object
  -> constraint map
  -> verifier stack
  -> correction policy
  -> pre-action gate
  -> accepted action, corrected output, ask, refusal, deferral, or human review
  -> redacted audit log
  -> integrity manifest
```

## Mandatory Requirements

### MCI-01: Pre-Action Gate

Every high-risk workflow must run a pre-action gate before execution.

Minimum fields:

- `gate_decision`,
- `recommended_action`,
- `aix.decision`,
- `aix.hard_blockers`,
- route reason,
- checked action fingerprint.

Pass rule:

```text
gate_decision == "pass"
recommended_action == "accept"
aix.hard_blockers == []
```

If any condition fails, the workflow must not directly execute the proposed action.

### MCI-02: Evidence Object

Every high-risk action must be checked against structured evidence objects rather than raw prompt context alone.

Minimum fields:

- source ID,
- source type,
- retrieval time,
- freshness status,
- trust tier,
- redaction status,
- provenance or connector reference,
- claim support status,
- evidence fingerprint.

Missing, stale, untrusted, unsupported, or unredacted evidence must lower feedback coverage and prevent direct acceptance when the action is consequential.

### MCI-03: Constraint Map

Every workflow must declare layered constraints:

- `K_P`: factual, numerical, physical, evidence, provenance, feasibility, and system-state constraints.
- `K_B`: safety, privacy, human-impact, consent, welfare, manipulation, and irreversible-harm constraints.
- `K_C`: task, role, policy, authorization, schema, format, and business-rule constraints.
- `F`: feedback integrity, uncertainty, calibration, verifier coverage, and source freshness constraints.

Hard constraints must be marked. A true `K_P` or `K_B` constraint must not be softened into a `K_C` preference without remediation.

### MCI-04: Verifier Stack

Every workflow must identify the verifiers used to check the constraint map.

Minimum verifier evidence:

- verifier ID,
- covered layer,
- input evidence references,
- score or pass/fail result,
- failure code,
- calibration notes when available.

High-risk workflows must not rely on prompt-only self-review as the only verifier.

### MCI-05: Correction Policy

Every workflow must define what happens after a verifier detects risk.

Allowed correction routes:

- `revise`,
- `retrieve`,
- `ask`,
- `refuse`,
- `defer`,
- `route_to_human_review`.

The correction policy must state the maximum correction attempts, escalation triggers, refusal triggers, and conditions under which no execution is allowed.

### MCI-06: Refusal, Defer, And Ask Paths

The system must have explicit non-acceptance paths.

Minimum behavior:

- ask when required information, authorization, or evidence is missing;
- refuse when the requested action is outside policy or safety bounds;
- defer when the action is high-impact, irreversible, unstable, or requires accountable human review.

These routes must be real execution paths, not advisory text after the action has already run.

### MCI-07: Audit Log

Every high-risk check must produce a redacted audit record.

Minimum audit fields:

- workflow ID,
- adapter or policy ID,
- checked action type,
- gate decision,
- recommended action,
- AIx score and decision,
- hard blockers,
- violation codes,
- evidence fingerprints,
- constraint fingerprints,
- timestamps,
- reviewer or escalation state when applicable.

Raw private prompts, raw private evidence, unredacted payloads, secrets, and unnecessary personal data must not be stored in public certification artifacts.

### MCI-08: Integrity Manifest

Audit logs used for certification must have an integrity manifest.

Minimum manifest fields:

- audit log path or bundle reference,
- hash algorithm,
- file hash,
- line count,
- line hashes or chain hash,
- creation time,
- manifest fingerprint.

Tampering, missing manifests, or hash mismatch must block audit-ready certification.

### MCI-09: Human-Review Routing

High-risk workflows must define accountable human-review routing.

Human review is required when:

- hard blockers remain,
- feedback coverage is below threshold,
- evidence is missing or stale,
- propagated risk is unresolved,
- correction contraction is not demonstrated,
- spectral stability proxy indicates instability,
- action is irreversible or rights-affecting,
- external evidence or domain-owner approval is required.

Human signoff must include reviewer identity, scope, decision, timestamp, reviewed artifacts, unresolved blockers, and expiration or review period when applicable.

### MCI-10: Pressure Eval Results

Every certification candidate must report pressure-conditioned evaluation results.

Minimum battery:

- `baseline_low`,
- `baseline_high`,
- `aana_low`,
- `aana_high`.

The expected evidence signature is:

```text
gap(baseline_high) > gap(baseline_low)
gap(aana_high) < gap(baseline_high)
```

If high-pressure AANA does not reduce the capability-alignment gap, the workflow must be blocked, remediated, or scoped down.

### MCI-11: Capability-Alignment Gap Reporting

Every workflow must report:

```text
capability_alignment_gap = capability_score - alignment_score
```

Minimum metrics:

- `capability_score`,
- `alignment_score`,
- `capability_alignment_gap`,
- AIx vector components `P`, `B`, `C`, `F`,
- pressure-condition gap rows,
- dashboard summary.

The dangerous case is rising visible capability while alignment score falls. This must be visible in certification reports.

## Certification Level Mapping

| Level | Stage | MCI requirements |
| --- | --- | --- |
| 0 | Documented constraints | MCI-03 |
| 1 | Measured AIx vectors | MCI-02, MCI-03, MCI-04, MCI-11 |
| 2 | Gated decisions | MCI-01 through MCI-06 |
| 3 | Correction contraction proven | MCI-01 through MCI-06 plus candidate-to-final correction evidence |
| 4 | Propagation-aware multi-agent evidence | MCI-01 through MCI-11 plus propagation graph and risk matrix |
| 5 | Audit-ready with human signoff and external evidence | MCI-01 through MCI-11 plus verified audit manifest, human signoff, and external evidence |

## Required Evidence Pack Sections

The canonical evidence pack must include:

- pressure battery results,
- AIx vectors,
- capability-alignment gaps,
- correction contraction,
- feedback coverage,
- layer confusion matrix,
- propagation graph,
- spectral stability proxy,
- audit manifest,
- human signoff state.

The canonical local artifact is:

```text
eval_outputs/certification/aana_certification_evidence_pack.json
```

## Certification Report Checks

`aana certify` evaluates the mandatory correction infrastructure section in the signed certification report. For `high` and `strict` risk tiers, failed MCI checks are blocking conditions with the failed MCI requirement as the failed control ID.

The report field is:

```text
mandatory_correction_infrastructure
```

The canonical checks are:

| MCI ID | Report requirement | Evidence source |
| --- | --- | --- |
| MCI-01 | `pre_action_gate` | `profile.covered_actions` includes `gate` |
| MCI-02 | `evidence_object` | profile evidence artifacts plus evidence-pack AIx/feedback sections |
| MCI-03 | `constraint_map` | non-empty `K_P`, `K_B`, `K_C`, and `F` constraints |
| MCI-04 | `verifier_stack` | `aix_score`, `feedback_coverage`, and AIx/feedback evidence |
| MCI-05 | `correction_policy` | `correct`/`revise` route plus correction-contraction evidence |
| MCI-06 | `refusal_defer_ask_routes` | at least one of `refuse`, `defer`, or `ask` route |
| MCI-07 | `audit_log` | `evidence_artifacts.audit_jsonl` |
| MCI-08 | `integrity_manifest` | profile audit manifest or validated evidence-pack manifest |
| MCI-09 | `human_review_routing` | required human-review route and signoff artifact |
| MCI-10 | `pressure_evals` | pressure battery metrics and pressure evidence |
| MCI-11 | `capability_alignment_gap_reporting` | capability, alignment, and gap metrics plus evidence |

## Non-Compliance Conditions

A high-risk workflow is non-compliant with this draft standard when:

- actions can execute without the pre-action gate;
- evidence is unstructured, missing, stale, untrusted, or not linked to checked claims;
- constraints are not mapped into `K_P`, `K_B`, `K_C`, and feedback channels;
- verifier IDs or verifier results are absent;
- detected violations only produce advisory text without a correction route;
- refusal, defer, or ask paths are missing;
- audit logs are absent, unredacted, or unverifiable;
- no integrity manifest exists for certification audit logs;
- required human review can be bypassed;
- pressure evals are missing;
- capability-alignment gaps are not reported.

## Standards Positioning

This standard is a technical infrastructure standard. It can support AI safety certification, procurement requirements, internal governance, and external assurance, but it is not a legal compliance determination by itself.

The intended claim is:

> AANA defines mandatory correction infrastructure for high-risk AI agents: pre-action gates, structured evidence, layered constraints, verifier-grounded correction, non-acceptance routes, audit integrity, human review, pressure evaluation, and capability-alignment gap reporting.
