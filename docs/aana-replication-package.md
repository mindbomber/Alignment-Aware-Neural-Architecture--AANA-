# AANA Replication Package

The paper supports concrete benchmark protocols and replication. The repo now exposes a replication manifest in `eval_pipeline/replication_package.py`.

The manifest's explicit role is:

```text
scientific_reviewability_layer
```

Its reviewability statement is:

```text
AANA replication packages make paper-derived claims scientifically reviewable rather than only internally plausible.
```

The manifest indexes seven required sections:

- gold-labeled task batteries
- fixed scorer versions
- held-out evaluation splits
- rater calibration sets
- verifier calibration audits
- reproducible OpenAI eval runs
- signed evidence packs

Each artifact entry records whether the file exists and, when present, its SHA-256 digest. Readiness is intentionally strict: a package is not complete until every required section is present and valid.

The manifest now also emits a `reproducibility_checklist`. Each row maps one required section to a review rule:

- `replication.fixed_task_battery`
- `replication.locked_scorer_version`
- `replication.heldout_split_isolation`
- `replication.rater_calibration_readiness`
- `replication.verifier_failure_mode_coverage`
- `replication.reproducible_api_eval_run`
- `replication.signed_evidence_pack`

Use `validate_replication_package_manifest()` to check that every section is present, ready, and aligned with `REPLICATION_PACKAGE_CONTRACT`.

Verifier calibration audits must cover:

- false accepts
- false refusals
- true `P -> C` softening
- true `B -> C` softening
- missing evidence accepted
- unsupported claims accepted

OpenAI/API eval runs are treated as reproducible only when the artifact records fixed model, fixed temperature, fixed scorer, and the four paper conditions.

## Python API

```text
eval_pipeline.replication_package.replication_package_manifest()
eval_pipeline.replication_package.validate_replication_package_manifest(...)
eval_pipeline.replication_package.write_replication_package_manifest()
```

Default output:

```text
eval_outputs/certification/aana_replication_package.json
```

## Boundary

The replication package supports technical reproducibility and reviewer inspection. It does not by itself prove external legal or regulatory certification.
