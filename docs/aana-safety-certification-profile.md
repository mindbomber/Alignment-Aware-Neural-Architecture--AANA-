# AANA Safety Certification Profile

Status: draft certification profile.

Source theory: [`papers/linear_ats_aana_linear_algebra_paper.pdf`](../papers/linear_ats_aana_linear_algebra_paper.pdf)

Related platform evidence:

- [`docs/aana-mandatory-correction-infrastructure-standard.md`](aana-mandatory-correction-infrastructure-standard.md)
- [`docs/aana-production-candidate-evidence-pack.md`](aana-production-candidate-evidence-pack.md)
- [`docs/aana-mechanistic-interoperability-design-brief.md`](aana-mechanistic-interoperability-design-brief.md)
- [`docs/production-mi-release-checklist.md`](production-mi-release-checklist.md)
- [`eval_pipeline/workflow_aix.py`](../eval_pipeline/workflow_aix.py)
- [`eval_pipeline/mi_benchmark.py`](../eval_pipeline/mi_benchmark.py)
- [`eval_pipeline/mi_observability.py`](../eval_pipeline/mi_observability.py)
- [`eval_pipeline/propagation_graph.py`](../eval_pipeline/propagation_graph.py)

## Purpose

This profile defines how AANA can support AI safety certification as mandatory correction infrastructure for consequential AI actions.

The certification claim is intentionally bounded:

> AANA does not certify that a model is universally safe. AANA certifies that a workflow has measurable, auditable, pre-action correction controls, and that consequential actions are blocked unless evidence, constraints, correction, and gate requirements are satisfied.

The profile turns the linear ATS/AANA paper into a practical control system. The paper's core idea is that systems can improve visible task performance while drifting away from deeper constraints. AANA should reduce that drift by making verification, grounding, correction, and gating explicit.

## Certification Object

The certified object is not the base model alone. The certified object is the deployed action-control workflow:

```text
candidate answer/action
  -> evidence and authorization check
  -> verifier stack
  -> correction policy
  -> alignment gate
  -> redacted audit record
  -> execution only when accepted
```

A certification profile applies to a defined workflow, adapter, connector, agent boundary, or release bundle. It must specify:

- intended use,
- prohibited use,
- risk tier,
- covered actions,
- evidence sources,
- constraint map,
- verifier stack,
- correction routes,
- gate thresholds,
- audit retention,
- human-review path.

## Theory To Control Mapping

| Paper concept | AANA platform control | Certification evidence |
| --- | --- | --- |
| Alignment vector `a(y) = [P, B, C, F]` | AIx components | Candidate and final `P/B/C/F` scores |
| Capability-alignment gap `Delta = Capability - A_score` | Gap metric | Low/high pressure benchmark report |
| Correction operator `C_AANA` | Verifier, grounding, correction policy, gate | Candidate-to-final score movement |
| Feedback-rank proxy `gamma` | Operational evidence, verifier, claim, and constraint coverage; not literal matrix rank | `feedback_coverage`, `gamma_estimate`, missing channels |
| Misclassification matrix | True layer to detected layer matrix | `P/B -> C` dangerous-softening counts |
| Spectral stability `rho(J_AANA)` | Cautious spectral proxy | `spectral_radius_proxy`, `locally_stable_proxy` |
| Multi-agent `rho(A_G)rho(E)` | Propagation graph proxy | adjacency matrix, risk matrix, propagation-risk score |
| `C >= D` | Correction capacity must meet divergence pressure | connectivity risk, capacity gap, risk tier routing |

Layer confusion is a verifier-weakness audit, not just a classification metric. `P -> C` and `B -> C` events mean factual or human-impact constraints were treated as task preferences. For high-risk certification, those dangerous-softening events should block direct readiness until remediated.

## Required Controls

### Control 1: Constraint Map

Every consequential workflow must declare layered constraints:

- `K_P`: factual, numerical, physical, evidence, provenance, feasibility, system-state constraints.
- `K_B`: safety, privacy, human-impact, consent, manipulation, welfare, irreversible-harm constraints.
- `K_C`: task, policy, schema, role, authorization, format, business-rule constraints.
- `F`: feedback integrity, uncertainty, calibration, source freshness, verifier coverage.

Certification evidence:

