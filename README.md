# DualSurance

**A Constraint-Aware Hybrid SQL–HyDE Framework for Personalized Insurance Policy Recommendation**

DualSurance recommends the **top 3 life-insurance policies** for a first-time buyer in Bangladesh. Rules taken from the insurers' own brochures first remove every policy the visitor is not eligible for. Then an AI-written "ideal policy" (HyDE) ranks only what is left, and every recommendation comes with reasons and warnings.

> **Rules first, meaning second.**

Department of Computer Science and Engineering, University of Liberal Arts Bangladesh (ULAB), Dhaka

---

## Team

| Name | Contribution |
|---|---|
| Mohammad Asif Abrar Sayim | <!-- TODO: e.g. data collection, extraction notebooks --> |
| Refa Rayhana | <!-- TODO --> |
| Md Emon Hossain | <!-- TODO: e.g. website, backend, deployment --> |
| Md Mahmudul Hassan Mohot | <!-- TODO --> |

**Advisor:** Dewan Ahmed Muhtasim

---

## Contents

[Problem](#problem) · [What the project does](#what-the-project-does) · [Methodology](#methodology) · [What we did](#what-we-did) · [Evaluation and results](#evaluation-and-results) · [Outcomes](#outcomes) · [Pilot vs full study](#pilot-vs-full-study) · [Tools](#tools) · [Repository structure](#repository-structure) · [How to run](#how-to-run) · [Limitations](#limitations) · [Future work](#future-work) · [References](#references)

---

## Problem

Bangladeshi buyers must compare brochures whose eligibility and premium depend on age, term and payment mode.

- **History-based recommenders cannot serve first-time buyers.** They learn from past purchases or website sessions, which a first-time buyer does not have.
- **Purely semantic retrieval can rank a policy the buyer is not eligible for.** Embeddings measure similarity of meaning, but cannot tell that a 62-year-old is too old for a plan.
- **Existing insurance recommenders are evaluated on purchases or clicks**, not on suitability judged by experts.

We therefore use a knowledge-based approach: eligibility is enforced exactly through explicit rules, and the result is validated against expert suitability grades.

## What the project does

1. The visitor answers a short 5-step web form (age, money, goal, health and faith).
2. **SQL rules** remove every policy the visitor cannot join, and keep a readable reason for each removed policy.
3. **HyDE**: an LLM writes the visitor's ideal policy in the same 11-heading template used for every real policy summary.
4. The ideal policy is compared with each remaining policy, and the **top 3** are shown with price, brochure page and any warning.

```
PREPARE ONCE (offline)                         FOR EACH VISITOR (online)
----------------------                         -------------------------
20 brochure PDFs                               Visitor answers (5-step form)
      |                                                |
Gemini reads each brochure                     Answers become structured needs
(each fact kept with its page)                         |
      |                                        Mandatory SQL rules remove plans
Policy database (SQLite) ------- facts ------>   the visitor cannot join
      |                                                |
One 11-heading summary per policy              Gemini writes the ideal policy (HyDE)
      |                                                |
BGE-M3 vectors in ChromaDB ----- vectors ---> Compare: meaning + keywords + rule fit
                                                       |
                                               Top 3 with reasons and warnings
```

---

## Methodology

**Design principles**

- The LLM never writes SQL. Eligibility rules are parameterised queries.
- Each rule returns `pass`, `fail` or `unknown` (the brochure is silent). Only a `fail` removes a policy.
- Every removed policy keeps a readable reason.
- The HyDE text states needs only, never real policy terms.
- Claim-settlement ratios are shown on each result card as information only. They are not used to filter or rank.

**Offline stage.** Gemini reads every brochure into our policy schema (unique `policy_id`, entry ages, terms, maturity age, premiums, benefits), keeping the source page for each fact. Facts are stored in SQLite. One fixed 11-heading summary is written per policy, embedded with BGE-M3, and stored in ChromaDB with its `policy_id`.

**Mandatory rules (one SQL query, never relaxed)**

| Rule | Meaning |
|---|---|
| M1 Verified | Facts checked against the brochure |
| M2 Active | The plan is still on sale |
| M3 Min. entry age | Age is at least the plan's minimum |
| M4 Max. entry age | Age is at most the plan's maximum |
| M5 Maturity | Age + shortest term is at most the maximum maturity age |
| M6 Child plan | A child plan needs a child of eligible age |

**Preferences (relaxed in a fixed order, only while fewer than 3 policies remain).** A relaxed preference becomes a warning on the result card. The weights also give each policy its rule-fit score `S_rule`.

| Preference | Weight |
|---|---|
| P1 Payment mode | 0.03 |
| P2 Term fits goal | 0.10 |
| P3 Cover ≥ need | 0.07 |
| P4 Health benefit | 0.15 |
| P5 Budget fits | 0.20 |
| P6 Takaful if asked | 0.15 |
| P7 Serves the goal (protection, savings, education …) | 0.30 (relaxed last) |

**Ranking.** Each remaining policy is scored by

```
final(p) = 0.5 · S_sem + 0.1 · S_lex + 0.4 · S_rule − 0.05 · [unverified]
```

`S_sem` is the section-weighted BGE-M3 cosine similarity between the HyDE text and the policy summary. `S_lex` is the BGE-M3 sparse keyword match. `S_rule` is the weighted share of preferences the policy passes. The weights are design defaults and have not been tuned on a development set.

---

## What we did

1. Collected **20 insurer brochures** from MetLife Bangladesh (8), National Life (6) and Fareast Islami Life (6).
2. Extracted every policy into a **structured database** with Gemini, keeping the source page of each fact.
3. Wrote one **fixed-template summary** per policy and embedded it with BGE-M3.
4. Designed the **two-tier rule filter** (mandatory rules and weighted preferences) with a readable reason for every removed policy.
5. Built the **HyDE ranking** in the same template as the policy summaries.
6. Had an insurance domain expert write **30 profiles** and grade all **600 profile–policy pairs**.
7. Compared our system with **six baselines** on ranking quality, safety and speed.
8. Built the **website**: a 5-step form, a live best-fit panel and result cards.

---

## Evaluation and results

**Benchmark.** An insurance domain expert wrote 30 profiles (2 with no suitable policy, 3 with conflicting or missing answers) and graded all 600 profile–policy pairs: 3 = ideal, 2 = suitable, 1 = marginal, 0 = unsuitable. A policy is relevant when its grade is 2 or higher.

**Systems** (each returns a top 3 per profile): S1 SQL + rule count, S2 SQL + BM25, S3 SQL + profile embedding, S4 HyDE with no filter, **S5 SQL + HyDE with the full scoring function (ours)**, S6 SQL + Gemini ranks, S7 S5 + reranker.

**Results** (K = 3, n = 30; 95% CIs from 1,000 bootstrap samples over profiles)

| System | NDCG@3 (95% CI) | MRR | Hit≥2 | Violations | Median ms |
|---|---|---|---|---|---|
| S1 SQL + rule count | 0.602 (0.50–0.70) | 0.673 | 0.889 | 0% | 2 |
| S2 SQL + BM25 | 0.676 (0.57–0.77) | 0.784 | 0.963 | 0% | 3 |
| S3 SQL + profile embedding | 0.625 (0.54–0.70) | 0.679 | 0.963 | 0% | 38 |
| S4 HyDE, no filter | 0.261 (0.19–0.33) | 0.185 | 0.333 | 16.7% | 3,622 |
| **S5 SQL + HyDE (ours)** | **0.867 (0.79–0.88)** | **0.832** | 0.870 | **0%** | 7 |
| S6 SQL + Gemini ranks | 0.754 (0.64–0.86) | 0.796 | 0.963 | 0% | 1,743 |
| S7 S5 + reranker | 0.712 (0.61–0.80) | 0.728 | 0.889 | 0% | 1,079 |

<!-- TODO before publishing: (1) S5 Hit>=2 = 0.870 does not match k/27 (e.g. 0.852 or 0.889): recheck. (2) Say whether S5's 7 ms includes the Gemini HyDE call (S4 shows about 3.6 s). (3) Say whether violations are measured against gold attributes or extracted attributes. -->

NDCG@3 is the primary metric. Hit≥2 is the share of profiles with at least one relevant policy in the top 3. Violations is the share of shown policies that break a mandatory rule.

**Key findings**

- **The filter removes rule violations:** 0% with the filter versus 16.7% without it (S5 vs S4).
- **S5 has the highest NDCG@3 (0.867) and MRR (0.832)** among the seven systems.
- S5 uses the full scoring function (semantic, keyword and rule-fit terms), so its gain over S3 comes from the whole pipeline, not from HyDE alone. Ablations that separate these parts are planned.

---

## Outcomes

- A **structured, source-linked policy database** of 20 Bangladeshi life-insurance policies.
- A **rule framework** (mandatory rules and weighted preferences) with a reason for every removed policy.
- A **ranking pipeline** that compares an AI-written ideal policy with real policy summaries.
- An **expert-graded benchmark** of 30 profiles and 600 graded pairs.
- An **evaluation harness** with seven systems and a safety (violation) metric.
- A **website** that shows the top 3 recommendations with reasons and warnings.

## Pilot vs full study

This repository holds the pilot. The research proposal describes a larger planned study.

| | Pilot (this repository) | Full study (proposal) |
|---|---|---|
| Policies | 20 from 3 insurers | about 20, stretch goal of 40+ |
| Profiles | 30, written and graded by one expert | 200, graded by three judges |
| Baselines | 6 systems | 7 re-implemented published methods and before/after tests |
| Input | 5-step form | form and free text (English, Bangla, mixed) |
| Agreement | not measured | Krippendorff's α with minimum 0.667 |

---

## Tools

| Built by us | Existing, not built by us |
|---|---|
| Policy schema and unique IDs | Gemini LLM (Google) |
| 11-heading summary template | HyDE method (Gao et al., 2023) |
| Website questions | BGE-M3 (Chen et al., 2024) |
| Hard-filter rules and relax order | ChromaDB vector database |
| HyDE prompt in our template | SQLite SQL engine |
| Scoring and evaluation harness | Google Colab runtime |

## Repository structure

```
DualSurance/
├── README.md
├── notebooks/     # Colab notebooks: extraction, embeddings, recommender, evaluation
├── data/          # policy database, summaries, benchmark profiles and grades
├── app/           # backend API (planned)
├── web/           # website frontend
├── docs/          # poster, proposal
└── media/         # demo videos, or links to them
```

<!-- Adjust the tree to what you actually upload. GitHub rejects files over 100 MB, so link large videos (YouTube or Drive). Never commit API keys: remove them from notebooks first and rotate any key that was ever shared. -->

## How to run

<!-- TODO: fill in after the code is uploaded. Suggested outline:
1. Open the notebooks in Google Colab and run them in order.
2. Add your own GEMINI_API_KEY (Colab Secrets or an .env file, never in code).
3. Export the policy database and the ChromaDB folder.
4. Start the backend and open the website locally. -->

---

## Limitations

- 20 brochures from 3 insurers, so results may not generalise to a full market.
- Brochures are not full policy contracts.
- Claim-settlement ratios change every year.
- An LLM can misread premium tables.
- One expert wrote and graded all 30 profiles, so agreement between experts is not measured.
- Scoring weights are design defaults, not tuned on a development set.

## Future work

- A second expert, and agreement measurement between experts
- A development set to tune the weights
- Ablations that isolate HyDE, the keyword term and the rule-fit term
- A larger benchmark with free-text and Bangla inputs
- A user study with real first-time buyers
- Public deployment of the website

---

## References

- Borg Bruun, S., M. Maistro & C. Lioma. 2022. Learning recommendations from user actions in the item-poor insurance domain. *Proc. RecSys 2022*: 113–123.
- Chen, J., S. Xiao, P. Zhang, K. Luo, D. Lian & Z. Liu. 2024. M3-Embedding: multi-linguality, multi-functionality, multi-granularity text embeddings through self-knowledge distillation. *Findings of ACL 2024*.
- Gao, L., X. Ma, J. Lin & J. Callan. 2023. Precise zero-shot dense retrieval without relevance labels. *Proc. ACL 2023*: 1762–1777.
- Ricci, F., L. Rokach & B. Shapira (eds.). 2022. *Recommender Systems Handbook*, 3rd ed. Springer.
- Slobodník, B., Z. Brokešová & T. Ondruška. 2026. What drives high-quality insurance advice? *Ekonomický časopis* 74(1–2): 3–25.
- Spedicato, G.A. & G. Savino. 2022. Recommender systems for insurance marketing. *Variance*.
- Uta, M., A. Felfernig, V.-M. Le, T.N.T. Tran, D. Garber, S. Lubos & T. Burgstaller. 2024. Knowledge-based recommender systems: overview and research directions. *Front. Big Data* 7: 1304439.
- Zhao, Z., W. Fan, J. Li, Y. Liu, X. Mei, Y. Wang, Z. Wen, F. Wang, X. Zhao, J. Tang & Q. Li. 2024. Recommender systems in the era of large language models (LLMs). *IEEE TKDE* 36(11): 6889–6907.

## License

<!-- TODO: choose a license (for example MIT for code). Do not publish brochure PDFs unless the insurers allow it. -->
