# Phase 6 weights (design-doc defaults, NOT tuned)

> **This changes the live site's ranking.** Before: alpha=0.556, beta=0.000 (source bundle/weights.json, section table from weights.json). After: alpha=0.556, beta=0.000 on the site (lexical off: beta rescaled away by the live engine), doc 7.5 section weights. 0 of 8 Phase 3 profiles change their top 3 (template HyDE): none.

- Why no tuning: only one expert, with no time for a dev set; tuning on the test scenarios would be leakage.
- weights.json: alpha=0.5, beta=0.1 (Phase 5 DEFAULT_WEIGHTS), section weights = doc 7.5.
- Phase 6 lexical: on (method a). With it on, S5 in Phase 6 uses beta=0.1 as written.
- F1 (llm vs template HyDE): **pending** (needs dev NDCG@3). HYDE_MODE stays 'llm'; the other mode is reported as an S5 ablation, not used to choose.
- weights.json sha256 6afba75bb8b3 locked in runs/weights_lock.json
- engine reloaded: source bundle/weights.json; checks: PASS

## Fallbacks

- doc expert section empty: 3 experts ['E1', 'E2', 'E3']
- doc 0-3 scale wording empty: {0: 'unsuitable', 1: 'marginal', 2: 'suitable', 3: 'ideal'}
- doc instructions to experts empty: Phase 6 default instructions used
- doc dev label format empty: ['profile_id', 'policy_id', 'rel']
- doc claim-penalty answer empty: S5c runs as an extra ablation only (never the main S5)
- claim_metrics is empty in the bundle: using master/claim_metrics.csv until WORKER D rebuilds the bundle (python run.py bundle)
- S_struct table missing from the doc: pass=1, relaxed fail=0, unknown and n/a left out
- F1 decision pending: HYDE_MODE='llm' is the default, not a documented decision
- no PHASE5_P95_TARGET_MS: latency is reported only (no PASS/FAIL gate)
- lexical signal unavailable (ModuleNotFoundError: No module named 'FlagEmbedding'): beta=0, alpha rescaled to alpha/(1-beta)
