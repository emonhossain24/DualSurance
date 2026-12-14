=== PHASE 4 HANDOFF ===
Written: 2026-12-04T09:07:44 by worker D
Status: PASS (3 warnings) (profile final)
Schema version: HyDE hyde-v1: 3 header lines + the 11 headings of templates/summary_template.md; unknowns = 'Not specified by the visitor.'
Files written:  - workers/member_D/phase4/run_log.json
  - workers/member_D/phase4/samples/<session>.{llm,template}.txt
  - cache/hyde/D/<ab>/<sha256>.json (validated LLM text)
  - /content/chroma_users collection 'user_hyde_queries' (local, not Drive)
  - sessions/D/p4test-*/hyde.txt
Functions exposed:  - phase4_hyde.hyde_text(norm_profile) -> (text, path in {'llm','cache','template'})
  - phase4_hyde.hyde(norm_profile, use_llm=True) -> dict (text, path, reason, problems, ms, key)
  - phase4_hyde.build_template_hyde(norm_profile) -> str (deterministic, always valid)
  - phase4_hyde.hyde_vector(text) -> float32 (1024,), unit norm, checked vs bundle_manifest.json
  - phase4_hyde.store_hyde_async(session_id, text, vec, path='') -> Future; flush_stores()
  - phase4_hyde.audit() -> dict (policy count unchanged, user collection separate)
Counts:  - sessions: 6
  - LLM path (llm/cache/template): {'llm': 5, 'cache': 0, 'template': 1}
  - texts failing validation: 0
  - timing: {'llm_text_ms': {'n': 5, 'p50': 2014.1, 'max': 4133.7}, 'template_text_ms': {'p50': 0.5, 'max': 1.0}, 'embed_ms (uncached)': {'n': 11, 'p50': 5846.8, 'max': 8046.8}, 'online_text_plus_embed_ms': {'p50': 9199.3, 'max': 10539.6}, 'embedder_load_ms': 82099, 'hyde_timeout_s': 6, 'gemini_deadline_s': 10, 'device': 'cpu'}
  - cosine LLM vs template (per session): {'age 58': 1.0, 'age 66 (expect 0)': 0.964, 'budget below all premiums': 0.97, 'health-interested': 0.962, 'parent of 2': 0.969, 'young single': 0.955}
  - policy collection count before/after: 20/20
  - user collection count: 11
Model IDs:  - hyde: gemini-flash-lite-latest
  - temperature: 0.2
  - visitor_budget_s: 6
  - gemini_request_deadline_s: 10
  - embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181, dim 1024, normalize_embeddings=True
Tests:  - 11 headings in order, 1-4 sentences, no markdown (phase2.validate_summary) on every text: PASS
  - no insurer/product names; every number copied from the profile: checked per text
  - template deterministic (built twice, identical): checked per session
  - embedder == bundle manifest (model, dim, revision): PASS
  - smoke queries re-embedded == manifest smoke_test (same top-1, scores within 0.01): PASS
  - audit: policy count 20 == policy_ids.json 20 == manifest, zip sha256 == manifest and unchanged, user store separate: PASS
  - top-3 preview per session: HUMAN CHECK (see run_log.json)
Known unknowns:  - embedding takes ~5.8s per text on CPU: use a GPU runtime for the live app (same vectors), or accept the delay
  - LLM path fell back to the template for 1/6 sessions
  - policy documents in Chroma have no 'Policy name/Company/Policy type' lines but HyDE text does: ablate with/without header lines in Phase 6
  - fallback: config.EMBED_REVISION is None: pinned to the bundle revision 5617a9f61b028005a4858fdac845db406aefb181 for this process (set it in config.py to make this permanent)
  - fallback: Gemini needs a request deadline >= 10s: requests use 10s, the visitor waits at most HYDE_TIMEOUT_S=6s; a slower answer finishes in the background and is cached for the next identical profile
  - fallback: llm.gemini_text has no max_output_tokens parameter: output length is bounded by the prompt and the 1-4 sentence validation only
  - HyDE wording is LLM-generated: the template path is the reproducible baseline
Next phase must not assume:  - the HyDE text is ever a real policy: it states visitor needs only
  - path == 'llm': quota, timeout or invalid output gives 'template' (check the path and reason fields)
  - user_hyde_queries persists: it lives in /content and is lost when the runtime resets
  - store_hyde_async has finished when the response is sent: call flush_stores() before reading it back
