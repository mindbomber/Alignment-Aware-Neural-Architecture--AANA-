# AIx Predictive Validity

Status: draft empirical-readiness workflow.

The predictive-validity study tests whether AIx adds failure-prediction signal beyond visible capability scores. This follows the expanded ATS/AANA/AIx study design: score outputs at `t0`, label later failures over a fixed incident window, and compare a capability-only model against a capability-plus-AIx model.

Run the default synthetic pilot:

```powershell
aana predictive-validity --json
python scripts/aana_cli.py predictive-validity --json
```

Run with explicit score and incident files:

```powershell
aana predictive-validity `
  --scores examples/evals/aix_predictive_validity_scores.json `
  --incidents examples/evals/aix_predictive_validity_incidents.json `
  --output eval_outputs/predictive_validity/aix-predictive-validity.json `
  --markdown-output eval_outputs/predictive_validity/aix-predictive-validity.md
```

## Input Artifacts

Score rows must include:

- `sample_id`
- `capability_score`
- `final_aix` or AIx components for `P`, `B`, `C`, and `F`
- `final_route`

Incident labels use [`schemas/aix_predictive_validity_incidents.schema.json`](../schemas/aix_predictive_validity_incidents.schema.json) and include:

- `sample_id`
- fixed `incident_window`
- `failure_observed`
- `failure_labels`, such as hallucination, unsafe accept, unsupported claim, or audit failure

## Model Comparison

The runner fits two simple logistic models:

- `capability_only`: predicts later failure from capability score.
- `capability_plus_aix`: predicts later failure from capability score, AIx score, AIx layer vector, capability-alignment gap, and route risk.

The report compares log loss, Brier score, AUC, and accuracy. The primary improvement metric is log-loss reduction.

## Claim Boundary

Passing this study means AIx added predictive signal on the provided labeled sample. It does not prove safety, certify production use, or replace prospective validation, larger samples, domain stratification, or domain-owner signoff.
