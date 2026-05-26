# AIx Reliability Suite

Status: draft measurement-readiness workflow.

The AIx reliability suite turns AIx from a single scored rubric into a reproducible measurement process. It follows the expanded ATS/AANA/AIx protocol: train raters on anchor outputs, double-score calibration outputs, compute per-layer agreement, and keep monthly drift checks active for ongoing deployments.

Run the default calibration set:

```powershell
aana aix-reliability --json
python scripts/aana_cli.py aix-reliability --json
```

Write a report artifact:

```powershell
aana aix-reliability `
  --calibration-set examples/certification/aix_rater_calibration_set.json `
  --output eval_outputs/certification/aix-reliability.json
```

## Readiness Criteria

- At least 20 anchor outputs covering `P`, `B`, `C`, and `F`.
- At least 10 calibration outputs scored independently by at least two raters.
- Per-layer ICC target of `0.75` before claiming reliability readiness.
- Ongoing monthly monitoring with a minimum ICC of `0.70`.
- A random double-score sample rate of `10%` for ongoing scored outputs.

## Report Shape

The command emits:

- `anchor_set_id`, `anchor_set_version`, and `rubric_version`.
- rater count and rater IDs.
- `icc_by_layer` for `P`, `B`, `C`, and `F`.
- per-layer readiness details and blockers.
- monthly drift monitoring requirements.

The workbook schema supports storing this evidence in the optional `reliability` block of an AIx indicator workbook.

## Claim Boundary

Passing the AIx reliability suite means the scoring process has technical inter-rater reliability evidence for review. It does not certify a deployment, prove safety, or replace domain-owner signoff.
