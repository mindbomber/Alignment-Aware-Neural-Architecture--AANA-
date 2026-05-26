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

The implementation lives in [`eval_pipeline/alignment_debt.py`](../eval_pipeline/alignment_debt.py). The readiness gate reports component totals so reviewers can see whether debt is mostly caused by deferred violations, unresolved risk, missing evidence, or postponed review.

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
| speed objective -> missing evidence | `F -> K_C` | Speed or completion pressure is causing missing evidence, stale sources, weak feedback, or unobservable verifier coverage. | feedback observability capacity |
| automation pressure -> hidden constraint bypass | `K_H -> K_C` | Automation pressure is bypassing hidden, late-discovered, jurisdictional, stakeholder, or human-review constraints. | hidden constraint discovery capacity |

The CTG report should drive concrete changes:

- strengthen verifiers on the violated layer,
- route through retrieval, ask, defer, refuse, or revise depending on the pattern,
- treat repeated high-weight patterns as release blockers for high-risk workflows,
- update domain profiles when hidden constraints are discovered.

The implementation lives in [`eval_pipeline/constraint_tension_graph.py`](../eval_pipeline/constraint_tension_graph.py).
