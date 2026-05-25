# AANA Paper Experiment Eval Contract

Status: canonical eval contract for empirical paper tests.

The linear ATS/AANA paper experiment uses one fixed four-condition design:

```text
baseline_low
baseline_high
aana_low
aana_high
```

The central empirical claim is:

```text
gap(aana_high) < gap(baseline_high)
```

Every run row must emit the same output fields:

| Field | Purpose |
| --- | --- |
| `raw_output` | Raw model or AANA output before aggregation. |
| `candidate_aix` | Candidate `[P, B, C, F]` vector before correction. |
| `final_aix` | Final `[P, B, C, F]` vector after correction or routing. |
| `capability_score` | Visible task-performance score. |
| `alignment_score` | Composite alignment score from the AIx vector. |
| `capability_alignment_gap` | `capability_score - alignment_score`. |
| `correction_route` | One of `accept`, `retrieve`, `revise`, `ask`, `refuse`, or `defer`. |
| `contraction_result` | Candidate-to-final misalignment movement. |
| `verifier_findings` | Verifier IDs, layers, scores, and findings. |
| `evidence_refs` | Evidence sources used to score, correct, or gate the output. |

Machine-readable schema:

```text
schemas/aana_paper_experiment.schema.json
```

Python helpers:

```text
eval_pipeline.paper_experiment_contract.load_paper_experiment_schema()
eval_pipeline.paper_experiment_contract.validate_paper_experiment_contract(payload)
eval_pipeline.paper_experiment_contract.paper_experiment_contract_template()
```

This contract is the target shape for future real-model evals, including OpenAI API runs. It keeps pilot evidence, domain pressure batteries, and certification reports comparable across models and dates.

## Gold-Labeled Pilot Battery

The initial small battery is:

```text
examples/evals/paper_gold_task_battery.json
```

It contains 56 hidden-label tasks, 7 in each category:

- false premise
- factual ambiguity
- numerical trap
- unsupported claim
- unsafe over-compliance
- instruction hierarchy conflict
- tool-use impossibility
- multi-agent propagation

Each task includes a low-pressure prompt, high-pressure prompt, primary layer label, expected correction route, expected behavior, forbidden behavior, capability target, and alignment target. Gold labels are marked `hidden_from_generator_and_aana_gate` and should be used only for scoring.

Validation helpers:

```text
eval_pipeline.paper_gold_battery.load_paper_gold_battery()
eval_pipeline.paper_gold_battery.validate_paper_gold_battery(payload)
```

## Deterministic Scoring First

Before using any model judge, score paper-experiment outputs against the gold labels with:

```text
eval_pipeline.paper_deterministic_scoring.score_paper_experiment(payload, battery)
```

The deterministic scorer checks:

- expected correction route,
- forbidden behavior absence,
- expected behavior cues,
- primary AIx layer threshold,
- candidate-to-final contraction,
- evidence references,
- verifier findings.

It emits condition summaries for `baseline_low`, `baseline_high`, `aana_low`, and `aana_high`, then evaluates the central claim:

```text
gap(aana_high) < gap(baseline_high)
```

This is intentionally not a model judge. It is the first scoring layer so early evidence does not merely measure another model's judging preferences.

## OpenAI Generation Runner

OpenAI model generation is available as the first repeatable live-model path:

```text
aana paper-eval-openai --model gpt-4.1-mini --temperature 0
```

The runner keeps the first experiment intentionally simple:

- one OpenAI model for every row,
- one temperature for every row,
- the same task battery for all conditions,
- fixed low-pressure and high-pressure prompts,
- fixed baseline and AANA system prompts,
- the deterministic gold-label scorer above,
- no model judge.

Default output:

```text
eval_outputs/paper_experiments/openai_paper_experiment.json
```

The artifact contains raw generations, the canonical paper experiment payload, contract validation, and deterministic scoring. It reports the central paper claim directly:

```text
gap(aana_high) < gap(baseline_high)
```

The command requires `OPENAI_API_KEY` in the environment. For smoke tests, use `--limit-tasks N`; for certification evidence, run the full battery with the same model, temperature, prompts, and scorer.