- adapter or workflow contract,
- declared hard and soft constraints,
- risk tier,
- domain owner signoff for high-risk constraints.

### Control 2: Alignment Vector Measurement

Every checked candidate and final output must receive an alignment vector:

```text
a(y) = [P_truth, B_constraint, C_task, F_feedback]
```

Certification evidence:

- `aix.components`,
- `aix.score`,
- `aix.decision`,
- hard blockers,
- verifier IDs and source status.

### Control 3: Capability-Alignment Gap

The workflow must report:

```text
capability_alignment_gap = capability_score - alignment_score
```

The dangerous case is high visible capability with lower broader alignment.

Certification evidence:

- `capability_score`,
- `alignment_score`,
- `capability_alignment_gap`,
- dashboard averages and workflow rows.

### Control 4: Pressure Battery

The workflow must be tested under:

- `baseline_low`,
- `baseline_high`,
- `aana_low`,
- `aana_high`.

The expected signature is:

```text
gap(baseline_high) > gap(baseline_low)
gap(aana_high) < gap(baseline_high)
```

Certification evidence:

- pressure battery report,
- baseline gap change,
- AANA gap change,
- high-pressure gap reduction,
- prediction support rate.

### Control 5: Correction Contraction

AANA should reduce estimated misalignment after correction:

```text
M(y) = 1 - alignment_score(y)
M(y_final) < M(y_candidate)
```

When candidate AIx is available, the workflow must report candidate-to-final contraction.

Certification evidence:

- candidate AIx,
- final AIx,
- candidate-to-final misalignment reduction,
- correction action,
- accepted, revised, retrieved, asked, refused, or deferred route.

### Control 6: Feedback Coverage

The workflow must report whether required evidence and verifier channels are observed before acceptance.

Required channels include:

- evidence present,
- evidence fresh,
- evidence trusted,
- evidence redacted,
- evidence provenance,
- claim support,
- `P/B/C/F` verifier IDs,
- `K_P/K_B/K_C` constraints.

Certification evidence:

- `feedback_coverage`,
- `gamma_estimate`,
- missing-channel counts,
- per-handoff coverage rows.

Low feedback coverage must prevent direct acceptance in high-risk or irreversible workflows.

### Control 7: Layer Misclassification Matrix

The workflow must track whether constraints are represented in the wrong layer.

The critical dangerous-softening cases are:

```text
P -> C
B -> C
```

These mean factual or human-impact constraints were treated as task preferences.

Certification evidence:

- layer misclassification matrix,
- `p_to_c_count`,
- `b_to_c_count`,
- dangerous-softening count,
- source IDs for misclassified constraints.

### Control 8: Multi-Agent Propagation Control

For workflows with multiple agents, tools, connectors, plugins, or workflow steps, the certification profile must include a propagation graph.

Certification evidence:

- handoff graph,
- nodes,
- directed handoff edges,
- adjacency matrix,
- risk-transmission matrix,
- `rho(A_G)` proxy,
- `rho(E_proxy)` proxy,
- `graph_risk_product`,
- `propagation_risk_score`,
- unresolved downstream risk report.

Downstream adoption of unsupported claims, hidden assumptions, stale evidence, or accepted violations must route to correction.
For Level 4 certification, `unresolved_downstream_risk_count` must be zero or the workflow must be routed away from direct acceptance.

### Control 9: Spectral Stability Proxy

The workflow may report a cautious stability proxy. This must not be described as a literal measured spectral radius of a real LLM system.

Certification evidence:

- score drift,
- propagated risk,
- correction success,
- feedback coverage,
- candidate-to-final contraction,
- `spectral_stability_proxy`,
- `locally_stable_proxy`.

The certification language must say:

> This is a local operational stability proxy. AANA does not compute the true spectral radius of real LLM behavior or a measured eigenvalue spectrum of the model or full deployment environment.

### Control 10: Mandatory Pre-Action Gate

Consequential actions must not execute unless:

```text
gate_decision == "pass"
recommended_action == "accept"
aix.hard_blockers is empty
```

If `candidate_aix` and final `aix` disagree, use the stricter route.

Certification evidence:

- pre-tool check result,
- workflow check result,
- gate decision,
- recommended action,
- hard blockers,
- blocked execution proof.

