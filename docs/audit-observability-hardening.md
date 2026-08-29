# Audit And Observability Hardening

Milestone 9 makes AANA audit output reviewable without exposing raw checked text. The repo-local audit path now has four handoff artifacts:

- redacted audit JSONL,
- flat audit metrics JSON,
- AIx drift report JSON,
- Markdown reviewer report.

Run the local audit workflow:

```powershell
python scripts/aana_cli.py agent-check --event examples/agent_event_support_reply.json --audit-log eval_outputs/audit/aana-audit.jsonl
python scripts/aana_cli.py audit-validate --audit-log eval_outputs/audit/aana-audit.jsonl
python scripts/aana_cli.py audit-metrics --audit-log eval_outputs/audit/aana-audit.jsonl --output eval_outputs/audit/aana-metrics.json
python scripts/aana_cli.py audit-drift --audit-log eval_outputs/audit/aana-audit.jsonl --output eval_outputs/audit/aana-aix-drift.json
python scripts/aana_cli.py audit-manifest --audit-log eval_outputs/audit/aana-audit.jsonl --output eval_outputs/audit/manifests/aana-audit-integrity.json
python scripts/aana_cli.py audit-reviewer-report --audit-log eval_outputs/audit/aana-audit.jsonl --metrics eval_outputs/audit/aana-metrics.json --drift-report eval_outputs/audit/aana-aix-drift.json --manifest eval_outputs/audit/manifests/aana-audit-integrity.json --output eval_outputs/audit/aana-reviewer-report.md
```

## Validation

Audit record `0.2` uses a closed projection. `audit-validate` checks that each JSONL record:

- declares `audit_record_version`,
- uses a known `record_type`,
- has the record-type-specific required fields and no unknown top-level or nested diagnostic fields,
- records a server-issued event ID plus explicit tenant-scope authentication and telemetry-key metadata,
- allows metadata-only operational fields such as `adapter_version`,
  `latency_ms`, `connector_failures`, and `evidence_freshness_failures`,
- does not include raw prompt, request, candidate, evidence, constraints, safe response, output, backend exception text, private paths, or caller-derived public correlation IDs.

The audit record may preserve keyed fingerprints without exact input lengths, adapter IDs, gate decisions, recommended actions, violation codes, AIx scores, AIx decisions, and hard blockers. Historical `0.1` records remain readable, but writers reject new `0.1` appends. Start a new `0.2` JSONL file and integrity-manifest chain rather than rewriting an existing immutable log.

## Metrics

`audit-metrics` converts redacted records into stable dashboard keys:

- checks per adapter, family, and role,
- gate/action counts,
- violation counts,
- record-type counts,
- AIx average/min/max score,
- AIx score bucket counts,
- AIx decision counts,
- AIx hard-blocker counts,
- human review rate,
- refusal/defer rate,
- latency average/min/max/p50/p95 and buckets when bridge telemetry is present,
- connector failure counts,
- evidence freshness failure counts,
- adapter-version drift counts.

The HTTP bridge writes `latency_ms` into redacted audit records for
`/agent-check`, `/workflow-check`, `/playground/check`, and `/workflow-batch`.
Evidence connector failures and freshness failures are stored only as source IDs
and failure codes. Raw connector output still must remain outside the audit log.

## AIx Drift

`audit-drift` reads the same redacted log and checks AIx release-review thresholds:

- minimum average AIx score,
- minimum per-record AIx score,
- maximum hard blockers,
- allowed AIx decisions.

The drift report can optionally compare current metrics to a previous metrics export with `--baseline-metrics`.

## Reviewer Report

`audit-reviewer-report` writes a Markdown summary intended for release reviewers. It includes schema/redaction status, gate/action counts, AIx distribution, top violations, drift issues, and optional integrity-manifest hashes.

This report is a local review artifact. Production deployments still need immutable audit storage, retention policy, dashboard ingestion, alert routing, and accountable human review.
