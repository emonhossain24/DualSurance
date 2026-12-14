=== PHASE 3 HANDOFF ===
Written: 2026-12-03T19:24:06 by worker D
Status: PASS (profile final; method Symmetric Need-Product Filtering (SNPF))
Schema version: catalogue_version e541a7ab2c1fba69a1ec7d06deebf44c9ce459ba4274b7527ce41d926040682e; reads bundle/dualsurance.db (in-memory copy)
Files written:  - workers/member_D/phase3/selftest.json
  - sessions/D/<uuid4>/profile.json, filter_log.csv, filter_result.json (by save_session)
Functions exposed:  - phase3_filter.UserProfile (Pydantic v2, extra=forbid)
  - phase3_filter.normalize(profile) -> dict (term rule, need breakdown, flags)
  - phase3_filter.hard_filter(profile) -> FilterResult (fit_scores, decision_log)
  - phase3_filter.need_document(profile) -> 11-heading ideal-policy text
  - phase3_filter.semantic_scores(result, profile), rank(result, semantic)
  - phase3_filter.save_session(profile, result) -> session_id; load_session(id)
Counts:  - young single: {'eligible': 5, 'unverified': 5, 'relaxed': [], 'mandatory violations': 0}
  - parent of 2: {'eligible': 3, 'unverified': 6, 'relaxed': [], 'mandatory violations': 0}
  - age 58: {'eligible': 3, 'unverified': 1, 'relaxed': ['term'], 'mandatory violations': 0}
  - age 66 (expect 0): {'eligible': 0, 'unverified': 0, 'relaxed': [], 'mandatory violations': 0}
  - health-interested: {'eligible': 7, 'unverified': 6, 'relaxed': [], 'mandatory violations': 0}
  - budget below all premiums: {'eligible': 6, 'unverified': 1, 'relaxed': [], 'mandatory violations': 0}
  - extra: no child, education: {'eligible': 9, 'unverified': 8, 'relaxed': ['term', 'budget', 'purpose'], 'mandatory violations': 0}
  - extra: Islamic only: {'eligible': 5, 'unverified': 7, 'relaxed': [], 'mandatory violations': 0}
  - fuzz: {'profiles': 500, 'n_problems': 0, 'relaxation_rate': 0.418, 'zero_result_rate': 0.208, 'kept_mean': 6.84}
Model IDs:  - llm: none (Phase 3 makes no Gemini calls)
  - embed (optional semantic_scores): BAAI/bge-m3 at the bundle revision
Tests:  - young single: PASS
  - parent of 2: PASS
  - age 58: PASS
  - age 66 (expect 0): PASS
  - health-interested: PASS
  - budget below all premiums: PASS
  - extra: no child, education: PASS
  - extra: Islamic only: PASS
  - zero mandatory violations (scenarios): PASS
  - fuzz 500 profiles: PASS
  - latency p50 2.25 / p95 5.81 / max 14.29 ms < 50: PASS
  - session round trip: PASS
Known unknowns:  - gender is not asked: rate-table premiums use the lower of the male/female yearly rate
  - premium unknown (no rate row, no stated minimum) at age 30: ['FAR-04', 'FAR-05', 'MET-01', 'MET-02', 'MET-04', 'MET-05', 'NLI-01', 'NLI-02', 'NLI-03', 'NLI-04', 'NLI-05', 'NLI-06']
  - is_islamic NULL: ['FAR-01', 'FAR-02', 'FAR-03', 'FAR-04', 'FAR-05', 'FAR-06', 'MET-01', 'MET-02', 'MET-03', 'MET-04', 'MET-05', 'MET-06', 'MET-07', 'NLI-01', 'NLI-02', 'NLI-03', 'NLI-04', 'NLI-05'] (islamic_pref=yes keeps them as unknown:islamic)
  - max_entry_age NULL: ['NLI-04'] -> can only ever be unverified_ids
  - max_sum_assured_bdt NULL: 17 policies -> cover_capacity mostly unknown
  - constants (retirement age, independence age, real rate, 10% premium guide) are documented assumptions
Next phase must not assume:  - unverified_ids are confirmed eligible: a mandatory field is NULL, show 'confirm with insurer'
  - a premium_estimate is a quote: it is the cheapest allowed policy (min SA), or the stated minimum
  - relaxed_rules empty means every preference matched: check soft_flags 'unknown:' entries too
  - fit_score is a filter-agreement score, not a suitability judgement by an expert
  - need_document is deterministic; if Phase 4 uses HyDE, embed both with the same model and revision
