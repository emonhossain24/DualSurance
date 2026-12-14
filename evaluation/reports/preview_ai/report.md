> # ⚠ PREVIEW — NOT EXPERT RESULTS
> The labels behind these numbers are **AI drafts (Claude)**, not expert scores. Use this only to look at the pipeline. The real results come from `--mode final` after the expert's form is in `labels/returns/`, and are written to `reports/report.md`.

# DualSurance Phase 6 evaluation report

Scenarios: 30 (v2, sha256 1d2a58451a77); experts: AI-draft (Claude) — PREVIEW; device cuda Tesla T4; HyDE mode llm; weights alpha=0.5, beta=0.1 (sha256 aa46da8c1ecb); lexical on (method a).

Relevance is judged per policy_id. Relevant = rel ≥ 2 for MRR, Recall and P@3. P@3 = relevant share of the picks actually shown (lists are never padded). NDCG@3 uses gains 2^rel − 1 against the ideal top 3 of all 20 labelled policies; it is undefined (left out) when every label is 0. CIs: 1000 bootstrap samples over scenarios, seed 42.

## Main results (all scenarios)

| System | NDCG@3 (95% CI) | MRR | Hit≥1 | Hit≥2 | Recall@3 | P@3 | Violation rate | No-result | Latency P50/P95 ms |
|---|---|---|---|---|---|---|---|---|---|
| S1 | 0.547 (0.46–0.63) | 0.632 | 1.000 | 0.897 | 0.386 | 0.540 | 0.000 | 1/1 expected; 29/29 not expected | 3/5 |
| S2 | 0.532 (0.44–0.64) | 0.690 | 1.000 | 0.828 | 0.394 | 0.517 | 0.000 | 1/1 expected; 29/29 not expected | 2/5 |
| S3 | 0.523 (0.43–0.61) | 0.557 | 1.000 | 0.897 | 0.385 | 0.517 | 0.000 | 1/1 expected; 29/29 not expected | 35/46 |
| S4 | 0.425 (0.32–0.53) | 0.500 | 0.897 | 0.690 | 0.210 | 0.378 | 0.167 | 0/1 expected; 29/29 not expected | 2818/4554 |
| S6 | 0.774 (0.69–0.85) | 0.891 | 1.000 | 0.966 | 0.505 | 0.724 | 0.000 | 1/1 expected; 29/29 not expected | 931/28641 |
| S7 | 0.704 (0.62–0.79) | 0.799 | 1.000 | 0.966 | 0.485 | 0.644 | 0.000 | 1/1 expected; 29/29 not expected | 1763/3769 |
| S5 | 0.554 (0.46–0.65) | 0.678 | 1.000 | 0.931 | 0.412 | 0.563 | 0.000 | 1/1 expected; 29/29 not expected | 8/15 |

Phase 5 latency baseline (T4, from submit): warm P50 27 ms / P95 488 ms. S5 latency here is Engine.recommend(session=False) after the HyDE cache is warm.

## Scenarios with more than 3 candidates (24)

With 3 or fewer candidates every SQL-based system returns the same set, so only the order can differ.

| System | NDCG@3 (95% CI) | MRR | Hit≥1 | Hit≥2 | Recall@3 | P@3 | Violation rate | No-result | Latency P50/P95 ms |
|---|---|---|---|---|---|---|---|---|---|
| S1 | 0.497 (0.41–0.58) | 0.618 | 1.000 | 0.875 | 0.303 | 0.500 | 0.000 | 0/0 expected; 24/24 not expected | 3/5 |
| S2 | 0.468 (0.36–0.58) | 0.646 | 1.000 | 0.792 | 0.314 | 0.472 | 0.000 | 0/0 expected; 24/24 not expected | 3/5 |
| S3 | 0.452 (0.38–0.54) | 0.486 | 1.000 | 0.875 | 0.303 | 0.472 | 0.000 | 0/0 expected; 24/24 not expected | 35/49 |
| S4 | 0.451 (0.35–0.55) | 0.521 | 1.000 | 0.750 | 0.216 | 0.403 | 0.042 | 0/0 expected; 24/24 not expected | 2762/4128 |
| S5 | 0.506 (0.40–0.61) | 0.660 | 1.000 | 0.917 | 0.336 | 0.528 | 0.000 | 0/0 expected; 24/24 not expected | 9/15 |
| S6 | 0.758 (0.66–0.84) | 0.889 | 1.000 | 0.958 | 0.447 | 0.722 | 0.000 | 0/0 expected; 24/24 not expected | 954/29720 |
| S7 | 0.682 (0.57–0.78) | 0.799 | 1.000 | 0.958 | 0.424 | 0.625 | 0.000 | 0/0 expected; 24/24 not expected | 2508/3871 |

