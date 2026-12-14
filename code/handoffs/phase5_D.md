=== PHASE 5 HANDOFF ===
Written: 2026-12-05T19:49:19 by worker D
Status: PARTIAL (1 warnings) (profile final)
Schema version: phase5-result-v1; scoring v2 final = alpha*S_sem + beta*S_lex + (1-alpha-beta)*S_struct - 0.05*unverified; catalogue e541a7ab2c1f
Files written:  - workers/member_D/phase5/run_log.json
  - workers/member_D/phase5/samples/<scenario>.json
  - workers/member_D/phase5/app_log.jsonl (app errors)
  - cache/phase5/D/section_vectors_*.npz, lexical_*.json
  - sessions/D/<sid>/recommendation.json, latency.json (+ Phase 3 files, hyde.txt)
Functions exposed:  - phase5_rank.get_engine() -> Engine (loaded once per process)
  - Engine.recommend(profile, *, hyde_mode=None, weights=None, diversity=True, session=True) -> Result dict
  - Engine.start_speculative(partial_profile, visitor=None, delay=0) -> job_id; Engine.get_result(profile, job_id)
  - Engine.preview(profile) -> eligible/unverified counts (SQL filter only)
  - phase5_rank.check_result(engine, profile, filter_result, result) -> hard-check problems
  - phase5_app.build_app(engine) -> gr.Blocks; phase5_app.launch(share=True) -> public URL
Counts:  - runs: 16
  - picks per scenario [llm]: {'young single': ['NLI-03', 'MET-06', 'NLI-02'], 'parent of 2': ['FAR-02', 'MET-01', 'MET-06'], 'age 58': ['FAR-04', 'MET-06', 'MET-07'], 'age 66 (expect 0)': [], 'health-interested': ['MET-01', 'FAR-04', 'NLI-03'], 'budget below all premiums': ['FAR-04', 'NLI-03', 'MET-01'], 'extra: no child, education': ['MET-06', 'FAR-03', 'FAR-01'], 'extra: Islamic only': ['MET-01', 'NLI-03', 'MET-06']}
  - latency summary: {'device': 'cuda', 'gpu': 'Tesla T4', 'runs_per_profile': 10, 'first_p50_ms': 2835.8, 'first_max_ms': 5240.06, 'warm_p50_ms': 27.3, 'warm_p95_ms': 488.4, 'speculative_p50_ms': 31.1, 'speculative_hits': 7, 'speculative_n': 7, 'p95_target_ms': None, 'measured_from': 'submit'}
  - gemini calls in test: 14
  - engine load ms: {'bundle': 3776.4, 'policies': 3.5, 'riders': 0.4, 'links': 161.1, 'weights': 1051.9, 'embedder': 68072.3, 'sections': 18266.7, 'lexical': 33.3, 'total': 91366.2}
  - packages: {'packages': {'FlagEmbedding': '1.4.2', 'accelerate': '1.16.0', 'chromadb': '1.5.9', 'datasets': '4.8.5', 'google-genai': '2.12.1', 'gradio': '6.33.0', 'numpy': '2.4.6', 'peft': '0.22.0', 'sentence-transformers': '6.3.0', 'torch': '2.14.1+cu130', 'transformers': '5.24.0'}, 'bundle_packages': {'chromadb': '1.5.9', 'google-genai': '2.12.1', 'numpy': '2.4.6', 'sentence-transformers': '6.3.0', 'torch': '2.14.1+cpu'}, 'installed_now': ['chromadb==1.5.9', 'sentence-transformers==6.3.0', 'gradio==6.33.0', 'FlagEmbedding==1.4.2'], 'core_drift': {}, 'flagembedding_import': "ModuleNotFoundError: No module named 'transformers.modeling_attn_mask_utils'"}
Model IDs:  - embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181, normalize_embeddings=True
  - lexical: {'available': False, 'reason': "ModuleNotFoundError: No module named 'transformers.modeling_attn_mask_utils'"}
  - hyde: gemini-flash-lite-latest (HYDE_MODE=llm)
  - weights: {'alpha': 0.5555555555555556, 'beta': 0.0, 'requested': {'alpha': 0.5, 'beta': 0.1}, 'source': 'defaults', 'lexical_available': False, 'rescaled': True, 'struct': 0.4444444444}
Tests:  - ids within Phase 3 eligible ∪ unverified; 0 mandatory violations; age 66 -> 0 picks with reasons, no Gemini call, no embedding; <= 2 places per insurer after a diversity swap; every match reason has a same-field evidence page, none website-sourced; claim numbers only with year, metric, source and as-of, risk badge when low; no '<official name>' placeholder; scores in range; final reproducible: PASS
  - session round trip (Drive sessions + HyDE store): PASS
  - 3 profiles' picks and match reasons: HUMAN CHECK (notebook Step 8)
Known unknowns:  - lexical signal unavailable: ModuleNotFoundError: No module named 'transformers.modeling_attn_mask_utils'
  - fallback: claim_metrics is empty in the bundle: using master/claim_metrics.csv until WORKER D rebuilds the bundle (python run.py bundle)
  - fallback: no logo file for ['NLI'] in bundle/logos or assets/logos: a text wordmark is shown
  - fallback: bundle/weights.json not found: weights alpha=0.5, beta=0.1 (defaults)
  - fallback: doc 7.5 section-weights table missing: S_sem uses equal weights over the known sections
  - fallback: S_struct table missing from the doc: pass=1, relaxed fail=0, unknown and n/a left out
  - fallback: F1 decision pending: HYDE_MODE='llm' is the default, not a documented decision
  - fallback: no PHASE5_P95_TARGET_MS: latency is reported only (no PASS/FAIL gate)
  - fallback: lexical signal unavailable (ModuleNotFoundError: No module named 'transformers.modeling_attn_mask_utils'): beta=0, alpha rescaled to alpha/(1-beta)
Next phase must not assume:  - relative strength is a probability: it is min-max of final within the eligible candidates
  - a premium_basis is a quote: it is the cheapest allowed policy (rate table x min SA) or the stated minimum
  - unverified picks are confirmed eligible: a mandatory field is NULL ('Verify eligibility with the insurer')
  - S_lex is always on: lexical may be unavailable (beta=0, alpha rescaled; see result['weights'])
  - the section-weights / S_struct tables / F1 decision are final: defaults while doc 9c is empty
  - user_hyde_queries persists: /content is wiped on runtime reset (sessions/<W>/<sid>/hyde.txt stays)
