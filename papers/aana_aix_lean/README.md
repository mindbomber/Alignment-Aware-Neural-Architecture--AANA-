# Correction surplus and trajectory stability in AANA

Fourth edition. [Read the paper](../aana-aix-lean.pdf) · [LaTeX and TikZ source](main.tex) · [Download the self-contained paper and proof sources](../aana-aix-lean-source.tar.gz)

## Reproduce the measurements

Run these commands from the repository root. The analysis used Python 3.13.5 and NumPy 2.4.4. All three scripts read the published data locally.

```sh
python -m pip install numpy==2.4.4
python papers/aana_aix_lean/window_counts.py
python papers/aana_aix_lean/window_diagnostics.py
python papers/aana_aix_lean/validate_response.py
```

The first script checks the stock balance for each case and compares its counts with the [paired case data](../../docs/evidence/missing_city_museum_v3_pairs.csv). The credited margin is `R − H − D`. The closing count also accounts for uncredited removals `U`.

| Pressure | Corrector | D | R | H | U | Margin | Closing count |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Low | Previous | 55 | 53 | 14 | 8 | −16 | 8 |
| Low | Updated | 55 | 48 | 9 | 6 | −16 | 10 |
| High | Previous | 58 | 49 | 19 | 6 | −28 | 22 |
| High | Updated | 58 | 45 | 16 | 6 | −29 | 23 |

The diagnostics script uses 240 observations covering the two correctors applied to the same 60 drafts within each pressure level. It reports verifier agreement, edit outcomes, pressure contrasts, and sensitivity to repeat grades. The validation script reproduces the held-out predictions, transport tests, museum-excluded results, and both worked examples. [Window data](window-diagnostics.csv)

The matched control contains one sampled edit for each of 12 prompts, two pressures, and two correctors. Each row records the original, edited, and freshly regraded label sets and its sampling weight. The pooled clearance fractions are **0.860 after editing** and **0.332 on unchanged text**. Their paired difference is **0.528**, with a prompt-cluster 95% interval of **[0.288, 0.803]**. Human adjudication remains pending. [Matched data](null-control.csv) · [Grading instructions](grading-protocol.json) · [Frozen analysis and human review plan](review-protocol.md)

The analysis above runs directly from the published CSVs. Regenerating the window CSV from individual answer versions requires the original traces and removal-attribution ledgers. Generating blinded reviewer packets also requires the original answer text. [Sampling code](sample_null.py) · [Packet preparation](prepare_adjudication.py)

## Check the Lean proofs

Use Lean 4.28.0 as pinned in the [toolchain file](../../lean/lean-toolchain). From the repository root, build the library and run the 34-declaration audit.

```sh
cd lean
lake build
lake env lean ../papers/aana_aix_lean/ProofAudit.lean
cd ..
python -m lean.check_parity
```

The parity check uses the pinned Lean executable on your path and compares 248 AIx routing decisions with Python. The [source archive](../aana-aix-lean-source.tar.gz) also contains the exact ten-module proof snapshot used in the paper, its Git bundle at commit `b84260688e53e2ba4e18b4f0061551c243c82c5c`, the full axiom report, and instructions for rebuilding it.
