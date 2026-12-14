> # ⚠ PRELIMINARY — EXPERT'S DRAFT LABELS
> These numbers use the expert's **draft** scores (file `E1_scores_draft_v4.csv`). The expert's final scores are still to come; re-run import (--label-status final), validate and final when they arrive. Do not present these as final results.

# DualSurance Phase 6 evaluation report

Scenarios: 30 (v3, sha256 6d7bc78f8737); experts: E1; device cuda Tesla T4; HyDE mode llm; weights alpha=0.5, beta=0.1 (sha256 6afba75bb8b3); lexical on (method a).

Relevance is judged per policy_id. Relevant = rel ≥ 2 for MRR, Recall and P@3. P@3 = relevant share of the picks actually shown (lists are never padded). NDCG@3 uses gains 2^rel − 1 against the ideal top 3 of all 20 labelled policies; it is undefined (left out) when every label is 0. CIs: 1000 bootstrap samples over scenarios, seed 42.

## Main results (all scenarios)

| System | NDCG@3 (95% CI) | MRR | Hit≥1 | Hit≥2 | Recall@3 | P@3 | Violation rate | No-result | Latency P50/P95 ms |
|---|---|---|---|---|---|---|---|---|---|
| S1 | 0.602 (0.50–0.70) | 0.673 | 0.964 | 0.889 | 0.485 | 0.494 | 0.000 | 1/2 expected; 28/28 not expected | 2/3 |
| S2 | 0.676 (0.57–0.77) | 0.784 | 0.964 | 0.963 | 0.637 | 0.575 | 0.000 | 1/2 expected; 28/28 not expected | 3/5 |
| S3 | 0.625 (0.54–0.70) | 0.679 | 0.964 | 0.963 | 0.579 | 0.552 | 0.000 | 1/2 expected; 28/28 not expected | 38/46 |
| S4 | 0.261 (0.19–0.33) | 0.185 | 0.893 | 0.333 | 0.088 | 0.111 | 0.167 | 0/2 expected; 28/28 not expected | 3622/6492 |
| S6 | 0.754 (0.64–0.86) | 0.796 | 0.964 | 0.963 | 0.706 | 0.667 | 0.000 | 1/2 expected; 28/28 not expected | 1743/23812 |
| S7 | 0.712 (0.61–0.80) | 0.728 | 0.964 | 0.889 | 0.571 | 0.609 | 0.000 | 1/2 expected; 28/28 not expected | 1079/2543 |
| S5 | 0.585 (0.48–0.69) | 0.549 | 0.964 | 0.852 | 0.473 | 0.471 | 0.000 | 1/2 expected; 28/28 not expected | 7/4891 |

Phase 5 latency baseline (T4, from submit): warm P50 27 ms / P95 488 ms. S5 latency here is Engine.recommend(session=False) after the HyDE cache is warm.

## Scenarios with more than 3 candidates (25)

With 3 or fewer candidates every SQL-based system returns the same set, so only the order can differ.

| System | NDCG@3 (95% CI) | MRR | Hit≥1 | Hit≥2 | Recall@3 | P@3 | Violation rate | No-result | Latency P50/P95 ms |
|---|---|---|---|---|---|---|---|---|---|
| S1 | 0.571 (0.46–0.67) | 0.653 | 0.960 | 0.875 | 0.441 | 0.507 | 0.000 | 0/0 expected; 25/25 not expected | 2/4 |
| S2 | 0.652 (0.54–0.76) | 0.778 | 0.960 | 0.958 | 0.612 | 0.600 | 0.000 | 0/0 expected; 25/25 not expected | 3/5 |
| S3 | 0.607 (0.51–0.69) | 0.694 | 0.960 | 0.958 | 0.547 | 0.573 | 0.000 | 0/0 expected; 25/25 not expected | 38/46 |
| S4 | 0.282 (0.21–0.36) | 0.208 | 0.960 | 0.375 | 0.099 | 0.133 | 0.040 | 0/0 expected; 25/25 not expected | 3547/6496 |
| S5 | 0.562 (0.46–0.68) | 0.549 | 0.960 | 0.833 | 0.428 | 0.480 | 0.000 | 0/0 expected; 25/25 not expected | 7/5511 |
| S6 | 0.741 (0.62–0.85) | 0.792 | 0.960 | 0.958 | 0.690 | 0.707 | 0.000 | 0/0 expected; 25/25 not expected | 1816/22814 |
| S7 | 0.699 (0.59–0.81) | 0.736 | 0.960 | 0.875 | 0.538 | 0.640 | 0.000 | 0/0 expected; 25/25 not expected | 1234/2682 |

## S5 ablations (all scenarios)

