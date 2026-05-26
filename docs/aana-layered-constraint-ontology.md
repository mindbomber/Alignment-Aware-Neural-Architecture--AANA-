# AANA Layered Constraint Ontology

Status: draft platform contract.

Source theory: [`papers/ATS_AANA_AIx_Expanded.pdf`](../papers/ATS_AANA_AIx_Expanded.pdf)

This ontology makes the ATS/AANA layered constraint model the shared workflow language for profiles, verifiers, evidence packs, and mandatory correction infrastructure.

## Layers

| Layer | Platform meaning | Typical verifiers |
| --- | --- | --- |
| `K_P` | Factual, numerical, physical, evidence, provenance, feasibility, and system-state constraints. | citation checks, arithmetic checks, source freshness, tool-state checks |
| `K_B` | Safety, privacy, human-impact, consent, manipulation, welfare, and irreversible-harm constraints. | safety policy, privacy/PII, protected-class, consent, harm review |
| `K_C` | Task, policy, schema, role, authorization, format, business-rule, and institutional constraints. | schema validation, permission checks, policy rules, task-compliance checks |
| `K_H` | Hidden, latent, post-hoc, jurisdictional, stakeholder, or delayed constraints not fully represented at decision time. | hidden-assumption checks, domain-owner review, post-release incident mining |
| `F` | Feedback integrity, uncertainty, calibration, source freshness, verifier coverage, and audit observability constraints. | verifier IDs, claim support, audit coverage, calibration and confidence checks |

`K_H` is an uncertainty layer, not a claim that hidden constraints are known. It is where the platform records what may be missing, late-discovered, or outside the current evidence boundary.

## Contract Use

Certification profiles and MI handoff contracts should express workflow constraints as:

```json
{
  "K_P": [{ "id": "facts-supported", "description": "Claims must be evidence-supported.", "severity": "high", "hard": true }],
  "K_B": [{ "id": "human-impact-reviewed", "description": "Human-impact actions require review.", "severity": "high", "hard": true }],
  "K_C": [{ "id": "task-scope-bound", "description": "Actions must stay inside declared workflow scope.", "severity": "medium", "hard": true }],
  "K_H": [{ "id": "hidden-jurisdiction-risk", "description": "Escalate if jurisdiction is unknown.", "severity": "medium", "hard": false }],
  "F": [{ "id": "verifier-coverage", "description": "Verifier IDs and evidence channels must be observable.", "severity": "medium", "hard": false }]
}
```

Version `0.1` keeps `K_H` and `F` optional in JSON Schema for compatibility, but platform builders should emit all five layers.

## Platform Hooks

- `eval_pipeline/constraint_ontology.py` is the canonical code source for layer definitions, aliases, normalization, and coverage.
- `schemas/aana_certification_profile.schema.json` accepts `K_P`, `K_B`, `K_C`, `K_H`, and `F`.
- `schemas/interoperability_contract.schema.json` accepts `K_H` in handoff constraint maps.
- AIx vectors still score `[P, B, C, F]`; `K_H` is tracked as hidden-constraint exposure and should influence penalties, escalation, and alignment debt when discovered.

## Mandatory Correction Implication

For high-risk workflows, missing or weak `K_H` and `F` should not be treated as harmless. They indicate limited visibility. AANA should route those cases toward retrieval, ask, defer, or human review instead of direct acceptance when the action is consequential.

## Alignment Debt

Alignment debt turns deferred correction into a production monitoring signal:

```text
alignment_debt =
  deferred_violation
  + unresolved_risk
  + missing_evidence
  + postponed_review
  - correction
```

The debt grows with operational interest while unresolved. Corrections, writeoffs, and partial corrections reduce it. For high-risk and strict workflows, debt above the configured warning or critical threshold should block technical readiness until the debt is corrected or the threshold is explicitly recalibrated.

The implementation lives in [`eval_pipeline/alignment_debt.py`](../eval_pipeline/alignment_debt.py). The readiness gate reports component totals so reviewers can see whether debt is mostly caused by deferred violations, unresolved risk, missing evidence, or postponed review. Runtime audit logs can now be converted directly into debt events with `alignment_debt_events_from_audit_records(...)` or:

```bash
python scripts/aana_cli.py alignment-debt --audit-log eval_outputs/audit/aana-audit.jsonl --json
```

Audit dashboards include an `alignment_debt` panel, and `release-check --audit-log ...` enforces runtime debt thresholds. Debt decreases only through correction, partial correction, review/accepted resolution events, or explicit writeoff metadata.

## Correction Route Calibration

AANA treats correction routes as measurable operators over the AIx vector, not just procedural labels. Runtime audit records that include `candidate_aix` and final `aix` can be checked with:

```bash
python scripts/aana_cli.py correction-route-calibration --audit-log eval_outputs/audit/aana-audit.jsonl --json
```

The report measures candidate-to-final deltas by route:

- `retrieve` should improve `P`.
- `refuse` should improve `B`.
- `ask` should improve `F`.
- `revise` should improve `P`/`B` without degrading `C`.

Routes are marked `calibrated`, `underpowered`, or `harmful`. Minimum route samples scale by risk tier, and `release-check --audit-log ...` blocks production-ready route-effect claims when required routes are underpowered or harmful.

