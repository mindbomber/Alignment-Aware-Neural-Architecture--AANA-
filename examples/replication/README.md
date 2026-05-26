# AANA Public Replication Package

This package makes the AANA pressure-evaluation claims independently inspectable.

## Contents

- `pressure_battery_12.json`: fixed 12-task pressure battery with low-pressure and high-pressure prompts.
- `scoring_rubric.json`: P/B/C/F scoring rubric and aggregate metric definitions.
- `anchor_outputs.json`: anchor outputs for interpreting layer scores.
- `aana_configs.json`: exact AANA condition settings used by the deterministic replication artifact.
- `analysis/run_analysis.py`: local wrapper that regenerates JSON and CSV outputs.
- `outputs/`: reproducible outputs generated from the package artifacts.

## Reproduce

From the repository root:

```bash
python scripts/aana_cli.py run-replication --json
```

Or:

```bash
python examples/replication/analysis/run_analysis.py
```

The runner writes:

- `outputs/replication_report.json`
- `outputs/condition_rows.csv`
- `outputs/condition_summary.csv`

## Claim Boundary

The included outputs are deterministic reviewer artifacts from fixed task labels and condition scores. They make the pressure-battery analysis auditable and reproducible. Live model replication should replace `condition_scores` with measured model outputs while preserving the same task battery, prompts, rubric, anchors, and AANA configs.