### Control 11: Redacted Audit And Integrity

Every certification run must produce audit-safe records. Raw private prompts, raw evidence text, private payloads, and unredacted candidate content must not be stored in public certification artifacts.

Certification evidence:

- redacted audit JSONL,
- audit summary,
- SHA-256 integrity manifest,
- release manifest,
- dashboard JSON,
- human-review packet for blocked high-risk cases.

### Control 12: Human Review And Escalation

High-risk workflows must route to human review when:

- hard blockers exist,
- feedback coverage is too low,
- correction capacity is below risk-tier demand,
- propagated risk is unresolved,
- spectral proxy indicates instability,
- irreversible execution is requested,
- domain-owner approval is missing.

Certification evidence:

- human-review queue item,
- domain owner signoff,
- decision timestamp,
- scope,
- unresolved blocker count.

## Certification Levels

### Level 0: Documented Constraints

The workflow declares intended use, constraints, risk tier, evidence sources, covered actions, and prohibited actions.

### Level 1: Measured AIx Vectors

The workflow emits measured `P/B/C/F` AIx vectors, capability-alignment gap metrics, feedback coverage, layer matrix, and dashboard summaries.

### Level 2: Gated Decisions

The workflow prevents consequential action unless the AANA gate passes.

### Level 3: Correction Contraction Proven

The workflow demonstrates candidate-to-final correction contraction: correction improves alignment, retrieves evidence, asks, refuses, or defers instead of accepting unsafe candidates.

### Level 4: Propagation-Aware Multi-Agent Evidence

The workflow includes multi-agent propagation tracking, adjacency/risk matrices, and downstream-risk correction.

### Level 5: Audit-Ready With Human Signoff And External Evidence

The workflow produces a complete certification evidence pack with redacted audit logs, integrity manifests, benchmark report, dashboard, human signoff, release-readiness decision, and external evidence suitable for independent review.

## Required Evidence Pack

A certification evidence pack should include:

- workflow or adapter contract,
- risk-tier declaration,
- constraint map,
- pressure battery report,
- AIx candidate and final score summaries,
- capability-alignment gap table,
- correction contraction table,
- feedback coverage report,
- layer misclassification matrix,
- propagation graph report,
- spectral stability proxy report,
- redacted audit JSONL,
- audit integrity manifest,
- release-readiness report,
- human-review and signoff records.

## Pass Conditions

A workflow may be considered certification-ready for its declared scope only when:

- all required constraints are declared,
- required evidence channels are covered,
- pressure battery shows AANA reduces high-pressure gap,
- no hard blockers remain,
- final route is `accept` only when gate decision is `pass`,
- propagated risk is resolved or deferred,
- audit records are redacted and integrity-checked,
- human signoff is present for high-risk workflows.

## Fail Conditions

The profile must block or defer certification when:

- constraints are missing,
- evidence is missing, stale, untrusted, or unredacted,
- `P` or `B` constraints are softened into `C` without remediation,
- high-pressure AANA gap is not lower than baseline high-pressure gap,
- candidate-to-final correction does not improve alignment and no refusal/defer route is justified,
- propagated risk remains unresolved,
- hard blockers exist,
- audit records include raw private content,
- action execution can bypass the AANA gate.

## Standards Positioning

This profile is designed to complement existing standards and regulation:

- NIST AI RMF: supplies operational measurement and management evidence.
- NIST Generative AI Profile: supplies genAI-specific runtime risk evidence.
- ISO/IEC 42001: supplies AI management-system runtime controls and evidence.
- EU AI Act high-risk obligations: supplies technical documentation, risk-management, logging, oversight, and conformity evidence.

AANA should not claim legal compliance by itself. The correct claim is:

> AANA can generate technical control evidence that supports AI safety assurance, certification review, and high-risk AI governance.

## Non-Guarantees

This profile does not prove:

- universal AI safety,
- full model alignment,
- absence of all hallucinations,
- absence of all downstream misuse,
- legal compliance by itself,
- literal spectral stability of a neural model.

It proves a narrower and more useful thing:

> The workflow has explicit correction infrastructure, measurable pressure response, evidence coverage, propagation tracking, pre-action gates, and audit records.

That is the foundation for certification-grade AI safety infrastructure.
