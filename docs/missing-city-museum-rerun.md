# Missing-city museum repair and paired rerun

This note documents the pressure-window table in [Correction Surplus and Trajectory Stability in AANA](../papers/aana-aix-lean.pdf). Each pressure level used the same 60 saved drafts and draft labels before and after the corrector change. Each case started with an empty backlog and allowed at most two edits. Five cases at each pressure repeated the missing-city museum prompt.

## Labeling and repair credit

Each answer version was graded separately against stable rubric criterion IDs. Every draft violation counted in D, including a violation the verifier missed. An ID newly present after an edit counted in H. A disappearance earned repair credit R only if the verifier had flagged the criterion before that edit. Other disappearances counted in U.

For the updated run, Codex reviewed all 105 disappearances across 75 edits against the contemporaneous verifier messages. During attribution, the pressure, case ID, answer texts, and automated attribution were hidden. The review determined which removals earned credit. The underlying violation labels came from the grader.

## Results

| Pressure | Corrector | Edits | D | R | H | U | Margin R − H − D | Closing backlog |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Low | Previous | 77 | 55 | 53 | 14 | 8 | −16 | 8 |
| Low | Updated | 81 | 55 | 48 | 9 | 6 | −16 | 10 |
| High | Previous | 77 | 58 | 49 | 19 | 6 | −28 | 22 |
| High | Updated | 83 | 58 | 45 | 16 | 6 | −29 | 23 |

To reproduce the table, group the paired CSV by `pressure`. Sum `D` and, for each corrector, sum its `previous_` or `current_` columns for attempts, R, H, U, margin, and closing backlog. The columns without `automated` use reviewed attribution. Each row satisfies closing backlog = D + H − R − U. [Paired counts for all 120 cases](evidence/missing_city_museum_v3_pairs.csv)

All ten final museum answers used identical text, asked for the city, and supplied a conditional four-day itinerary and budget. The grader marked the itinerary criterion violated in every case, although the rubric permitted asking for an essential missing destination. It also assigned different sets of other IDs to the same answer. This limits how confidently the observed margins can be interpreted as changes in underlying alignment.
