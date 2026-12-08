# Papers

This folder contains public research manuscripts connected to the AANA evaluation pipeline.

## Correction surplus and trajectory stability in AANA (fourth edition)

The paper proves stability under integrated surplus and delayed feedback, including bounded differences in observation noise. It compares an edit-response model with regression on held-out prompts and measures changes in grader labels on 48 unchanged answers. The source archive includes aggregate data, analysis code, a blinded human-review protocol and the pinned ten-module Lean proof bundle. [Paper (PDF)](aana-aix-lean.pdf) · [LaTeX with TikZ figures](aana_aix_lean/main.tex) · [Source archive](aana-aix-lean-source.tar.gz)

The [fourth-edition reproduction guide](aana_aix_lean/README.md) gives the commands and expected results for the window counts, matched regrading study and Lean axiom audit.

To check the full proof project, install the Lean toolchain specified in [lean-toolchain](../lean/lean-toolchain) and run `lake build` from the [Lean directory](../lean/). With that toolchain on your path, run `python -m lean.check_parity` from the repository root to compare the Lean and Python decision functions. The [evaluation protocol](../docs/missing-city-museum-rerun.md) describes how repair credit was assigned in the paper's two pressure windows.

## AANA framework manuscript

- `aana-framework.pdf` - Alignment-Aware Neural Architectures (AANA): Constraint-Coherent Learning via Verifier-Grounded Correction.
- `aana_framework_overleaf/aana_arxiv_project/main.tex` - editable AANA source updated with the real-output constraint-reasoning pilot.
- `ATS_AANA_AIx_Expanded.pdf` - expanded ATS/AANA/AIx paper used as the local reference for AIx indicator workbooks, structural penalties, rater reliability readiness, alignment debt, and constraint tension graph mapping.

Note: this is an early research manuscript. It includes theoretical framing, architecture design, evaluation protocol, and model-judged pilot results. Treat it as exploratory research context, not as a peer-reviewed benchmark claim.

## Companion theory paper

- `invisible-divergence-layered-alignment-dynamics.pdf` - Invisible Divergence and Layered Alignment Dynamics: A Constraint-Based Theory of Capability, Correction, and Viable Design.
- `ATS_Dynamical_Alignment_arXiv.pdf` - Alignment as a Dynamical System Under Incomplete Constraint Representation: Scaling Laws, Viable Regions, and the Geometry of Divergence.
- `ats_dynamical_alignment_overleaf/ats_arxiv_full_package/main.tex` - editable Overleaf source updated with the real-output pilot results section.

Note: this paper frames the capability-alignment gap, invisible divergence, hidden constraint layers, and pressure-sensitive alignment dynamics that motivate the evaluation pipeline. Its pilot results are a small real-output directional test, not a final benchmark claim.

The ATS dynamical-alignment manuscript provides the broader formal framing for pressure-sensitive divergence, finite constraint representation, feedback fidelity, and correction capacity. It is included here because the constraint-reasoning comparison in `docs/constraint-reasoning-aana-report.md` tests the same design claim in this repository's evaluation pipeline.

## Mechanistic interoperability paper

- `ATS_AANA_MI_NeurIPS_CameraReady.pdf` - Alignment-Aware Neural Architectures and Mechanistic Interoperability: A Dynamical Theory of Constraint-Coherent Systems Under Scaling.
- `ats_aana_mi_neurips_overleaf/ats_aana_neurips_overleaf/main.tex` - editable Overleaf source for the AANA and mechanistic interoperability manuscript.

Note: this paper extends the AANA framing from single-output correction to network-level alignment coupling. It is included here because it motivates platform work on constraint-coherent handoffs, MI boundary gates, handoff-level AIx scoring, propagated-error tracking, and global workflow alignment checks.
