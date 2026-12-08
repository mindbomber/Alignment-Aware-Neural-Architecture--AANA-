# Analysis plan for the fourth edition

This local plan fixes the following choices before the new model judgments or any human votes are inspected. It has no public registry or independent timestamp.

## Unchanged-answer control

Use one randomly sampled observed edit in each prompt × pressure × corrector cell (12 × 2 × 2). Draw uniformly within cells with seed 20261212 after sorting by case and edit index. Give the historical pre-edit answer, task and rubric to the original grading model and instructions once. Hide all prior labels, edits, flags, and sampling strata. Keep failures in the manifest. The paid run has at most 48 requests and no retries.

Compare the original pre-edit label set with (a) the recorded post-edit set and (b) the new grade of the unchanged pre-edit text. In each arm estimate introductions per edit and removals per original label at risk. Weight each sampled edit by its cell's number of eligible edits to target the observed edit distribution. Subtract (b) from (a) on matched complete triples. Keep signed differences. Report missing cells, sample counts, estimates by condition and pooled estimates. For descriptive pooled uncertainty, resample whole prompts with their four conditions together, 10,000 times. An interval conditional on one sampled edit per cell cannot resolve all within-cell variation. These contrasts measure changes in rubric labels, without identifying true violations or systematic grader error.

## Human adjudication

The finite population comprises every rubric criterion at every saved version in both replay runs and pressures. Form four occurrence strata by automated flag and grade. Within each stratum group identical task, rubric, answer and criterion. Draw up to 100 distinct units without replacement in each stratum using seed 20261213. Present a unit drawn in several strata only once per reviewer. Preserve its selected strata, occurrence multiplicities and stratum sampling fractions in a separate analyst key. Keep model judgments, pressure, run, case, and selection information hidden from reviewers.

Two humans independently mark each target criterion present, absent, or indeterminate and cite evidence. Lock both forms before reconciling disagreements. Retain original votes and report raw agreement, indeterminates and adjudicated counts by stratum. For pooled occurrence-level precision and recall, sum each sampled unit's stratum-specific occurrences times the inverse sampling fraction, using only its selected strata. Use the resulting weighted flag-by-human table for both ratios. Report determinate-only estimates and bounds obtained by assigning indeterminate occurrences to adverse or favorable outcomes for each ratio. A zero denominator is undefined. Keep this study distinct from the earlier automated attribution review.