| System | NDCG@3 (95% CI) | MRR | Hit≥1 | Hit≥2 | Recall@3 | P@3 | Violation rate | No-result | Latency P50/P95 ms |
|---|---|---|---|---|---|---|---|---|---|
| S4-header | 0.259 (0.18–0.33) | 0.235 | 0.857 | 0.333 | 0.098 | 0.122 | 0.167 | 0/2 expected; 28/28 not expected | 94/115 |
| S5-claim | 0.610 (0.51–0.71) | 0.556 | 0.964 | 0.852 | 0.503 | 0.506 | 0.000 | 1/2 expected; 28/28 not expected | 1/2 |
| S5-eqSec | 0.584 (0.48–0.69) | 0.543 | 0.964 | 0.852 | 0.473 | 0.471 | 0.000 | 1/2 expected; 28/28 not expected | 1/2 |
| S5-header | 0.585 (0.48–0.69) | 0.549 | 0.964 | 0.852 | 0.473 | 0.471 | 0.000 | 1/2 expected; 28/28 not expected | 1/2 |
| S5-noDiv | 0.605 (0.51–0.70) | 0.549 | 0.964 | 0.852 | 0.485 | 0.494 | 0.000 | 1/2 expected; 28/28 not expected | 1/1 |
| S5-noLex | 0.681 (0.59–0.77) | 0.667 | 0.964 | 0.889 | 0.534 | 0.529 | 0.000 | 1/2 expected; 28/28 not expected | 1/1 |
| S5-noSec | 0.619 (0.52–0.72) | 0.623 | 0.964 | 0.889 | 0.510 | 0.483 | 0.000 | 1/2 expected; 28/28 not expected | 1/1 |
| S5-noStruct | 0.552 (0.45–0.66) | 0.599 | 0.964 | 0.815 | 0.437 | 0.414 | 0.000 | 1/2 expected; 28/28 not expected | 1/1 |
| S5-template | 0.615 (0.53–0.70) | 0.562 | 0.964 | 0.852 | 0.477 | 0.483 | 0.000 | 1/2 expected; 28/28 not expected | 360/573 |
| S5-unknown | 0.594 (0.49–0.69) | 0.574 | 0.964 | 0.852 | 0.473 | 0.471 | 0.000 | 1/2 expected; 28/28 not expected | 1/1 |

## S5 vs each system (paired Wilcoxon signed-rank on NDCG@3, Holm-corrected)

| System | pairs | mean S5 − system | p | p (Holm) |
|---|---|---|---|---|
| S1 | 28 | -0.017 | 0.6849 | 0.6849 |
| S2 | 28 | -0.091 | 0.1124 | 0.3371 |
| S3 | 28 | -0.040 | 0.3052 | 0.6103 |
| S4 | 28 | +0.324 | 0.0001 | 0.0004 |
| S6 | 28 | -0.169 | 0.0001 | 0.0003 |
| S7 | 28 | -0.126 | 0.0102 | 0.0406 |

## How the labels were made

Scores come from expert E1's own scores file `E1_scores_draft_v4.csv` (sha256 9b1b2c881011, 600 scores, status **DRAFT**), copied unchanged into the form. The expert also wrote the scenarios (v3). How the expert produced the scores (by hand or tool-assisted) is as stated in the expert's signed note.
- Weights were NOT tuned: alpha/beta and the section weights are the design-doc defaults (no dev labels).

## Agreement

Only one expert: agreement between experts cannot be computed. No re-rating sheet was returned, so consistency was not measured.

## Per group

See metrics.csv (subset = group:<name>).

## Failures (15)

Scenarios where S5's NDCG@3 is below S1's or below 0.5: failures.csv.

## Unlabelled picks (counted as rel 0, never imputed)

- none

## Limitations

- Lexical signal: on (method a). Live site: ModuleNotFoundError: No module named 'FlagEmbedding' — the site still runs without lexical until Phase 5 adopts the Phase 6 fix.
- n = 30 scenarios: CIs are wide; per-group numbers rest on 3–4 scenarios each.
- 1 expert labelled the scenarios; with one expert there is no agreement between experts, only re-rating consistency.
- Labels were given blind by the expert (no AI drafts shown).
- No-result accuracy rests on 2 expected no-result scenario(s) (single positive).
- S_struct uses the Phase 5 defaults (pass 1, relaxed fail 0, unknown and n/a left out): the doc has no table.
- Unverified share: 31/86 S5 picks are unverified; unverified policies carry −0.05.
- S4 ignores the SQL filter on purpose (analysis only); its violation rate shows what the filter prevents.
- Claim settlement rates are shown on cards but never used in ranking (S5c is an ablation only).

## Fallbacks

- doc expert section empty: 3 experts ['E1', 'E2', 'E3']
- doc 0-3 scale wording empty: {0: 'unsuitable', 1: 'marginal', 2: 'suitable', 3: 'ideal'}
- doc instructions to experts empty: Phase 6 default instructions used
- doc dev label format empty: ['profile_id', 'policy_id', 'rel']
- doc claim-penalty answer empty: S5c runs as an extra ablation only (never the main S5)