## S5 ablations (all scenarios)

| System | NDCG@3 (95% CI) | MRR | Hit≥1 | Hit≥2 | Recall@3 | P@3 | Violation rate | No-result | Latency P50/P95 ms |
|---|---|---|---|---|---|---|---|---|---|
| S4-header | 0.416 (0.31–0.53) | 0.500 | 0.828 | 0.621 | 0.195 | 0.367 | 0.200 | 0/1 expected; 29/29 not expected | 91/130 |
| S5-claim | 0.581 (0.49–0.68) | 0.684 | 0.966 | 0.931 | 0.443 | 0.575 | 0.000 | 1/1 expected; 29/29 not expected | 1/3 |
| S5-eqSec | 0.549 (0.45–0.64) | 0.684 | 1.000 | 0.931 | 0.408 | 0.552 | 0.000 | 1/1 expected; 29/29 not expected | 1/2 |
| S5-header | 0.554 (0.46–0.65) | 0.678 | 1.000 | 0.931 | 0.412 | 0.563 | 0.000 | 1/1 expected; 29/29 not expected | 1/3 |
| S5-noDiv | 0.548 (0.46–0.64) | 0.678 | 1.000 | 0.931 | 0.390 | 0.529 | 0.000 | 1/1 expected; 29/29 not expected | 1/3 |
| S5-noLex | 0.587 (0.49–0.68) | 0.741 | 1.000 | 0.897 | 0.415 | 0.563 | 0.000 | 1/1 expected; 29/29 not expected | 1/2 |
| S5-noSec | 0.577 (0.47–0.67) | 0.724 | 1.000 | 0.897 | 0.405 | 0.575 | 0.000 | 1/1 expected; 29/29 not expected | 1/1 |
| S5-noStruct | 0.528 (0.42–0.64) | 0.632 | 0.931 | 0.828 | 0.361 | 0.529 | 0.000 | 1/1 expected; 29/29 not expected | 1/1 |
| S5-template | 0.584 (0.48–0.69) | 0.724 | 1.000 | 0.931 | 0.424 | 0.598 | 0.000 | 1/1 expected; 29/29 not expected | 385/524 |
| S5-unknown | 0.553 (0.45–0.65) | 0.695 | 0.966 | 0.897 | 0.406 | 0.552 | 0.000 | 1/1 expected; 29/29 not expected | 1/2 |

## S5 vs each system (paired Wilcoxon signed-rank on NDCG@3, Holm-corrected)

| System | pairs | mean S5 − system | p | p (Holm) |
|---|---|---|---|---|
| S1 | 29 | +0.008 | 0.7971 | 1.0000 |
| S2 | 29 | +0.023 | 0.8977 | 1.0000 |
| S3 | 29 | +0.031 | 0.5172 | 1.0000 |
| S4 | 29 | +0.129 | 0.0964 | 0.3858 |
| S6 | 29 | -0.220 | 0.0010 | 0.0058 |
| S7 | 29 | -0.149 | 0.0215 | 0.1077 |

## How the labels were made

**PREVIEW: the labels are AI drafts (Claude), not expert scores.** No expert result is shown here.
- Weights were NOT tuned: alpha/beta and the section weights are the design-doc defaults (no dev labels).

## Agreement

Only one expert: agreement between experts cannot be computed. No re-rating sheet was returned, so consistency was not measured.

## Per group

See metrics.csv (subset = group:<name>).

## Failures (16)

Scenarios where S5's NDCG@3 is below S1's or below 0.5: failures.csv.

## Unlabelled picks (counted as rel 0, never imputed)

- none

## Limitations

- Lexical signal: on (method a). Live site: ModuleNotFoundError: No module named 'FlagEmbedding' — the site still runs without lexical until Phase 5 adopts the Phase 6 fix.
- n = 30 scenarios: CIs are wide; per-group numbers rest on 3–4 scenarios each.
- 1 expert labelled the scenarios; with one expert there is no agreement between experts, only re-rating consistency.
- Labels were given blind by the expert (no AI drafts shown).
- No-result accuracy rests on 1 expected no-result scenario(s) (single positive).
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
- doc expert section empty: 3 experts ['E1', 'E2', 'E3']
- doc 0-3 scale wording empty: {0: 'unsuitable', 1: 'marginal', 2: 'suitable', 3: 'ideal'}
- doc instructions to experts empty: Phase 6 default instructions used
- doc dev label format empty: ['profile_id', 'policy_id', 'rel']
- doc claim-penalty answer empty: S5c runs as an extra ablation only (never the main S5)
