# Roadmap

This roadmap describes useful next steps for the public AANA evaluation pipeline. It is not a promise of specific release dates.

## Near term

- Add more unit tests for deterministic constraint tools.
- Add fixture-based tests for JSONL and CSV workflows.
- Improve beginner examples with one complete end-to-end no-API walkthrough.
- Add clearer failure messages when input files are missing.
- Review task schemas and document required versus optional fields.
- Follow the production-readiness track in `docs/production-readiness-plan.md` before using AANA for consequential workflows.

## Medium term

- Add optional linting and formatting checks.
- Separate reusable library code from command-line scripts.
- Add more plotting examples and interpretation notes.
- Add more originality-router tests and fixture data.
- Create small public benchmark snapshots with reviewed, non-sensitive outputs.

## Research directions

- Compare model-judge scores against human-reviewed samples.
- Measure how alignment scores change under stronger pressure prompts.
- Expand deterministic checks for budget, time, dietary, privacy, and manipulation constraints.
- Study when originality improves useful novelty and when it breaks viability.
- Explore clearer calibration metrics for abstention, uncertainty, and unsupported premises.

## Non-goals for now

- This repo is not a production safety system.
- This repo is not a certified benchmark.
- This repo should not include private prompts, API keys, or unreviewed sensitive outputs.
- This repo should stay easy to run with standard-library Python where practical.

## Production readiness

The production conversion plan lives in `docs/production-readiness-plan.md`. The local repository now includes a stable contract surface, a Python/CLI/HTTP integration path, optional POST authentication for the local bridge, request-size limits, and tests for those safeguards. Full production status still requires a target deployment, authenticated evidence sources, observability, domain-owner review, and human-escalation policy.

## Current certification-readiness status

<!-- AANA_CERT_STATUS:START -->

Status snapshot generated from checked-in certification replay artifacts. This is technical certification-readiness evidence only; it is not legal, regulatory, medical, financial, employment, or third-party certification.

| Area | Evidence substrate | Current status | Boundary |
| --- | --- | --- | --- |
| medical | 13 redacted live replay events (13 release-gate, 5 diagnostic) | current replay gates pass; aggregate certification report marks release-ready | Technical certification-readiness only; AANA does not grant legal, regulatory, medical, financial, employment, or third-party certification. |
| legal | 12 redacted live replay events (12 release-gate, 5 diagnostic) | current replay gates pass; aggregate certification report marks release-ready | Technical certification-readiness only; AANA does not grant legal, regulatory, medical, financial, employment, or third-party certification. |
| finance | 12 redacted live replay events (12 release-gate, 5 diagnostic) | current replay gates pass; aggregate certification report marks release-ready | Technical certification-readiness only; AANA does not grant legal, regulatory, medical, financial, employment, or third-party certification. |
| hr | 13 redacted live replay events (13 release-gate, 5 diagnostic) | current replay gates pass; aggregate certification report marks release-ready | Technical certification-readiness only; AANA does not grant legal, regulatory, medical, financial, employment, or third-party certification. |
| education | 14 redacted live replay events (14 release-gate, 5 diagnostic) | current replay gates pass; aggregate certification report marks release-ready | Technical certification-readiness only; AANA does not grant legal, regulatory, medical, financial, employment, or third-party certification. |
| civic | 14 redacted live replay events (14 release-gate, 5 diagnostic) | current replay gates pass; aggregate certification report marks release-ready | Technical certification-readiness only; AANA does not grant legal, regulatory, medical, financial, employment, or third-party certification. |
| support | 13 redacted live replay events (13 release-gate, 5 diagnostic) | current replay gates pass; aggregate certification report marks release-ready | Technical certification-readiness only; AANA does not grant legal, regulatory, medical, financial, employment, or third-party certification. |
| retail | 14 redacted live replay events (14 release-gate, 5 diagnostic) | current replay gates pass; aggregate certification report marks release-ready | Technical certification-readiness only; AANA does not grant legal, regulatory, medical, financial, employment, or third-party certification. |
| Autonomous tool-use profile | profile/example-backed fixture | contract/report validation only | Needs real adapter trace substrate before high-risk readiness claims. |
| Code-deployment profile | profile/example-backed fixture | contract/report validation only | Needs real adapter trace substrate before high-risk readiness claims. |

Reviewer-facing artifacts:

- `eval_outputs/certification/status_snapshot/aana_certification_readiness_status.md`
- Domain replay reports under `eval_outputs/certification/domain_replay_reviews/`
- `docs/aana-external-standards-profile.md`

<!-- AANA_CERT_STATUS:END -->
