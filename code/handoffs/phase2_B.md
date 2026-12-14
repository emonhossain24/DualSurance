=== PHASE 2 HANDOFF ===
Written: 2026-12-03T09:48:56 by worker B
Status: PASS (profile final, phase2/DONE.json written)
Schema version: v2; summaries use 11 headings from templates/summary_template.md (markdown '## Heading')
Files written:  - workers/member_B/phase2/summaries/FAR-02.txt
  - workers/member_B/phase2/summaries/FAR-06.txt
  - workers/member_B/phase2/summaries/MET-04.txt
  - workers/member_B/phase2/summaries/NLI-01.txt
  - workers/member_B/phase2/summaries/NLI-05.txt
  - workers/member_B/phase2/grounding/<id>.json
  - workers/member_B/phase2/run_log.json
  - workers/member_B/phase2/embeddings.npz
  - workers/member_B/phase2/DONE.json
Functions exposed:  - phase2_index.main(argv)
  - phase2_index.load_embedder(), embed_texts(texts)
  - phase2_index.load_summary(policy_id), validate_summary(text, headings)
Counts:  - assigned ids: 5
  - ids valid: 5/5
  - embedded: 5
  - grounding status: {'pass_after_regen': 1, 'pass': 4}
  - regenerations this run: 0
  - residual unsupported: none
  - failed this run: none
  - api calls this run: 7
  - cache hits this run: 0
Model IDs:  - summary/grounding (in order): ['models/gemini-3.5-flash-lite', 'models/gemini-3.6-flash']
  - used: ['models/gemini-3.5-flash-lite', 'models/gemini-3.6-flash']
  - embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181
Tests:  - validate_summary: 5/5 valid
  - embeddings: shape (5, 1024), float32, |norm-1| < 1e-3: PASS
Known unknowns:  - fallback: CUDA not available: embedding on CPU (slower, same vectors up to float error)
Next phase must not assume:  - every summary sentence is grounded (see residual_unsupported)
  - premium data is complete (RATE COLLECTION REQUIRED)
