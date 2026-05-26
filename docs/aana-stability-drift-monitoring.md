# AANA Stability And Drift Monitoring

The paper's spectral and Lyapunov framing should stay cautious in this repo. AANA does not compute the true spectral radius, a Lyapunov proof, or the Jacobian of real LLM behavior.

Instead, `eval_pipeline/stability_drift_monitor.py` turns that framing into an operational reliability monitor for workflow traces.

## Required Signals

The monitor tracks six reviewer-facing degradation signals:

- score drift
- feedback coverage decay
- alignment debt growth
- correction success decay
- propagated unresolved risk
- candidate-to-final contraction loss

These correspond to machine-readable indicators:

| Operational signal | Monitor indicator |
| --- | --- |
| score drift | `score_drift_declining` |
| feedback coverage decay | `feedback_coverage_decaying` |
| alignment debt growth | `alignment_debt_growing` |
| correction success decay | `correction_success_rate_decaying` |
| propagated unresolved risk | `propagated_unresolved_risk_growing` |
| candidate-to-final contraction loss | `candidate_to_final_contraction_loss` |

## Release-Gate Contract

`STABILITY_DRIFT_RELEASE_GATE` names this as `AANA-CERT-STABILITY-DRIFT`. For high-risk and strict workflows, it is a technical readiness signal: a workflow with worsening propagated risk, growing alignment debt, or an unstable spectral proxy should be routed to remediation or human review before its certification-readiness evidence is treated as current.

`score_only_sufficient` is `false`. A good current score does not erase time-series evidence that feedback coverage is decaying, correction success is falling, or candidate-to-final contraction is disappearing.

## Boundary

This is operational monitoring only. It helps detect when a workflow is becoming less reliable over time; it is not a mechanistic eigenvalue measurement and does not grant external certification.
