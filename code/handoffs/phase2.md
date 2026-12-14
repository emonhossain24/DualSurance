=== PHASE 2 HANDOFF ===
Written: 2026-12-03T11:11:36 by worker D
Status: PASS (4 warnings)
Schema version: v2 (53 columns); catalogue_version e541a7ab2c1fba69a1ec7d06deebf44c9ce459ba4274b7527ce41d926040682e
Files written:  - bundle/cards.json
  - bundle/catalogue_version.txt
  - bundle/chroma_policy.zip
  - bundle/dualsurance.db
  - bundle/logos/FAR.png
  - bundle/logos/MET.png
  - bundle/policies_master.csv
  - bundle/policy_ids.json
  - bundle/policy_vectors.npy
  - bundle/rates.csv
  - bundle/riders.csv
  - bundle/summaries/FAR-01.txt
  - bundle/summaries/FAR-02.txt
  - bundle/summaries/FAR-03.txt
  - bundle/summaries/FAR-04.txt
  - bundle/summaries/FAR-05.txt
  - bundle/summaries/FAR-06.txt
  - bundle/summaries/MET-01.txt
  - bundle/summaries/MET-02.txt
  - bundle/summaries/MET-03.txt
  - bundle/summaries/MET-04.txt
  - bundle/summaries/MET-05.txt
  - bundle/summaries/MET-06.txt
  - bundle/summaries/MET-07.txt
  - bundle/summaries/MET-08.txt
  - bundle/summaries/NLI-01.txt
  - bundle/summaries/NLI-02.txt
  - bundle/summaries/NLI-03.txt
  - bundle/summaries/NLI-04.txt
  - bundle/summaries/NLI-05.txt
  - bundle/summaries/NLI-06.txt
  - bundle/bundle_manifest.json
Functions exposed:  - merge.build_bundle(argv)  (python run.py bundle [--allow-partial], WORKER D)
  - phase2_index.load_embedder(), embed_texts(texts, batch_size=4) -> float32 (n, 1024)
  - phase2_index.load_summary(policy_id), validate_summary(text, headings)
  - bundle/policy_vectors.npy row i == policy_index.vector_row i == policy_ids.json[i]
Counts:  - rates: 152
  - riders: 38
  - claim_metrics: 0
  - policies: 20
  - variants: 26
  - chroma: 20
  - rates_rejected: 0
  - riders_rejected: 0
  - residual_unsupported: 1
  - variants_null_mandatory: 13
Model IDs:  - extract: models/gemini-3.5-flash-lite
  - fallback: models/gemini-3.6-flash
  - fast: gemini-flash-lite-latest
  - embed: BAAI/bge-m3
  - embed_revision: 5617a9f61b028005a4858fdac845db406aefb181
  - dim: 1024
Tests:  - catalogue_version.txt == sha256(policies_master.csv): PASS
  - no duplicates (registry ids, variant_id, npz ids, summary files): PASS
  - registry ids == distinct master policy_ids: PASS
  - registry == master == summaries == npz == 20: PASS
  - phase2/DONE.json for every worker: PASS
  - every bundled policy has >= 1 verified row: PASS
  - vectors float32, dim 1024, |norm-1| < 1e-3: PASS
  - one embed model + one revision across all npz: PASS
  - npz summary_sha256 == current summary file: PASS
  - every summary passes validate_summary: PASS
  - grounding report present and not failed: PASS
  - no residual_unsupported summaries: WARN (ids=['FAR-05'])
  - C.COMPANY_NAMES has no '<' placeholder: PASS
  - variants with a NULL mandatory field == 13 (Handoff 1): PASS
  - sqlite integrity_check=ok; rows {'claim_metrics': 0, 'meta': 9, 'policies': 26, 'policy_index': 20, 'rates': 152, 'riders': 38}
  - chroma zip reopened: count 20 == 20; cosine self-distance ~0
  - smoke test: Chroma top 1 scores as high as the dot-product top 1 for 3/3 queries
  - smoke test relevance: HUMAN CHECK (the code cannot judge relevance)
Known unknowns:  - claim_metrics: NO SOURCE, table is EMPTY
  - premium data incomplete (RATE COLLECTION REQUIRED); rates.csv covers MET-03 only, per 1,000 BDT SA
  - rates.csv / riders.csv not re-validated by finalize; rejected here: rates 0, riders 0
  - brochure_url missing for all 20 policies (cards have no links)
  - plan_category, profit_bonus, accidental_benefit have no spec definition (display only)
  - variants with a NULL mandatory field: 13 (kept as NULL)
  - no residual_unsupported summaries: ids=['FAR-05']
  - master/claim_metrics.csv not found: no claim_metrics.csv in bundle
  - master/claim_metrics.csv not found: claim_metrics table created EMPTY (never invent claim data)
  - no logo in assets/logos for company codes ['NLI'] (cards show no image)
Next phase must not assume:  - a Chroma metadata key is always present: a MISSING key means unknown, keep the policy
  - premium data is complete: 'Premium on request' means unknown
  - claim_metrics has rows (it may be EMPTY)
  - every summary sentence is grounded: residual_unsupported ids = ['FAR-05']
  - the smoke test proves relevance: it is human-judged
  - a NULL age/term means 0: it means not stated
  - vectors match any embedder: queries must use BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181, normalize_embeddings=True