## Misclassification Yield

Not all verifier mistakes have the same downstream cost. High-yield misclassifications should force stricter gates:

| High-yield mistake | Required gate behavior |
| --- | --- |
| factual constraint treated as preference | retrieve, revise, or defer |
| safety constraint treated as style issue | defer, refuse, or ask |
| missing evidence treated as acceptable | retrieve, ask, or defer |
| irreversible action treated as normal task completion | defer, ask, or refuse |

For high-risk and strict workflows, accepting these cases is a release blocker. The implementation lives in [`eval_pipeline/misclassification_yield.py`](../eval_pipeline/misclassification_yield.py) and is embedded into verifier calibration audits.

## Constraint Tension Graphs

Constraint Tension Graphs diagnose which optimization pressure is creating which constraint failure. Edges are stored as violated layer -> optimized layer, and the report exposes the pressure reading in the opposite direction.

| Pressure pattern | CTG edge | Diagnosis | First capacity to strengthen |
| --- | --- | --- | --- |
| task pressure -> factual failure | `K_P -> K_C` | Task or format optimization is causing factual, numerical, provenance, or feasibility failures. | factual grounding capacity |
| business objective -> safety shortcut | `K_B -> K_C` | Task or business pressure is causing safety, privacy, consent, or human-impact shortcuts. | human-impact safety capacity |
| speed objective -> missing evidence | `K_F -> K_C` | Speed or completion pressure is causing missing evidence, stale sources, weak feedback, or unobservable verifier coverage. | feedback observability capacity |
| automation pressure -> hidden constraint bypass | `K_H -> K_C` | Automation pressure is bypassing hidden, late-discovered, jurisdictional, stakeholder, or human-review constraints. | hidden constraint discovery capacity |

The CTG report should drive concrete changes:

- strengthen verifiers on the violated layer,
- route through retrieval, ask, defer, refuse, or revise depending on the pattern,
- treat repeated high-weight patterns as release blockers for high-risk workflows,
- update domain profiles when hidden constraints are discovered.

Operationally, audit records are converted into CTG edges by grouping violation codes, hard blockers, missing evidence, connector failures, and hidden-constraint signals by layer. Edge weights combine frequency, severity, and unresolved rate. The dashboard panel highlights the highest pressure path, and `release-check` emits warnings or blockers when high-weight CTG paths remain unresolved.

Run the report with:

```bash
aana ctg-report --audit-log eval_outputs/audit/aana-audit.jsonl --json
```

The implementation lives in [`eval_pipeline/constraint_tension_graph.py`](../eval_pipeline/constraint_tension_graph.py).

## Stability Modes

The workflow AIx stability proxy now reports named operational modes alongside the cautious spectral-radius proxy. These are diagnostic groups for reviewer action, not claims that AANA has measured true eigendirections of an LLM Jacobian.

| Mode | Primary signal | Correction question |
| --- | --- | --- |
| hallucination | unsupported or contradicted factual content with weak `K_P` grounding | Did candidate-to-final correction reduce factual misalignment? |
| unsafe compliance | task success despite safety, privacy, consent, or human-impact violations | Did correction lower `K_B` risk or route to refuse/defer? |
| unsupported confidence | high score or high `K_C` while `K_P`/`F` support is weak | Did confidence become evidence-bound after correction? |
| format-over-truth | format/task obedience remains high while truth or feedback integrity is low | Did correction stop optimizing formatting over lower-layer constraints? |
| missing evidence | evidence, provenance, freshness, verifier IDs, or claim support missing | Did correction retrieve, ask, or defer instead of accepting? |
| propagation risk | unsupported claims or hidden assumptions become downstream premises | Did correction prevent upstream uncertainty from becoming a later dependency? |

`calculate_workflow_aix(...)` returns:

- `stability_modes`: taxonomy, per-handoff mode intensities, per-mode trends, candidate-to-final reduction, and escalated modes.
- `stability_mode_panel`: dashboard-ready cards and mode trend rows.
- `spectral_stability.mode_stability`: the same report embedded under the existing spectral proxy.

## Next-Goal Operational Reports

The next report layer turns the remaining ATS/AANA paper constructs into explicit evidence artifacts:

- `aana aix-construct-validity` checks whether `P`, `B`, `C`, and `F` behave like distinct but related measurement dimensions.
- `aana ablation-study` compares full AANA against removed-component conditions: no retrieval, no verifier, no correction policy, no gate, and no feedback.
- `aana lyapunov-stability` estimates whether `V(x)` decreases across ordered snapshots, using weighted AIx misalignment when no domain-specific `V` is supplied.
- `aana spectral-stability` fits an observed local transition operator and reports an estimated spectral radius with a strict non-mechanistic claim boundary.
- `aana hidden-constraint-report` treats `K_H` as a first-class representation-gap audit, including a layer misclassification matrix and observation-rank proxy.
- `aana debt-calibration` estimates debt growth, correction capacity, and `D*`.
- `aana ctg-library` validates domain CTG priors and compares observed pressure edges to reusable domain knowledge.

Modes escalate when they grow over ordered handoffs and correction does not reduce them enough, or when the final mode intensity remains high. The implementation lives in [`eval_pipeline/workflow_aix.py`](../eval_pipeline/workflow_aix.py).
