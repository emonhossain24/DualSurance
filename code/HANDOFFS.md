`=== PHASE 0 HANDOFF ===`

`Written: 2026-11-29T20:05:46 by worker C`

`Status: PASS`

`Schema version: v2 (53 columns, 11 headings)`

`Files written:  - code/config.py`

`&nbsp;&nbsp;- code/llm.py`

`&nbsp;&nbsp;- code/check_env.py`

`&nbsp;&nbsp;- code/run.py`

`&nbsp;&nbsp;- code/registry.py`

`&nbsp;&nbsp;- master/policy_registry.csv`

`&nbsp;&nbsp;- master/assignments.csv`

`&nbsp;&nbsp;- templates/csv_template.csv`

`&nbsp;&nbsp;- templates/summary_template.txt`

`Functions exposed:  - llm.gemini_json(prompt, schema=None, pdf_path=None, model=None, ...)`

`&nbsp;&nbsp;- llm.gemini_text(...)`

`&nbsp;&nbsp;- llm.print_stats()`

`&nbsp;&nbsp;- config.my_policy_ids()`

`&nbsp;&nbsp;- config.ensure_dirs()`

`Counts:  - PDFs: 20`

`&nbsp;&nbsp;- unique ids: 20`

`&nbsp;&nbsp;- per worker: {'C': 5, 'B': 5, 'A': 5, 'D': 5}`

`Model IDs:  - extract: models/gemini-3.8-flash`

`&nbsp;&nbsp;- fast: gemini-flash-lite-latest`

`&nbsp;&nbsp;- embed: BAAI/bge-m3`

`Tests:  - run.py check PASS`

`&nbsp;&nbsp;- cache miss then hit PASS`

`Known unknowns:  - brochure_url missing for: FAR-01, FAR-02, FAR-03, FAR-04, FAR-05, FAR-06, MET-01, MET-02, MET-03, MET-04, MET-05, MET-06, MET-07, MET-08, NLI-01, NLI-02, NLI-03, NLI-04, NLI-05, NLI-06`

`Next phase must not assume:  - variant split not done yet`

`&nbsp;&nbsp;- no premium data verified yet`

&nbsp;

`=== PHASE 1 HANDOFF ===`

`Written: 2026-12-02T19:29:53 by worker D`

`Status: PASS (8 warnings)`

`Schema version: v2 (53 columns from templates/master_schema_header.csv)`

`Files written:  - master/policies_master.csv (cleaned, verified)`

`&nbsp;&nbsp;- master/catalogue_version.txt`

`&nbsp;&nbsp;- earlier by merge1: master/policies_master_draft.csv, master/rates.csv, master/riders.csv, master/review_queue.csv`

`Functions exposed:  - merge.status / merge1 / finalize (python run.py status | merge1 | finalize)`

`&nbsp;&nbsp;- phase1_extract.load_header(), validate_variant(), compute_null_fields()`

`&nbsp;&nbsp;- merge.parse_cell(col, text) - Sheets text -> typed value`

`Counts:  - brochures: 20`

`&nbsp;&nbsp;- variants: 26`

`&nbsp;&nbsp;- rate rows: 152`

`&nbsp;&nbsp;- riders: 38`

`&nbsp;&nbsp;- premium_source: {'example_only': 1, 'none': 11, 'rate_table': 2, 'stated_minimum': 12}`

`&nbsp;&nbsp;- rows with null mandatory fields: 13`

`&nbsp;&nbsp;- brochures with rate_table/stated_minimum: 9/20`

`&nbsp;&nbsp;- RATE COLLECTION REQUIRED: yes`

`&nbsp;&nbsp;- catalogue_version: e541a7ab2c1fba69a1ec7d06deebf44c9ce459ba4274b7527ce41d926040682e`

`Model IDs:  - extract: models/gemini-3.6-flash`

`Tests:  - finalize: 0 errors (types, enums, ranges, JSON, registry columns, ids)`

`&nbsp;&nbsp;- all 26 rows verification_status=verified: PASS`

`&nbsp;&nbsp;- every registry policy_id has >= 1 row (20): PASS`

`&nbsp;&nbsp;- variant_id unique: PASS`

`Known unknowns:  - rows with a null mandatory field: ['FAR-01-V1', 'FAR-03-V1', 'FAR-06-V1', 'MET-02-V1', 'MET-03-V1', 'MET-04-V1', 'MET-04-V2', 'MET-07-V1', 'MET-08-V1', 'MET-08-V2', 'MET-08-V3', 'NLI-01-V1', 'NLI-04-V1']`

`&nbsp;&nbsp;- 8 rows with fields lacking evidence`

`&nbsp;&nbsp;- rates.csv and riders.csv were written by merge1 and not re-validated by finalize`

`Next phase must not assume:  - every variant has a minimum premium or rate table (RATE COLLECTION REQUIRED)`

`&nbsp;&nbsp;- mandatory age/term fields are all filled`

`&nbsp;&nbsp;- riders with empty variant_id belong to one variant (they cover the brochure)`

&nbsp;

`=== PHASE 1 HANDOFF ===`

`Written: 2026-11-30T08:18:39 by worker A`

`Status: PASS (profile final, DONE.json written)`

`Schema version: v2 (53 columns from templates/master_schema_header.csv; 43 filled by Gemini)`

`Files written:  - workers/member_A/extract.jsonl (5 lines)`

`&nbsp;&nbsp;- workers/member_A/riders.jsonl (9 lines)`

`&nbsp;&nbsp;- workers/member_A/run_log.json`

`&nbsp;&nbsp;- workers/member_A/DONE.json`

`Functions exposed:  - phase1_extract.main(argv) / run(flush)`

`&nbsp;&nbsp;- phase1_extract.load_header(), models() -> (header, Variant, Extraction)`

`&nbsp;&nbsp;- phase1_extract.validate_variant(rec, header, pages, rider_evidence)`

`&nbsp;&nbsp;- phase1_extract.load_worker(dir) -> variants, rates, riders, complete_ids, done`

`Counts:  - assigned ids: 5`

`&nbsp;&nbsp;- ids done: 5/5`

`&nbsp;&nbsp;- variants: 5`

`&nbsp;&nbsp;- variants per id: {'FAR-03': 1, 'MET-01': 1, 'MET-05': 1, 'NLI-02': 1, 'NLI-06': 1}`

`&nbsp;&nbsp;- rate rows: 0`

`&nbsp;&nbsp;- riders: 9`

`&nbsp;&nbsp;- premium_source: {'stated_minimum': 1, 'example_only': 1, 'rate_table': 1, 'none': 2}`

`&nbsp;&nbsp;- variants with CHECK warnings: 3`

`&nbsp;&nbsp;- variants missing evidence: 0`

`&nbsp;&nbsp;- variants with a null mandatory field: 1`

`&nbsp;&nbsp;- scanned PDFs: ['MET-01']`

`&nbsp;&nbsp;- text-schema fallback ids: none`

`&nbsp;&nbsp;- failed this run: none`

`&nbsp;&nbsp;- api calls this run: 5`

`&nbsp;&nbsp;- cache hits this run: 0`

`Model IDs:  - extract (in order): ['models/gemini-3.6-flash', 'models/gemini-3.5-flash']`

`&nbsp;&nbsp;- used per id: {'FAR-03': 'models/gemini-3.6-flash', 'MET-01': 'models/gemini-3.6-flash', 'MET-05': 'models/gemini-3.6-flash', 'NLI-02': 'models/gemini-3.6-flash', 'NLI-06': 'models/gemini-3.6-flash'}`

`Tests:  - header: 53 columns, all 10 code columns present: PASS`

`&nbsp;&nbsp;- extract.jsonl integrity: 5 complete ids, 0 unfinished, 0 unreadable lines`

`&nbsp;&nbsp;- range/enum checks: 0 variants flagged (kept, see extraction_notes)`

`&nbsp;&nbsp;- evidence check: 0 variants have non-null fields without evidence`

`Known unknowns:  - scanned PDFs (check against the page images): ['MET-01']`

`&nbsp;&nbsp;- plan_category, profit_bonus, accidental_benefit have no definition in the spec: values are Gemini's reading of the brochure`

`Next phase must not assume:  - any row is verified (all are verification_status=draft)`

`&nbsp;&nbsp;- a rider with empty variant_id belongs to one variant (it covers the whole brochure)`

`&nbsp;&nbsp;- premium data is complete (see premium_source counts)`

&nbsp;

`=== PHASE 1 HANDOFF ===`

`Written: 2026-11-30T08:23:44 by worker B`

`Status: PASS (profile final, DONE.json written)`

`Schema version: v2 (53 columns from templates/master_schema_header.csv; 43 filled by Gemini)`

`Files written:  - workers/member_B/extract.jsonl (6 lines)`

`&nbsp;&nbsp;- workers/member_B/riders.jsonl (9 lines)`

`&nbsp;&nbsp;- workers/member_B/run_log.json`

`&nbsp;&nbsp;- workers/member_B/DONE.json`

`Functions exposed:  - phase1_extract.main(argv) / run(flush)`

`&nbsp;&nbsp;- phase1_extract.load_header(), models() -> (header, Variant, Extraction)`

`&nbsp;&nbsp;- phase1_extract.validate_variant(rec, header, pages, rider_evidence)`

`&nbsp;&nbsp;- phase1_extract.load_worker(dir) -> variants, rates, riders, complete_ids, done`

`Counts:  - assigned ids: 5`

`&nbsp;&nbsp;- ids done: 5/5`

`&nbsp;&nbsp;- variants: 6`

`&nbsp;&nbsp;- variants per id: {'FAR-02': 1, 'FAR-06': 1, 'MET-04': 2, 'NLI-01': 1, 'NLI-05': 1}`

`&nbsp;&nbsp;- rate rows: 0`

`&nbsp;&nbsp;- riders: 9`

`&nbsp;&nbsp;- premium_source: {'stated_minimum': 2, 'none': 4}`

`&nbsp;&nbsp;- variants with CHECK warnings: 4`

`&nbsp;&nbsp;- variants missing evidence: 0`

`&nbsp;&nbsp;- variants with a null mandatory field: 3`

`&nbsp;&nbsp;- scanned PDFs: ['MET-04']`

`&nbsp;&nbsp;- text-schema fallback ids: none`

`&nbsp;&nbsp;- failed this run: none`

`&nbsp;&nbsp;- api calls this run: 5`

`&nbsp;&nbsp;- cache hits this run: 0`

`Model IDs:  - extract (in order): ['models/gemini-3.6-flash', 'models/gemini-3.5-flash']`

`&nbsp;&nbsp;- used per id: {'FAR-02': 'models/gemini-3.6-flash', 'FAR-06': 'models/gemini-3.6-flash', 'MET-04': 'models/gemini-3.6-flash', 'NLI-01': 'models/gemini-3.6-flash', 'NLI-05': 'models/gemini-3.6-flash'}`

`Tests:  - header: 53 columns, all 10 code columns present: PASS`

`&nbsp;&nbsp;- extract.jsonl integrity: 5 complete ids, 0 unfinished, 0 unreadable lines`

`&nbsp;&nbsp;- range/enum checks: 0 variants flagged (kept, see extraction_notes)`

`&nbsp;&nbsp;- evidence check: 0 variants have non-null fields without evidence`

`Known unknowns:  - scanned PDFs (check against the page images): ['MET-04']`

`&nbsp;&nbsp;- plan_category, profit_bonus, accidental_benefit have no definition in the spec: values are Gemini's reading of the brochure`

`Next phase must not assume:  - any row is verified (all are verification_status=draft)`

`&nbsp;&nbsp;- a rider with empty variant_id belongs to one variant (it covers the whole brochure)`

`&nbsp;&nbsp;- premium data is complete (see premium_source counts)`

&nbsp;

`=== PHASE 1 HANDOFF ===`

`Written: 2026-11-30T08:17:09 by worker C`

`Status: PASS (profile final, DONE.json written)`

`Schema version: v2 (53 columns from templates/master_schema_header.csv; 43 filled by Gemini)`

`Files written:  - workers/member_C/extract.jsonl (5 lines)`

`&nbsp;&nbsp;- workers/member_C/rates.jsonl (152 lines)`

`&nbsp;&nbsp;- workers/member_C/riders.jsonl (6 lines)`

`&nbsp;&nbsp;- workers/member_C/run_log.json`

`&nbsp;&nbsp;- workers/member_C/DONE.json`

`Functions exposed:  - phase1_extract.main(argv) / run(flush)`

`&nbsp;&nbsp;- phase1_extract.load_header(), models() -> (header, Variant, Extraction)`

`&nbsp;&nbsp;- phase1_extract.validate_variant(rec, header, pages, rider_evidence)`

`&nbsp;&nbsp;- phase1_extract.load_worker(dir) -> variants, rates, riders, complete_ids, done`

`Counts:  - assigned ids: 5`

`&nbsp;&nbsp;- ids done: 5/5`

`&nbsp;&nbsp;- variants: 5`

`&nbsp;&nbsp;- variants per id: {'FAR-01': 1, 'FAR-05': 1, 'MET-03': 1, 'MET-07': 1, 'NLI-04': 1}`

`&nbsp;&nbsp;- rate rows: 152`

`&nbsp;&nbsp;- riders: 6`

`&nbsp;&nbsp;- premium_source: {'stated_minimum': 2, 'none': 2, 'rate_table': 1}`

`&nbsp;&nbsp;- variants with CHECK warnings: 1`

`&nbsp;&nbsp;- variants missing evidence: 0`

`&nbsp;&nbsp;- variants with a null mandatory field: 3`

`&nbsp;&nbsp;- scanned PDFs: ['MET-03']`

`&nbsp;&nbsp;- text-schema fallback ids: none`

`&nbsp;&nbsp;- failed this run: none`

`&nbsp;&nbsp;- api calls this run: 8`

`&nbsp;&nbsp;- cache hits this run: 0`

`Model IDs:  - extract (in order): ['models/gemini-3.6-flash', 'models/gemini-3.5-flash']`

`&nbsp;&nbsp;- used per id: {'FAR-01': 'models/gemini-3.6-flash', 'FAR-05': 'models/gemini-3.6-flash', 'MET-03': 'models/gemini-3.6-flash', 'MET-07': 'models/gemini-3.6-flash', 'NLI-04': 'models/gemini-3.6-flash'}`

`Tests:  - header: 53 columns, all 10 code columns present: PASS`

`&nbsp;&nbsp;- extract.jsonl integrity: 5 complete ids, 0 unfinished, 0 unreadable lines`

`&nbsp;&nbsp;- range/enum checks: 0 variants flagged (kept, see extraction_notes)`

`&nbsp;&nbsp;- evidence check: 0 variants have non-null fields without evidence`

`Known unknowns:  - scanned PDFs (check against the page images): ['MET-03']`

`&nbsp;&nbsp;- plan_category, profit_bonus, accidental_benefit have no definition in the spec: values are Gemini's reading of the brochure`

`Next phase must not assume:  - any row is verified (all are verification_status=draft)`

`&nbsp;&nbsp;- a rider with empty variant_id belongs to one variant (it covers the whole brochure)`

`&nbsp;&nbsp;- premium data is complete (see premium_source counts)`

&nbsp;

`=== PHASE 1 HANDOFF ===`

`Written: 2026-12-02T19:29:37 by worker D`

`Status: PASS (profile final, DONE.json written)`

`Schema version: v2 (53 columns from templates/master_schema_header.csv; 43 filled by Gemini)`

`Files written:  - workers/member_D/extract.jsonl (10 lines)`

`&nbsp;&nbsp;- workers/member_D/riders.jsonl (14 lines)`

`&nbsp;&nbsp;- workers/member_D/run_log.json`

`&nbsp;&nbsp;- workers/member_D/DONE.json`

`Functions exposed:  - phase1_extract.main(argv) / run(flush)`

`&nbsp;&nbsp;- phase1_extract.load_header(), models() -> (header, Variant, Extraction)`

`&nbsp;&nbsp;- phase1_extract.validate_variant(rec, header, pages, rider_evidence)`

`&nbsp;&nbsp;- phase1_extract.load_worker(dir) -> variants, rates, riders, complete_ids, done`

`Counts:  - assigned ids: 5`

`&nbsp;&nbsp;- ids done: 5/5`

`&nbsp;&nbsp;- variants: 10`

`&nbsp;&nbsp;- variants per id: {'FAR-04': 1, 'MET-02': 1, 'MET-06': 4, 'MET-08': 3, 'NLI-03': 1}`

`&nbsp;&nbsp;- rate rows: 0`

`&nbsp;&nbsp;- riders: 14`

`&nbsp;&nbsp;- premium_source: {'none': 3, 'stated_minimum': 7}`

`&nbsp;&nbsp;- variants with CHECK warnings: 10`

`&nbsp;&nbsp;- variants missing evidence: 0`

`&nbsp;&nbsp;- variants with a null mandatory field: 4`

`&nbsp;&nbsp;- scanned PDFs: ['MET-02', 'MET-06', 'MET-08']`

`&nbsp;&nbsp;- text-schema fallback ids: none`

`&nbsp;&nbsp;- failed this run: none`

`&nbsp;&nbsp;- api calls this run: 0`

`&nbsp;&nbsp;- cache hits this run: 0`

`Model IDs:  - extract (in order): ['models/gemini-3.6-flash', 'models/gemini-3.5-flash']`

`&nbsp;&nbsp;- used per id: {'FAR-04': 'models/gemini-3.6-flash', 'MET-02': 'models/gemini-3.6-flash', 'MET-06': 'models/gemini-3.6-flash', 'MET-08': 'models/gemini-3.6-flash', 'NLI-03': 'models/gemini-3.6-flash'}`

`Tests:  - header: 53 columns, all 10 code columns present: PASS`

`&nbsp;&nbsp;- extract.jsonl integrity: 5 complete ids, 0 unfinished, 0 unreadable lines`

`&nbsp;&nbsp;- range/enum checks: 0 variants flagged (kept, see extraction_notes)`

`&nbsp;&nbsp;- evidence check: 0 variants have non-null fields without evidence`

`Known unknowns:  - scanned PDFs (check against the page images): ['MET-02', 'MET-06', 'MET-08']`

`&nbsp;&nbsp;- plan_category, profit_bonus, accidental_benefit have no definition in the spec: values are Gemini's reading of the brochure`

`Next phase must not assume:  - any row is verified (all are verification_status=draft)`

`&nbsp;&nbsp;- a rider with empty variant_id belongs to one variant (it covers the whole brochure)`

`&nbsp;&nbsp;- premium data is complete (see premium_source counts)`

&nbsp;

`=== PHASE 2 HANDOFF ===`

`Written: 2026-12-03T11:11:36 by worker D`

`Status: PASS (4 warnings)`

`Schema version: v2 (53 columns); catalogue_version e541a7ab2c1fba69a1ec7d06deebf44c9ce459ba4274b7527ce41d926040682e`

`Files written:  - bundle/cards.json`

`&nbsp;&nbsp;- bundle/catalogue_version.txt`

`&nbsp;&nbsp;- bundle/chroma_policy.zip`

`&nbsp;&nbsp;- bundle/dualsurance.db`

`&nbsp;&nbsp;- bundle/logos/FAR.png`

`&nbsp;&nbsp;- bundle/logos/MET.png`

`&nbsp;&nbsp;- bundle/policies_master.csv`

`&nbsp;&nbsp;- bundle/policy_ids.json`

`&nbsp;&nbsp;- bundle/policy_vectors.npy`

`&nbsp;&nbsp;- bundle/rates.csv`

`&nbsp;&nbsp;- bundle/riders.csv`

`&nbsp;&nbsp;- bundle/summaries/FAR-01.txt`

`&nbsp;&nbsp;- bundle/summaries/FAR-02.txt`

`&nbsp;&nbsp;- bundle/summaries/FAR-03.txt`

`&nbsp;&nbsp;- bundle/summaries/FAR-04.txt`

`&nbsp;&nbsp;- bundle/summaries/FAR-05.txt`

`&nbsp;&nbsp;- bundle/summaries/FAR-06.txt`

`&nbsp;&nbsp;- bundle/summaries/MET-01.txt`

`&nbsp;&nbsp;- bundle/summaries/MET-02.txt`

`&nbsp;&nbsp;- bundle/summaries/MET-03.txt`

`&nbsp;&nbsp;- bundle/summaries/MET-04.txt`

`&nbsp;&nbsp;- bundle/summaries/MET-05.txt`

`&nbsp;&nbsp;- bundle/summaries/MET-06.txt`

`&nbsp;&nbsp;- bundle/summaries/MET-07.txt`

`&nbsp;&nbsp;- bundle/summaries/MET-08.txt`

`&nbsp;&nbsp;- bundle/summaries/NLI-01.txt`

`&nbsp;&nbsp;- bundle/summaries/NLI-02.txt`

`&nbsp;&nbsp;- bundle/summaries/NLI-03.txt`

`&nbsp;&nbsp;- bundle/summaries/NLI-04.txt`

`&nbsp;&nbsp;- bundle/summaries/NLI-05.txt`

`&nbsp;&nbsp;- bundle/summaries/NLI-06.txt`

`&nbsp;&nbsp;- bundle/bundle_manifest.json`

`Functions exposed:  - merge.build_bundle(argv)  (python run.py bundle [--allow-partial], WORKER D)`

`&nbsp;&nbsp;- phase2_index.load_embedder(), embed_texts(texts, batch_size=4) -> float32 (n, 1024)`

`&nbsp;&nbsp;- phase2_index.load_summary(policy_id), validate_summary(text, headings)`

`&nbsp;&nbsp;- bundle/policy_vectors.npy row i == policy_index.vector_row i == policy_ids.json[i]`

`Counts:  - rates: 152`

`&nbsp;&nbsp;- riders: 38`

`&nbsp;&nbsp;- claim_metrics: 0`

`&nbsp;&nbsp;- policies: 20`

`&nbsp;&nbsp;- variants: 26`

`&nbsp;&nbsp;- chroma: 20`

`&nbsp;&nbsp;- rates_rejected: 0`

`&nbsp;&nbsp;- riders_rejected: 0`

`&nbsp;&nbsp;- residual_unsupported: 1`

`&nbsp;&nbsp;- variants_null_mandatory: 13`

`Model IDs:  - extract: models/gemini-3.5-flash-lite`

`&nbsp;&nbsp;- fallback: models/gemini-3.6-flash`

`&nbsp;&nbsp;- fast: gemini-flash-lite-latest`

`&nbsp;&nbsp;- embed: BAAI/bge-m3`

`&nbsp;&nbsp;- embed_revision: 5617a9f61b028005a4858fdac845db406aefb181`

`&nbsp;&nbsp;- dim: 1024`

`Tests:  - catalogue_version.txt == sha256(policies_master.csv): PASS`

`&nbsp;&nbsp;- no duplicates (registry ids, variant_id, npz ids, summary files): PASS`

`&nbsp;&nbsp;- registry ids == distinct master policy_ids: PASS`

`&nbsp;&nbsp;- registry == master == summaries == npz == 20: PASS`

`&nbsp;&nbsp;- phase2/DONE.json for every worker: PASS`

`&nbsp;&nbsp;- every bundled policy has >= 1 verified row: PASS`

`&nbsp;&nbsp;- vectors float32, dim 1024, |norm-1| < 1e-3: PASS`

`&nbsp;&nbsp;- one embed model + one revision across all npz: PASS`

`&nbsp;&nbsp;- npz summary_sha256 == current summary file: PASS`

`&nbsp;&nbsp;- every summary passes validate_summary: PASS`

`&nbsp;&nbsp;- grounding report present and not failed: PASS`

`&nbsp;&nbsp;- no residual_unsupported summaries: WARN (ids=['FAR-05'])`

`&nbsp;&nbsp;- C.COMPANY_NAMES has no '<' placeholder: PASS`

`&nbsp;&nbsp;- variants with a NULL mandatory field == 13 (Handoff 1): PASS`

`&nbsp;&nbsp;- sqlite integrity_check=ok; rows {'claim_metrics': 0, 'meta': 9, 'policies': 26, 'policy_index': 20, 'rates': 152, 'riders': 38}`

`&nbsp;&nbsp;- chroma zip reopened: count 20 == 20; cosine self-distance ~0`

`&nbsp;&nbsp;- smoke test: Chroma top 1 scores as high as the dot-product top 1 for 3/3 queries`

`&nbsp;&nbsp;- smoke test relevance: HUMAN CHECK (the code cannot judge relevance)`

`Known unknowns:  - claim_metrics: NO SOURCE, table is EMPTY`

`&nbsp;&nbsp;- premium data incomplete (RATE COLLECTION REQUIRED); rates.csv covers MET-03 only, per 1,000 BDT SA`

`&nbsp;&nbsp;- rates.csv / riders.csv not re-validated by finalize; rejected here: rates 0, riders 0`

`&nbsp;&nbsp;- brochure_url missing for all 20 policies (cards have no links)`

`&nbsp;&nbsp;- plan_category, profit_bonus, accidental_benefit have no spec definition (display only)`

`&nbsp;&nbsp;- variants with a NULL mandatory field: 13 (kept as NULL)`

`&nbsp;&nbsp;- no residual_unsupported summaries: ids=['FAR-05']`

`&nbsp;&nbsp;- master/claim_metrics.csv not found: no claim_metrics.csv in bundle`

`&nbsp;&nbsp;- master/claim_metrics.csv not found: claim_metrics table created EMPTY (never invent claim data)`

`&nbsp;&nbsp;- no logo in assets/logos for company codes ['NLI'] (cards show no image)`

`Next phase must not assume:  - a Chroma metadata key is always present: a MISSING key means unknown, keep the policy`

`&nbsp;&nbsp;- premium data is complete: 'Premium on request' means unknown`

`&nbsp;&nbsp;- claim_metrics has rows (it may be EMPTY)`

`&nbsp;&nbsp;- every summary sentence is grounded: residual_unsupported ids = ['FAR-05']`

`&nbsp;&nbsp;- the smoke test proves relevance: it is human-judged`

`&nbsp;&nbsp;- a NULL age/term means 0: it means not stated`

`&nbsp;&nbsp;- vectors match any embedder: queries must use BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181, normalize_embeddings=True`

&nbsp;

`=== PHASE 2 HANDOFF ===`

`Written: 2026-12-03T10:23:48 by worker A`

`Status: PASS (profile final, phase2/DONE.json written)`

`Schema version: v2; summaries use 11 headings from templates/summary_template.md (markdown '## Heading')`

`Files written:  - workers/member_A/phase2/summaries/FAR-03.txt`

`&nbsp;&nbsp;- workers/member_A/phase2/summaries/MET-01.txt`

`&nbsp;&nbsp;- workers/member_A/phase2/summaries/MET-05.txt`

`&nbsp;&nbsp;- workers/member_A/phase2/summaries/NLI-02.txt`

`&nbsp;&nbsp;- workers/member_A/phase2/summaries/NLI-06.txt`

`&nbsp;&nbsp;- workers/member_A/phase2/grounding/<id>.json`

`&nbsp;&nbsp;- workers/member_A/phase2/run_log.json`

`&nbsp;&nbsp;- workers/member_A/phase2/embeddings.npz`

`&nbsp;&nbsp;- workers/member_A/phase2/DONE.json`

`Functions exposed:  - phase2_index.main(argv)`

`&nbsp;&nbsp;- phase2_index.load_embedder(), embed_texts(texts)`

`&nbsp;&nbsp;- phase2_index.load_summary(policy_id), validate_summary(text, headings)`

`Counts:  - assigned ids: 5`

`&nbsp;&nbsp;- ids valid: 5/5`

`&nbsp;&nbsp;- embedded: 5`

`&nbsp;&nbsp;- grounding status: {'pass_after_regen': 2, 'pass': 3}`

`&nbsp;&nbsp;- regenerations this run: 1`

`&nbsp;&nbsp;- residual unsupported: none`

`&nbsp;&nbsp;- failed this run: none`

`&nbsp;&nbsp;- api calls this run: 9`

`&nbsp;&nbsp;- cache hits this run: 0`

`Model IDs:  - summary/grounding (in order): ['models/gemini-3.5-flash-lite', 'models/gemini-3.6-flash']`

`&nbsp;&nbsp;- used: ['models/gemini-3.5-flash-lite']`

`&nbsp;&nbsp;- embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181`

`Tests:  - validate_summary: 5/5 valid`

`&nbsp;&nbsp;- embeddings: shape (5, 1024), float32, |norm-1| < 1e-3: PASS`

`Known unknowns:  - fallback: CUDA not available: embedding on CPU (slower, same vectors up to float error)`

`Next phase must not assume:  - every summary sentence is grounded (see residual_unsupported)`

`&nbsp;&nbsp;- premium data is complete (RATE COLLECTION REQUIRED)`

&nbsp;

`=== PHASE 2 HANDOFF ===`

`Written: 2026-12-03T09:48:56 by worker B`

`Status: PASS (profile final, phase2/DONE.json written)`

`Schema version: v2; summaries use 11 headings from templates/summary_template.md (markdown '## Heading')`

`Files written:  - workers/member_B/phase2/summaries/FAR-02.txt`

`&nbsp;&nbsp;- workers/member_B/phase2/summaries/FAR-06.txt`

`&nbsp;&nbsp;- workers/member_B/phase2/summaries/MET-04.txt`

`&nbsp;&nbsp;- workers/member_B/phase2/summaries/NLI-01.txt`

`&nbsp;&nbsp;- workers/member_B/phase2/summaries/NLI-05.txt`

`&nbsp;&nbsp;- workers/member_B/phase2/grounding/<id>.json`

`&nbsp;&nbsp;- workers/member_B/phase2/run_log.json`

`&nbsp;&nbsp;- workers/member_B/phase2/embeddings.npz`

`&nbsp;&nbsp;- workers/member_B/phase2/DONE.json`

`Functions exposed:  - phase2_index.main(argv)`

`&nbsp;&nbsp;- phase2_index.load_embedder(), embed_texts(texts)`

`&nbsp;&nbsp;- phase2_index.load_summary(policy_id), validate_summary(text, headings)`

`Counts:  - assigned ids: 5`

`&nbsp;&nbsp;- ids valid: 5/5`

`&nbsp;&nbsp;- embedded: 5`

`&nbsp;&nbsp;- grounding status: {'pass_after_regen': 1, 'pass': 4}`

`&nbsp;&nbsp;- regenerations this run: 0`

`&nbsp;&nbsp;- residual unsupported: none`

`&nbsp;&nbsp;- failed this run: none`

`&nbsp;&nbsp;- api calls this run: 7`

`&nbsp;&nbsp;- cache hits this run: 0`

`Model IDs:  - summary/grounding (in order): ['models/gemini-3.5-flash-lite', 'models/gemini-3.6-flash']`

`&nbsp;&nbsp;- used: ['models/gemini-3.5-flash-lite', 'models/gemini-3.6-flash']`

`&nbsp;&nbsp;- embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181`

`Tests:  - validate_summary: 5/5 valid`

`&nbsp;&nbsp;- embeddings: shape (5, 1024), float32, |norm-1| < 1e-3: PASS`

`Known unknowns:  - fallback: CUDA not available: embedding on CPU (slower, same vectors up to float error)`

`Next phase must not assume:  - every summary sentence is grounded (see residual_unsupported)`

`&nbsp;&nbsp;- premium data is complete (RATE COLLECTION REQUIRED)`

&nbsp;

`=== PHASE 2 HANDOFF ===`

`Written: 2026-12-03T10:01:25 by worker C`

`Status: PASS (profile final, phase2/DONE.json written)`

`Schema version: v2; summaries use 11 headings from templates/summary_template.md (markdown '## Heading')`

`Files written:  - workers/member_C/phase2/summaries/FAR-01.txt`

`&nbsp;&nbsp;- workers/member_C/phase2/summaries/FAR-05.txt`

`&nbsp;&nbsp;- workers/member_C/phase2/summaries/MET-03.txt`

`&nbsp;&nbsp;- workers/member_C/phase2/summaries/MET-07.txt`

`&nbsp;&nbsp;- workers/member_C/phase2/summaries/NLI-04.txt`

`&nbsp;&nbsp;- workers/member_C/phase2/grounding/<id>.json`

`&nbsp;&nbsp;- workers/member_C/phase2/run_log.json`

`&nbsp;&nbsp;- workers/member_C/phase2/embeddings.npz`

`&nbsp;&nbsp;- workers/member_C/phase2/DONE.json`

`Functions exposed:  - phase2_index.main(argv)`

`&nbsp;&nbsp;- phase2_index.load_embedder(), embed_texts(texts)`

`&nbsp;&nbsp;- phase2_index.load_summary(policy_id), validate_summary(text, headings)`

`Counts:  - assigned ids: 5`

`&nbsp;&nbsp;- ids valid: 5/5`

`&nbsp;&nbsp;- embedded: 5`

`&nbsp;&nbsp;- grounding status: {'pass_after_regen': 1, 'residual_unsupported': 1, 'pass': 3}`

`&nbsp;&nbsp;- regenerations this run: 1`

`&nbsp;&nbsp;- residual unsupported: ['FAR-05']`

`&nbsp;&nbsp;- failed this run: none`

`&nbsp;&nbsp;- api calls this run: 9`

`&nbsp;&nbsp;- cache hits this run: 4`

`Model IDs:  - summary/grounding (in order): ['models/gemini-3.5-flash-lite', 'models/gemini-3.6-flash']`

`&nbsp;&nbsp;- used: ['models/gemini-3.5-flash-lite']`

`&nbsp;&nbsp;- embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181`

`Tests:  - validate_summary: 5/5 valid`

`&nbsp;&nbsp;- embeddings: shape (5, 1024), float32, |norm-1| < 1e-3: PASS`

`Known unknowns:  - residual unsupported sentences: ['FAR-05']`

`&nbsp;&nbsp;- fallback: CUDA not available: embedding on CPU (slower, same vectors up to float error)`

`Next phase must not assume:  - every summary sentence is grounded (see residual_unsupported)`

`&nbsp;&nbsp;- premium data is complete (RATE COLLECTION REQUIRED)`

&nbsp;

`=== PHASE 2 HANDOFF ===`

`Written: 2026-12-03T11:09:51 by worker D`

`Status: PASS (profile final, phase2/DONE.json written)`

`Schema version: v2; summaries use 11 headings from templates/summary_template.md (markdown '## Heading')`

`Files written:  - workers/member_D/phase2/summaries/FAR-04.txt`

`&nbsp;&nbsp;- workers/member_D/phase2/summaries/MET-02.txt`

`&nbsp;&nbsp;- workers/member_D/phase2/summaries/MET-06.txt`

`&nbsp;&nbsp;- workers/member_D/phase2/summaries/MET-08.txt`

`&nbsp;&nbsp;- workers/member_D/phase2/summaries/NLI-03.txt`

`&nbsp;&nbsp;- workers/member_D/phase2/grounding/<id>.json`

`&nbsp;&nbsp;- workers/member_D/phase2/run_log.json`

`&nbsp;&nbsp;- workers/member_D/phase2/embeddings.npz`

`&nbsp;&nbsp;- workers/member_D/phase2/DONE.json`

`Functions exposed:  - phase2_index.main(argv)`

`&nbsp;&nbsp;- phase2_index.load_embedder(), embed_texts(texts)`

`&nbsp;&nbsp;- phase2_index.load_summary(policy_id), validate_summary(text, headings)`

`Counts:  - assigned ids: 5`

`&nbsp;&nbsp;- ids valid: 5/5`

`&nbsp;&nbsp;- embedded: 5`

`&nbsp;&nbsp;- grounding status: {'pass_after_regen': 1, 'pass': 4}`

`&nbsp;&nbsp;- regenerations this run: 0`

`&nbsp;&nbsp;- residual unsupported: none`

`&nbsp;&nbsp;- failed this run: none`

`&nbsp;&nbsp;- api calls this run: 0`

`&nbsp;&nbsp;- cache hits this run: 0`

`Model IDs:  - summary/grounding (in order): ['models/gemini-3.5-flash-lite', 'models/gemini-3.6-flash']`

`&nbsp;&nbsp;- used: ['models/gemini-3.5-flash-lite']`

`&nbsp;&nbsp;- embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181`

`Tests:  - validate_summary: 5/5 valid`

`&nbsp;&nbsp;- embeddings: shape (5, 1024), float32, |norm-1| < 1e-3: PASS`

`Known unknowns:  - fallback: CUDA not available: embedding on CPU (slower, same vectors up to float error)`

`Next phase must not assume:  - every summary sentence is grounded (see residual_unsupported)`

`&nbsp;&nbsp;- premium data is complete (RATE COLLECTION REQUIRED)`

&nbsp;

`=== PHASE 3 HANDOFF ===`

`Written: 2026-12-03T19:24:06 by worker D`

`Status: PASS (profile final; method Symmetric Need-Product Filtering (SNPF))`

`Schema version: catalogue_version e541a7ab2c1fba69a1ec7d06deebf44c9ce459ba4274b7527ce41d926040682e; reads bundle/dualsurance.db (in-memory copy)`

`Files written:  - workers/member_D/phase3/selftest.json`

`&nbsp;&nbsp;- sessions/D/<uuid4>/profile.json, filter_log.csv, filter_result.json (by save_session)`

`Functions exposed:  - phase3_filter.UserProfile (Pydantic v2, extra=forbid)`

`&nbsp;&nbsp;- phase3_filter.normalize(profile) -> dict (term rule, need breakdown, flags)`

`&nbsp;&nbsp;- phase3_filter.hard_filter(profile) -> FilterResult (fit_scores, decision_log)`

`&nbsp;&nbsp;- phase3_filter.need_document(profile) -> 11-heading ideal-policy text`

`&nbsp;&nbsp;- phase3_filter.semantic_scores(result, profile), rank(result, semantic)`

`&nbsp;&nbsp;- phase3_filter.save_session(profile, result) -> session_id; load_session(id)`

`Counts:  - young single: {'eligible': 5, 'unverified': 5, 'relaxed': [], 'mandatory violations': 0}`

`&nbsp;&nbsp;- parent of 2: {'eligible': 3, 'unverified': 6, 'relaxed': [], 'mandatory violations': 0}`

`&nbsp;&nbsp;- age 58: {'eligible': 3, 'unverified': 1, 'relaxed': ['term'], 'mandatory violations': 0}`

`&nbsp;&nbsp;- age 66 (expect 0): {'eligible': 0, 'unverified': 0, 'relaxed': [], 'mandatory violations': 0}`

`&nbsp;&nbsp;- health-interested: {'eligible': 7, 'unverified': 6, 'relaxed': [], 'mandatory violations': 0}`

`&nbsp;&nbsp;- budget below all premiums: {'eligible': 6, 'unverified': 1, 'relaxed': [], 'mandatory violations': 0}`

`&nbsp;&nbsp;- extra: no child, education: {'eligible': 9, 'unverified': 8, 'relaxed': ['term', 'budget', 'purpose'], 'mandatory violations': 0}`

`&nbsp;&nbsp;- extra: Islamic only: {'eligible': 5, 'unverified': 7, 'relaxed': [], 'mandatory violations': 0}`

`&nbsp;&nbsp;- fuzz: {'profiles': 500, 'n_problems': 0, 'relaxation_rate': 0.418, 'zero_result_rate': 0.208, 'kept_mean': 6.84}`

`Model IDs:  - llm: none (Phase 3 makes no Gemini calls)`

`&nbsp;&nbsp;- embed (optional semantic_scores): BAAI/bge-m3 at the bundle revision`

`Tests:  - young single: PASS`

`&nbsp;&nbsp;- parent of 2: PASS`

`&nbsp;&nbsp;- age 58: PASS`

`&nbsp;&nbsp;- age 66 (expect 0): PASS`

`&nbsp;&nbsp;- health-interested: PASS`

`&nbsp;&nbsp;- budget below all premiums: PASS`

`&nbsp;&nbsp;- extra: no child, education: PASS`

`&nbsp;&nbsp;- extra: Islamic only: PASS`

`&nbsp;&nbsp;- zero mandatory violations (scenarios): PASS`

`&nbsp;&nbsp;- fuzz 500 profiles: PASS`

`&nbsp;&nbsp;- latency p50 2.25 / p95 5.81 / max 14.29 ms < 50: PASS`

`&nbsp;&nbsp;- session round trip: PASS`

`Known unknowns:  - gender is not asked: rate-table premiums use the lower of the male/female yearly rate`

`&nbsp;&nbsp;- premium unknown (no rate row, no stated minimum) at age 30: ['FAR-04', 'FAR-05', 'MET-01', 'MET-02', 'MET-04', 'MET-05', 'NLI-01', 'NLI-02', 'NLI-03', 'NLI-04', 'NLI-05', 'NLI-06']`

`&nbsp;&nbsp;- is_islamic NULL: ['FAR-01', 'FAR-02', 'FAR-03', 'FAR-04', 'FAR-05', 'FAR-06', 'MET-01', 'MET-02', 'MET-03', 'MET-04', 'MET-05', 'MET-06', 'MET-07', 'NLI-01', 'NLI-02', 'NLI-03', 'NLI-04', 'NLI-05'] (islamic_pref=yes keeps them as unknown:islamic)`

`&nbsp;&nbsp;- max_entry_age NULL: ['NLI-04'] -> can only ever be unverified_ids`

`&nbsp;&nbsp;- max_sum_assured_bdt NULL: 17 policies -> cover_capacity mostly unknown`

`&nbsp;&nbsp;- constants (retirement age, independence age, real rate, 10% premium guide) are documented assumptions`

`Next phase must not assume:  - unverified_ids are confirmed eligible: a mandatory field is NULL, show 'confirm with insurer'`

`&nbsp;&nbsp;- a premium_estimate is a quote: it is the cheapest allowed policy (min SA), or the stated minimum`

`&nbsp;&nbsp;- relaxed_rules empty means every preference matched: check soft_flags 'unknown:' entries too`

`&nbsp;&nbsp;- fit_score is a filter-agreement score, not a suitability judgement by an expert`

`&nbsp;&nbsp;- need_document is deterministic; if Phase 4 uses HyDE, embed both with the same model and revision`

&nbsp;

`=== PHASE 4 HANDOFF ===`

`Written: 2026-12-04T09:07:44 by worker D`

`Status: PASS (3 warnings) (profile final)`

`Schema version: HyDE hyde-v1: 3 header lines + the 11 headings of templates/summary_template.md; unknowns = 'Not specified by the visitor.'`

`Files written:  - workers/member_D/phase4/run_log.json`

`&nbsp;&nbsp;- workers/member_D/phase4/samples/<session>.{llm,template}.txt`

`&nbsp;&nbsp;- cache/hyde/D/<ab>/<sha256>.json (validated LLM text)`

`&nbsp;&nbsp;- /content/chroma_users collection 'user_hyde_queries' (local, not Drive)`

`&nbsp;&nbsp;- sessions/D/p4test-*/hyde.txt`

`Functions exposed:  - phase4_hyde.hyde_text(norm_profile) -> (text, path in {'llm','cache','template'})`

`&nbsp;&nbsp;- phase4_hyde.hyde(norm_profile, use_llm=True) -> dict (text, path, reason, problems, ms, key)`

`&nbsp;&nbsp;- phase4_hyde.build_template_hyde(norm_profile) -> str (deterministic, always valid)`

`&nbsp;&nbsp;- phase4_hyde.hyde_vector(text) -> float32 (1024,), unit norm, checked vs bundle_manifest.json`

`&nbsp;&nbsp;- phase4_hyde.store_hyde_async(session_id, text, vec, path='') -> Future; flush_stores()`

`&nbsp;&nbsp;- phase4_hyde.audit() -> dict (policy count unchanged, user collection separate)`

`Counts:  - sessions: 6`

`&nbsp;&nbsp;- LLM path (llm/cache/template): {'llm': 5, 'cache': 0, 'template': 1}`

`&nbsp;&nbsp;- texts failing validation: 0`

`&nbsp;&nbsp;- timing: {'llm_text_ms': {'n': 5, 'p50': 2014.1, 'max': 4133.7}, 'template_text_ms': {'p50': 0.5, 'max': 1.0}, 'embed_ms (uncached)': {'n': 11, 'p50': 5846.8, 'max': 8046.8}, 'online_text_plus_embed_ms': {'p50': 9199.3, 'max': 10539.6}, 'embedder_load_ms': 82099, 'hyde_timeout_s': 6, 'gemini_deadline_s': 10, 'device': 'cpu'}`

`&nbsp;&nbsp;- cosine LLM vs template (per session): {'age 58': 1.0, 'age 66 (expect 0)': 0.964, 'budget below all premiums': 0.97, 'health-interested': 0.962, 'parent of 2': 0.969, 'young single': 0.955}`

`&nbsp;&nbsp;- policy collection count before/after: 20/20`

`&nbsp;&nbsp;- user collection count: 11`

`Model IDs:  - hyde: gemini-flash-lite-latest`

`&nbsp;&nbsp;- temperature: 0.2`

`&nbsp;&nbsp;- visitor_budget_s: 6`

`&nbsp;&nbsp;- gemini_request_deadline_s: 10`

`&nbsp;&nbsp;- embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181, dim 1024, normalize_embeddings=True`

`Tests:  - 11 headings in order, 1-4 sentences, no markdown (phase2.validate_summary) on every text: PASS`

`&nbsp;&nbsp;- no insurer/product names; every number copied from the profile: checked per text`

`&nbsp;&nbsp;- template deterministic (built twice, identical): checked per session`

`&nbsp;&nbsp;- embedder == bundle manifest (model, dim, revision): PASS`

`&nbsp;&nbsp;- smoke queries re-embedded == manifest smoke_test (same top-1, scores within 0.01): PASS`

`&nbsp;&nbsp;- audit: policy count 20 == policy_ids.json 20 == manifest, zip sha256 == manifest and unchanged, user store separate: PASS`

`&nbsp;&nbsp;- top-3 preview per session: HUMAN CHECK (see run_log.json)`

`Known unknowns:  - embedding takes ~5.8s per text on CPU: use a GPU runtime for the live app (same vectors), or accept the delay`

`&nbsp;&nbsp;- LLM path fell back to the template for 1/6 sessions`

`&nbsp;&nbsp;- policy documents in Chroma have no 'Policy name/Company/Policy type' lines but HyDE text does: ablate with/without header lines in Phase 6`

`&nbsp;&nbsp;- fallback: config.EMBED_REVISION is None: pinned to the bundle revision 5617a9f61b028005a4858fdac845db406aefb181 for this process (set it in config.py to make this permanent)`

`&nbsp;&nbsp;- fallback: Gemini needs a request deadline >= 10s: requests use 10s, the visitor waits at most HYDE_TIMEOUT_S=6s; a slower answer finishes in the background and is cached for the next identical profile`

`&nbsp;&nbsp;- fallback: llm.gemini_text has no max_output_tokens parameter: output length is bounded by the prompt and the 1-4 sentence validation only`

`&nbsp;&nbsp;- HyDE wording is LLM-generated: the template path is the reproducible baseline`

`Next phase must not assume:  - the HyDE text is ever a real policy: it states visitor needs only`

`&nbsp;&nbsp;- path == 'llm': quota, timeout or invalid output gives 'template' (check the path and reason fields)`

`&nbsp;&nbsp;- user_hyde_queries persists: it lives in /content and is lost when the runtime resets`

`&nbsp;&nbsp;- store_hyde_async has finished when the response is sent: call flush_stores() before reading it back`

&nbsp;

`=== PHASE 5 HANDOFF ===`

`Written: 2026-12-05T19:49:19 by worker D`

`Status: PARTIAL (1 warnings) (profile final)`

`Schema version: phase5-result-v1; scoring v2 final = alpha*S_sem + beta*S_lex + (1-alpha-beta)*S_struct - 0.05*unverified; catalogue e541a7ab2c1f`

`Files written:  - workers/member_D/phase5/run_log.json`

`&nbsp;&nbsp;- workers/member_D/phase5/samples/<scenario>.json`

`&nbsp;&nbsp;- workers/member_D/phase5/app_log.jsonl (app errors)`

`&nbsp;&nbsp;- cache/phase5/D/section_vectors_*.npz, lexical_*.json`

`&nbsp;&nbsp;- sessions/D/<sid>/recommendation.json, latency.json (+ Phase 3 files, hyde.txt)`

`Functions exposed:  - phase5_rank.get_engine() -> Engine (loaded once per process)`

`&nbsp;&nbsp;- Engine.recommend(profile, *, hyde_mode=None, weights=None, diversity=True, session=True) -> Result dict`

`&nbsp;&nbsp;- Engine.start_speculative(partial_profile, visitor=None, delay=0) -> job_id; Engine.get_result(profile, job_id)`

`&nbsp;&nbsp;- Engine.preview(profile) -> eligible/unverified counts (SQL filter only)`

`&nbsp;&nbsp;- phase5_rank.check_result(engine, profile, filter_result, result) -> hard-check problems`

`&nbsp;&nbsp;- phase5_app.build_app(engine) -> gr.Blocks; phase5_app.launch(share=True) -> public URL`

`Counts:  - runs: 16`

`&nbsp;&nbsp;- picks per scenario [llm]: {'young single': ['NLI-03', 'MET-06', 'NLI-02'], 'parent of 2': ['FAR-02', 'MET-01', 'MET-06'], 'age 58': ['FAR-04', 'MET-06', 'MET-07'], 'age 66 (expect 0)': [], 'health-interested': ['MET-01', 'FAR-04', 'NLI-03'], 'budget below all premiums': ['FAR-04', 'NLI-03', 'MET-01'], 'extra: no child, education': ['MET-06', 'FAR-03', 'FAR-01'], 'extra: Islamic only': ['MET-01', 'NLI-03', 'MET-06']}`

`&nbsp;&nbsp;- latency summary: {'device': 'cuda', 'gpu': 'Tesla T4', 'runs_per_profile': 10, 'first_p50_ms': 2835.8, 'first_max_ms': 5240.06, 'warm_p50_ms': 27.3, 'warm_p95_ms': 488.4, 'speculative_p50_ms': 31.1, 'speculative_hits': 7, 'speculative_n': 7, 'p95_target_ms': None, 'measured_from': 'submit'}`

`&nbsp;&nbsp;- gemini calls in test: 14`

`&nbsp;&nbsp;- engine load ms: {'bundle': 3776.4, 'policies': 3.5, 'riders': 0.4, 'links': 161.1, 'weights': 1051.9, 'embedder': 68072.3, 'sections': 18266.7, 'lexical': 33.3, 'total': 91366.2}`

`&nbsp;&nbsp;- packages: {'packages': {'FlagEmbedding': '1.4.2', 'accelerate': '1.16.0', 'chromadb': '1.5.9', 'datasets': '4.8.5', 'google-genai': '2.12.1', 'gradio': '6.33.0', 'numpy': '2.4.6', 'peft': '0.22.0', 'sentence-transformers': '6.3.0', 'torch': '2.14.1+cu130', 'transformers': '5.24.0'}, 'bundle_packages': {'chromadb': '1.5.9', 'google-genai': '2.12.1', 'numpy': '2.4.6', 'sentence-transformers': '6.3.0', 'torch': '2.14.1+cpu'}, 'installed_now': ['chromadb==1.5.9', 'sentence-transformers==6.3.0', 'gradio==6.33.0', 'FlagEmbedding==1.4.2'], 'core_drift': {}, 'flagembedding_import': "ModuleNotFoundError: No module named 'transformers.modeling_attn_mask_utils'"}`

`Model IDs:  - embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181, normalize_embeddings=True`

`&nbsp;&nbsp;- lexical: {'available': False, 'reason': "ModuleNotFoundError: No module named 'transformers.modeling_attn_mask_utils'"}`

`&nbsp;&nbsp;- hyde: gemini-flash-lite-latest (HYDE_MODE=llm)`

`&nbsp;&nbsp;- weights: {'alpha': 0.5555555555555556, 'beta': 0.0, 'requested': {'alpha': 0.5, 'beta': 0.1}, 'source': 'defaults', 'lexical_available': False, 'rescaled': True, 'struct': 0.4444444444}`

`Tests:  - ids within Phase 3 eligible ∪ unverified; 0 mandatory violations; age 66 -> 0 picks with reasons, no Gemini call, no embedding; <= 2 places per insurer after a diversity swap; every match reason has a same-field evidence page, none website-sourced; claim numbers only with year, metric, source and as-of, risk badge when low; no '<official name>' placeholder; scores in range; final reproducible: PASS`

`&nbsp;&nbsp;- session round trip (Drive sessions + HyDE store): PASS`

`&nbsp;&nbsp;- 3 profiles' picks and match reasons: HUMAN CHECK (notebook Step 8)`

`Known unknowns:  - lexical signal unavailable: ModuleNotFoundError: No module named 'transformers.modeling_attn_mask_utils'`

`&nbsp;&nbsp;- fallback: claim_metrics is empty in the bundle: using master/claim_metrics.csv until WORKER D rebuilds the bundle (python run.py bundle)`

`&nbsp;&nbsp;- fallback: no logo file for ['NLI'] in bundle/logos or assets/logos: a text wordmark is shown`

`&nbsp;&nbsp;- fallback: bundle/weights.json not found: weights alpha=0.5, beta=0.1 (defaults)`

`&nbsp;&nbsp;- fallback: doc 7.5 section-weights table missing: S_sem uses equal weights over the known sections`

`&nbsp;&nbsp;- fallback: S_struct table missing from the doc: pass=1, relaxed fail=0, unknown and n/a left out`

`&nbsp;&nbsp;- fallback: F1 decision pending: HYDE_MODE='llm' is the default, not a documented decision`

`&nbsp;&nbsp;- fallback: no PHASE5_P95_TARGET_MS: latency is reported only (no PASS/FAIL gate)`

`&nbsp;&nbsp;- fallback: lexical signal unavailable (ModuleNotFoundError: No module named 'transformers.modeling_attn_mask_utils'): beta=0, alpha rescaled to alpha/(1-beta)`

`Next phase must not assume:  - relative strength is a probability: it is min-max of final within the eligible candidates`

`&nbsp;&nbsp;- a premium_basis is a quote: it is the cheapest allowed policy (rate table x min SA) or the stated minimum`

`&nbsp;&nbsp;- unverified picks are confirmed eligible: a mandatory field is NULL ('Verify eligibility with the insurer')`

`&nbsp;&nbsp;- S_lex is always on: lexical may be unavailable (beta=0, alpha rescaled; see result['weights'])`

`&nbsp;&nbsp;- the section-weights / S_struct tables / F1 decision are final: defaults while doc 9c is empty`

`&nbsp;&nbsp;- user_hyde_queries persists: /content is wiped on runtime reset (sessions/<W>/<sid>/hyde.txt stays)`

&nbsp;

&nbsp;

`######## phase3_filter.UserProfile ########`

&nbsp;

`class UserProfile(BaseModel):`

`&nbsp;&nbsp;&nbsp;&nbsp;"""Questionnaire answers. extra='forbid': a name, phone or email field is rejected, so it is never stored."""`

`&nbsp;&nbsp;&nbsp;&nbsp;model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;age: int = Field(..., ge=AGE_MIN, le=AGE_MAX)`

`&nbsp;&nbsp;&nbsp;&nbsp;monthly_income_bdt: float = Field(..., ge=0, le=MONEY_MAX)`

`&nbsp;&nbsp;&nbsp;&nbsp;monthly_family_cost_bdt: float = Field(..., ge=0, le=MONEY_MAX)`

`&nbsp;&nbsp;&nbsp;&nbsp;num_dependents: int = Field(..., ge=0, le=15)`

`&nbsp;&nbsp;&nbsp;&nbsp;children_ages: list[int] = Field(..., max_length=15)`

`&nbsp;&nbsp;&nbsp;&nbsp;monthly_budget_bdt: float = Field(..., gt=0, le=MONEY_MAX)`

`&nbsp;&nbsp;&nbsp;&nbsp;purposes: list[Literal["protection", "education", "savings", "retirement", "health"]] = Field(`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;..., min_length=1, max_length=2)`

`&nbsp;&nbsp;&nbsp;&nbsp;occupation_type: Literal["government", "private_salaried", "business", "self_employed", "professional",`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"daily_wage", "homemaker", "student", "retired", "other"] | None = None`

`&nbsp;&nbsp;&nbsp;&nbsp;tobacco: bool | None = None`

`&nbsp;&nbsp;&nbsp;&nbsp;loans_bdt: float | None = Field(None, ge=0, le=LUMP_MAX)`

`&nbsp;&nbsp;&nbsp;&nbsp;existing_cover_bdt: float | None = Field(None, ge=0, le=LUMP_MAX)`

`&nbsp;&nbsp;&nbsp;&nbsp;education_cost_bdt: float | None = Field(None, ge=0, le=LUMP_MAX)`

`&nbsp;&nbsp;&nbsp;&nbsp;years_to_education: int | None = Field(None, ge=0, le=CHILD_AGE_MAX)`

`&nbsp;&nbsp;&nbsp;&nbsp;preferred_term_yrs: int | None = Field(None, ge=1, le=40)`

`&nbsp;&nbsp;&nbsp;&nbsp;wants_health: bool = False`

`&nbsp;&nbsp;&nbsp;&nbsp;ongoing_condition: Literal["yes", "no", "prefer_not"] | None = None`

`&nbsp;&nbsp;&nbsp;&nbsp;islamic_pref: Literal["yes", "no", "any"] = "any"`

`&nbsp;&nbsp;&nbsp;&nbsp;payment_mode_pref: Literal["monthly", "quarterly", "half_yearly", "yearly", "single"] | None = None`

`&nbsp;&nbsp;&nbsp;&nbsp;consent: bool`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;@field_validator("children_ages")`

`&nbsp;&nbsp;&nbsp;&nbsp;@classmethod`

`&nbsp;&nbsp;&nbsp;&nbsp;def _children(cls, v: list[int]) -> list[int]:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;bad = [a for a in v if not 0 <= a <= CHILD_AGE_MAX]`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if bad:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;raise ValueError(f"children_ages must be 0-{CHILD_AGE_MAX}, got {bad}")`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;return sorted(v)`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;@field_validator("purposes")`

`&nbsp;&nbsp;&nbsp;&nbsp;@classmethod`

`&nbsp;&nbsp;&nbsp;&nbsp;def _purposes(cls, v: list[str]) -> list[str]:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if len(set(v)) != len(v):`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;raise ValueError("purposes must not repeat")`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;return v`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;@field_validator("payment_mode_pref", "occupation_type", mode="before")`

`&nbsp;&nbsp;&nbsp;&nbsp;@classmethod`

`&nbsp;&nbsp;&nbsp;&nbsp;def _enum_text(cls, v: Any) -> Any:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;return _norm_mode(v) if isinstance(v, str) else v`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;@field_validator("consent")`

`&nbsp;&nbsp;&nbsp;&nbsp;@classmethod`

`&nbsp;&nbsp;&nbsp;&nbsp;def _consent(cls, v: bool) -> bool:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if v is not True:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;raise ValueError("consent must be True")`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;return v`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;@model_validator(mode="after")`

`&nbsp;&nbsp;&nbsp;&nbsp;def _cross(self) -> "UserProfile":`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if len(self.children_ages) > self.num_dependents:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;raise ValueError(f"{len(self.children_ages)} children_ages but num_dependents={self.num_dependents}")`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if self.children_ages and max(self.children_ages) > self.age - 14:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;raise ValueError("a child's age is not plausible for the applicant's age")`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if self.monthly_income_bdt > 0 and self.monthly_budget_bdt > self.monthly_income_bdt:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;raise ValueError("monthly_budget_bdt is above monthly_income_bdt")`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;return self`

&nbsp;

&nbsp;

&nbsp;

&nbsp;

`######## phase3_filter.FilterResult ########`

&nbsp;

`class FilterResult(BaseModel):`

`&nbsp;&nbsp;&nbsp;&nbsp;eligible_ids: list[str]                 # sorted by fit_score desc`

`&nbsp;&nbsp;&nbsp;&nbsp;unverified_ids: list[str]               # sorted by fit_score desc; disjoint from eligible_ids`

`&nbsp;&nbsp;&nbsp;&nbsp;soft_flags: dict[str, list[str]]`

`&nbsp;&nbsp;&nbsp;&nbsp;relaxed_rules: list[str]`

`&nbsp;&nbsp;&nbsp;&nbsp;decision_log: list[dict]`

`&nbsp;&nbsp;&nbsp;&nbsp;fit_scores: dict[str, float]            # 0-1, weighted soft-rule agreement of the best variant`

`&nbsp;&nbsp;&nbsp;&nbsp;uncertainty: dict[str, float]           # share of active soft-rule weight that was 'unknown'`

`&nbsp;&nbsp;&nbsp;&nbsp;variants: dict[str, list[str]]`

`&nbsp;&nbsp;&nbsp;&nbsp;best_variant: dict[str, str]`

`&nbsp;&nbsp;&nbsp;&nbsp;premium_estimates: dict[str, dict]`

`&nbsp;&nbsp;&nbsp;&nbsp;normalized: dict`

`&nbsp;&nbsp;&nbsp;&nbsp;catalogue_version: str | None`

`&nbsp;&nbsp;&nbsp;&nbsp;n_mandatory_pass: int`

`&nbsp;&nbsp;&nbsp;&nbsp;method: str = METHOD`

`&nbsp;&nbsp;&nbsp;&nbsp;elapsed_ms: float`

&nbsp;

&nbsp;

&nbsp;

&nbsp;

`######## phase3_filter.scenario_tests ########`

&nbsp;

`def scenario_tests() -> list[tuple[str, UserProfile, Any, str]]:`

`&nbsp;&nbsp;&nbsp;&nbsp;"""(name, profile, extra check -> list of problems, note). The first 6 are the required ones."""`

`&nbsp;&nbsp;&nbsp;&nbsp;budget_p, budget_note = _below_all_premiums_profile()`

`&nbsp;&nbsp;&nbsp;&nbsp;V = db_cache()["variants"]`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;def chk_parent(p, r):`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;out = [] if r.normalized["suggested_term"] == p.years_to_education else \`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;[f"suggested_term {r.normalized['suggested_term']} != years_to_education {p.years_to_education}"]`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if r.normalized["protection_need_bdt"] <= 0:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;out.append("parent of 2 has zero protection need")`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;return out`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;def chk_58(p, r):`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;return [f"{pid} kept with max_entry_age < 58" for pid in r.eligible_ids + r.unverified_ids`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if (V[r.best_variant[pid]].get("max_entry_age") or 99) < 58]`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;def chk_66(p, r):`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;return [f"age 66 expected 0 eligible, got {r.eligible_ids}"] if r.eligible_ids else []`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;def chk_health(p, r):`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;return [f"{pid} kept without health cover while health not relaxed" for pid in r.eligible_ids + r.unverified_ids`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if "health" not in r.relaxed_rules and any(f.startswith("relaxed:health") for f in r.soft_flags[pid])]`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;def chk_budget(p, r):`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;bad = [pid for pid in r.eligible_ids + r.unverified_ids`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if not any(f.startswith(("relaxed:budget", "unknown:budget")) for f in r.soft_flags[pid])]`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;return [f"policies pass a budget below every premium: {bad}"] if bad else []`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;def chk_single(p, r):`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;return [] if r.normalized["need_breakdown"]["income_replacement"] == 0 else ["single person got income replacement"]`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;def chk_nochild(p, r):`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;return [f"child plan {pid} kept without a child" for pid in r.eligible_ids + r.unverified_ids`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if "child" in (V[r.best_variant[pid]].get("policy_type") or "").lower()]`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;def chk_islamic(p, r):`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;return [f"{pid}: non-Islamic kept while islamic not relaxed" for pid in r.eligible_ids + r.unverified_ids`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if "islamic" not in r.relaxed_rules and V[r.best_variant[pid]].get("is_islamic") == 0]`

&nbsp;

`&nbsp;&nbsp;&nbsp;&nbsp;return [`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;("young single", UserProfile(**_base(age=24, monthly_income_bdt=35000, monthly_family_cost_bdt=12000,`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;monthly_budget_bdt=2500, occupation_type="private_salaried",`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;tobacco=False, payment_mode_pref="yearly")), chk_single, ""),`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;("parent of 2", UserProfile(**_base(age=36, monthly_income_bdt=80000, monthly_family_cost_bdt=50000,`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;num_dependents=3, children_ages=[5, 9], monthly_budget_bdt=6000,`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;purposes=["education", "protection"], education_cost_bdt=1_500_000,`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;years_to_education=13, loans_bdt=300_000,`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;existing_cover_bdt=500_000)), chk_parent, ""),`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;("age 58", UserProfile(**_base(age=58, monthly_income_bdt=60000, monthly_family_cost_bdt=30000,`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;num_dependents=1, monthly_budget_bdt=5000, occupation_type="government",`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;purposes=["retirement", "savings"])), chk_58, ""),`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;("age 66 (expect 0)", UserProfile(**_base(age=66, monthly_income_bdt=30000, monthly_family_cost_bdt=20000,`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;num_dependents=1, monthly_budget_bdt=2500,`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;purposes=["savings", "health"])), chk_66, ""),`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;("health-interested", UserProfile(**_base(age=42, monthly_income_bdt=70000, monthly_family_cost_bdt=35000,`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;num_dependents=2, children_ages=[12], monthly_budget_bdt=5000,`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;purposes=["health", "protection"], wants_health=True,`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;ongoing_condition="yes")), chk_health, ""),`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;("budget below all premiums", budget_p, chk_budget, budget_note),`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;("extra: no child, education", UserProfile(**_base(age=28, num_dependents=1, purposes=["education"],`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;monthly_budget_bdt=3000)), chk_nochild, ""),`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;("extra: Islamic only", UserProfile(**_base(age=33, num_dependents=2, children_ages=[3],`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;monthly_income_bdt=60000, monthly_budget_bdt=5000,`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;islamic_pref="yes")), chk_islamic, ""),`

`&nbsp;&nbsp;&nbsp;&nbsp;]`

&nbsp;

&nbsp;

&nbsp;

&nbsp;

`######## phase3_filter.mandatory_violations ########`

&nbsp;

`def mandatory_violations(profile: UserProfile, res: FilterResult) -> list[str]:`

`&nbsp;&nbsp;&nbsp;&nbsp;"""Independent re-check in plain Python on the raw rows (not the SQL): must be empty."""`

`&nbsp;&nbsp;&nbsp;&nbsp;V, age, out = db_cache()["variants"], profile.age, []`

`&nbsp;&nbsp;&nbsp;&nbsp;out += [f"mandatory rule relaxed: {r}" for r in set(res.relaxed_rules) & set(MANDATORY_RULES)]`

`&nbsp;&nbsp;&nbsp;&nbsp;out += [f"{p} is both eligible and unverified" for p in set(res.eligible_ids) & set(res.unverified_ids)]`

`&nbsp;&nbsp;&nbsp;&nbsp;kids_ok = bool(profile.children_ages) and min(profile.children_ages) <= CHILD_PLAN_MAX_CHILD_AGE`

`&nbsp;&nbsp;&nbsp;&nbsp;for pid in res.eligible_ids + res.unverified_ids:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;for vid in res.variants.get(pid, []):`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;v = V[vid]`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if (v.get("verification_status") or "").strip().lower() != "verified":`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;out.append(f"{vid}: not verified")`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if v.get("is_active") == 0:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;out.append(f"{vid}: inactive")`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if v.get("min_entry_age") is not None and age < v["min_entry_age"]:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;out.append(f"{vid}: age {age} < min_entry_age {v['min_entry_age']}")`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if v.get("max_entry_age") is not None and age > v["max_entry_age"]:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;out.append(f"{vid}: age {age} > max_entry_age {v['max_entry_age']}")`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if v.get("max_maturity_age") is not None and age + (v.get("min_term_yrs") or 1) > v["max_maturity_age"]:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;out.append(f"{vid}: age {age} + min term > max_maturity_age {v['max_maturity_age']}")`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if "child" in (v.get("policy_type") or "").lower() and not kids_ok:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;out.append(f"{vid}: child plan kept without an eligible child")`

`&nbsp;&nbsp;&nbsp;&nbsp;for pid in res.eligible_ids:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;v = V[res.best_variant[pid]]`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;nulls = [c for c in ("is_active", "min_entry_age", "max_entry_age", "max_maturity_age", "min_term_yrs")`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if v.get(c) is None]`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;if nulls:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;out.append(f"{pid}: eligible but {nulls} not stated")`

`&nbsp;&nbsp;&nbsp;&nbsp;return out`

&nbsp;

&nbsp;

&nbsp;

&nbsp;

`######## phase3_filter.save_session ########`

&nbsp;

`def save_session(profile: UserProfile, result: FilterResult, root: Path | None = None) -> str:`

`&nbsp;&nbsp;&nbsp;&nbsp;"""sessions/<WORKER>/<uuid4>/: profile.json, filter_log.csv, filter_result.json. No names/phones stored."""`

`&nbsp;&nbsp;&nbsp;&nbsp;root = Path(root or C.SESSIONS_DIR)`

`&nbsp;&nbsp;&nbsp;&nbsp;sid = str(uuid.uuid4())`

`&nbsp;&nbsp;&nbsp;&nbsp;d = root / sid`

`&nbsp;&nbsp;&nbsp;&nbsp;prof = {"session_id": sid, "created_at": C.now_iso(), "worker": C.WORKER, "method": METHOD,`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"catalogue_version": result.catalogue_version, "profile": profile.model_dump(mode="json"),`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"normalized": result.normalized}`

`&nbsp;&nbsp;&nbsp;&nbsp;leaks = _contact_leaks(prof)`

`&nbsp;&nbsp;&nbsp;&nbsp;if leaks:`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;raise ValueError(f"refusing to save: contact details (phone/email) found at {leaks}")`

`&nbsp;&nbsp;&nbsp;&nbsp;C.atomic_write_json(d / "profile.json", prof)`

`&nbsp;&nbsp;&nbsp;&nbsp;C.atomic_write_csv(d / "filter_log.csv", result.decision_log, LOG_FIELDS)`

`&nbsp;&nbsp;&nbsp;&nbsp;C.atomic_write_json(d / "filter_result.json", result.model_dump(mode="json", exclude={"decision_log",`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"normalized"}))`

`&nbsp;&nbsp;&nbsp;&nbsp;return sid`

&nbsp;

&nbsp;

&nbsp;

&nbsp;

`######## PURPOSES ########`

&nbsp;

`PURPOSES = ("protection", "education", "savings", "retirement", "health")`

&nbsp;

&nbsp;

`######## MANDATORY_RULES ########`

&nbsp;

`MANDATORY_RULES = ("verified", "active", "min_entry_age", "max_entry_age", "maturity_at_min_term",`

`&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"child_plan_needs_child")`

&nbsp;

&nbsp;

`######## SOFT_RULE_ORDER ########`

&nbsp;

`SOFT_RULE_ORDER = tuple(r["rule"] for r in SOFT_RULES)`

&nbsp;

# **DualSurance handoffs**

\=== PHASE 0 HANDOFF \=== Written: 2026-11-29T20:05:46 by worker C Status: PASS Schema version: v2 (53 columns, 11 headings) Files written:

* code/config.py  
* code/llm.py  
* code/check\_env.py  
* code/run.py  
* code/registry.py  
* master/policy\_registry.csv  
* master/assignments.csv  
* templates/csv\_template.csv  
* templates/summary\_template.txt Functions exposed:  
* llm.gemini\_json(prompt, schema=None, pdf\_path=None, model=None, ...)  
* llm.gemini\_text(...)  
* llm.print\_stats()  
* config.my\_policy\_ids()  
* config.ensure\_dirs() Counts:  
* PDFs: 20  
* unique ids: 20  
* per worker: {'C': 5, 'B': 5, 'A': 5, 'D': 5} Model IDs:  
* extract: models/gemini-3.8-flash  
* fast: gemini-flash-lite-latest  
* embed: BAAI/bge-m3 Tests:  
* run.py check PASS  
* cache miss then hit PASS Known unknowns:  
* brochure\_url missing for: FAR-01, FAR-02, FAR-03, FAR-04, FAR-05, FAR-06, MET-01, MET-02, MET-03, MET-04, MET-05, MET-06, MET-07, MET-08, NLI-01, NLI-02, NLI-03, NLI-04, NLI-05, NLI-06 Next phase must not assume:  
* variant split not done yet  
* no premium data verified yet

\=== PHASE 1 HANDOFF \=== Written: 2026-12-02T19:29:53 by worker D Status: PASS (8 warnings) Schema version: v2 (53 columns from templates/master\_schema\_header.csv) Files written:

* master/policies\_master.csv (cleaned, verified)  
* master/catalogue\_version.txt  
* earlier by merge1: master/policies\_master\_draft.csv, master/rates.csv, master/riders.csv, master/review\_queue.csv Functions exposed:  
* merge.status / merge1 / finalize (python run.py status \| merge1 \| finalize)  
* phase1\_extract.load\_header(), validate\_variant(), compute\_null\_fields()  
* merge.parse\_cell(col, text) \- Sheets text \-\> typed value Counts:  
* brochures: 20  
* variants: 26  
* rate rows: 152  
* riders: 38  
* premium\_source: {'example\_only': 1, 'none': 11, 'rate\_table': 2, 'stated\_minimum': 12}  
* rows with null mandatory fields: 13  
* brochures with rate\_table/stated\_minimum: 9/20  
* RATE COLLECTION REQUIRED: yes  
* catalogue\_version: e541a7ab2c1fba69a1ec7d06deebf44c9ce459ba4274b7527ce41d926040682e Model IDs:  
* extract: models/gemini-3.6-flash Tests:  
* finalize: 0 errors (types, enums, ranges, JSON, registry columns, ids)  
* all 26 rows verification\_status=verified: PASS  
* every registry policy\_id has \>= 1 row (20): PASS  
* variant\_id unique: PASS Known unknowns:  
* rows with a null mandatory field: \['FAR-01-V1', 'FAR-03-V1', 'FAR-06-V1', 'MET-02-V1', 'MET-03-V1', 'MET-04-V1', 'MET-04-V2', 'MET-07-V1', 'MET-08-V1', 'MET-08-V2', 'MET-08-V3', 'NLI-01-V1', 'NLI-04-V1'\]  
* 8 rows with fields lacking evidence  
* rates.csv and riders.csv were written by merge1 and not re-validated by finalize Next phase must not assume:  
* every variant has a minimum premium or rate table (RATE COLLECTION REQUIRED)  
* mandatory age/term fields are all filled  
* riders with empty variant\_id belong to one variant (they cover the brochure)

\=== PHASE 1 HANDOFF \=== Written: 2026-11-30T08:18:39 by worker A Status: PASS (profile final, DONE.json written) Schema version: v2 (53 columns from templates/master\_schema\_header.csv; 43 filled by Gemini) Files written:

* workers/member\_A/extract.jsonl (5 lines)  
* workers/member\_A/riders.jsonl (9 lines)  
* workers/member\_A/run\_log.json  
* workers/member\_A/DONE.json Functions exposed:  
* phase1\_extract.main(argv) / run(flush)  
* phase1\_extract.load\_header(), models() \-\> (header, Variant, Extraction)  
* phase1\_extract.validate\_variant(rec, header, pages, rider\_evidence)  
* phase1\_extract.load\_worker(dir) \-\> variants, rates, riders, complete\_ids, done Counts:  
* assigned ids: 5  
* ids done: 5/5  
* variants: 5  
* variants per id: {'FAR-03': 1, 'MET-01': 1, 'MET-05': 1, 'NLI-02': 1, 'NLI-06': 1}  
* rate rows: 0  
* riders: 9  
* premium\_source: {'stated\_minimum': 1, 'example\_only': 1, 'rate\_table': 1, 'none': 2}  
* variants with CHECK warnings: 3  
* variants missing evidence: 0  
* variants with a null mandatory field: 1  
* scanned PDFs: \['MET-01'\]  
* text-schema fallback ids: none  
* failed this run: none  
* api calls this run: 5  
* cache hits this run: 0 Model IDs:  
* extract (in order): \['models/gemini-3.6-flash', 'models/gemini-3.5-flash'\]  
* used per id: {'FAR-03': 'models/gemini-3.6-flash', 'MET-01': 'models/gemini-3.6-flash', 'MET-05': 'models/gemini-3.6-flash', 'NLI-02': 'models/gemini-3.6-flash', 'NLI-06': 'models/gemini-3.6-flash'} Tests:  
* header: 53 columns, all 10 code columns present: PASS  
* extract.jsonl integrity: 5 complete ids, 0 unfinished, 0 unreadable lines  
* range/enum checks: 0 variants flagged (kept, see extraction\_notes)  
* evidence check: 0 variants have non-null fields without evidence Known unknowns:  
* scanned PDFs (check against the page images): \['MET-01'\]  
* plan\_category, profit\_bonus, accidental\_benefit have no definition in the spec: values are Gemini's reading of the brochure Next phase must not assume:  
* any row is verified (all are verification\_status=draft)  
* a rider with empty variant\_id belongs to one variant (it covers the whole brochure)  
* premium data is complete (see premium\_source counts)

\=== PHASE 1 HANDOFF \=== Written: 2026-11-30T08:23:44 by worker B Status: PASS (profile final, DONE.json written) Schema version: v2 (53 columns from templates/master\_schema\_header.csv; 43 filled by Gemini) Files written:

* workers/member\_B/extract.jsonl (6 lines)  
* workers/member\_B/riders.jsonl (9 lines)  
* workers/member\_B/run\_log.json  
* workers/member\_B/DONE.json Functions exposed:  
* phase1\_extract.main(argv) / run(flush)  
* phase1\_extract.load\_header(), models() \-\> (header, Variant, Extraction)  
* phase1\_extract.validate\_variant(rec, header, pages, rider\_evidence)  
* phase1\_extract.load\_worker(dir) \-\> variants, rates, riders, complete\_ids, done Counts:  
* assigned ids: 5  
* ids done: 5/5  
* variants: 6  
* variants per id: {'FAR-02': 1, 'FAR-06': 1, 'MET-04': 2, 'NLI-01': 1, 'NLI-05': 1}  
* rate rows: 0  
* riders: 9  
* premium\_source: {'stated\_minimum': 2, 'none': 4}  
* variants with CHECK warnings: 4  
* variants missing evidence: 0  
* variants with a null mandatory field: 3  
* scanned PDFs: \['MET-04'\]  
* text-schema fallback ids: none  
* failed this run: none  
* api calls this run: 5  
* cache hits this run: 0 Model IDs:  
* extract (in order): \['models/gemini-3.6-flash', 'models/gemini-3.5-flash'\]  
* used per id: {'FAR-02': 'models/gemini-3.6-flash', 'FAR-06': 'models/gemini-3.6-flash', 'MET-04': 'models/gemini-3.6-flash', 'NLI-01': 'models/gemini-3.6-flash', 'NLI-05': 'models/gemini-3.6-flash'} Tests:  
* header: 53 columns, all 10 code columns present: PASS  
* extract.jsonl integrity: 5 complete ids, 0 unfinished, 0 unreadable lines  
* range/enum checks: 0 variants flagged (kept, see extraction\_notes)  
* evidence check: 0 variants have non-null fields without evidence Known unknowns:  
* scanned PDFs (check against the page images): \['MET-04'\]  
* plan\_category, profit\_bonus, accidental\_benefit have no definition in the spec: values are Gemini's reading of the brochure Next phase must not assume:  
* any row is verified (all are verification\_status=draft)  
* a rider with empty variant\_id belongs to one variant (it covers the whole brochure)  
* premium data is complete (see premium\_source counts)

\=== PHASE 1 HANDOFF \=== Written: 2026-11-30T08:17:09 by worker C Status: PASS (profile final, DONE.json written) Schema version: v2 (53 columns from templates/master\_schema\_header.csv; 43 filled by Gemini) Files written:

* workers/member\_C/extract.jsonl (5 lines)  
* workers/member\_C/rates.jsonl (152 lines)  
* workers/member\_C/riders.jsonl (6 lines)  
* workers/member\_C/run\_log.json  
* workers/member\_C/DONE.json Functions exposed:  
* phase1\_extract.main(argv) / run(flush)  
* phase1\_extract.load\_header(), models() \-\> (header, Variant, Extraction)  
* phase1\_extract.validate\_variant(rec, header, pages, rider\_evidence)  
* phase1\_extract.load\_worker(dir) \-\> variants, rates, riders, complete\_ids, done Counts:  
* assigned ids: 5  
* ids done: 5/5  
* variants: 5  
* variants per id: {'FAR-01': 1, 'FAR-05': 1, 'MET-03': 1, 'MET-07': 1, 'NLI-04': 1}  
* rate rows: 152  
* riders: 6  
* premium\_source: {'stated\_minimum': 2, 'none': 2, 'rate\_table': 1}  
* variants with CHECK warnings: 1  
* variants missing evidence: 0  
* variants with a null mandatory field: 3  
* scanned PDFs: \['MET-03'\]  
* text-schema fallback ids: none  
* failed this run: none  
* api calls this run: 8  
* cache hits this run: 0 Model IDs:  
* extract (in order): \['models/gemini-3.6-flash', 'models/gemini-3.5-flash'\]  
* used per id: {'FAR-01': 'models/gemini-3.6-flash', 'FAR-05': 'models/gemini-3.6-flash', 'MET-03': 'models/gemini-3.6-flash', 'MET-07': 'models/gemini-3.6-flash', 'NLI-04': 'models/gemini-3.6-flash'} Tests:  
* header: 53 columns, all 10 code columns present: PASS  
* extract.jsonl integrity: 5 complete ids, 0 unfinished, 0 unreadable lines  
* range/enum checks: 0 variants flagged (kept, see extraction\_notes)  
* evidence check: 0 variants have non-null fields without evidence Known unknowns:  
* scanned PDFs (check against the page images): \['MET-03'\]  
* plan\_category, profit\_bonus, accidental\_benefit have no definition in the spec: values are Gemini's reading of the brochure Next phase must not assume:  
* any row is verified (all are verification\_status=draft)  
* a rider with empty variant\_id belongs to one variant (it covers the whole brochure)  
* premium data is complete (see premium\_source counts)

\=== PHASE 1 HANDOFF \=== Written: 2026-12-02T19:29:37 by worker D Status: PASS (profile final, DONE.json written) Schema version: v2 (53 columns from templates/master\_schema\_header.csv; 43 filled by Gemini) Files written:

* workers/member\_D/extract.jsonl (10 lines)  
* workers/member\_D/riders.jsonl (14 lines)  
* workers/member\_D/run\_log.json  
* workers/member\_D/DONE.json Functions exposed:  
* phase1\_extract.main(argv) / run(flush)  
* phase1\_extract.load\_header(), models() \-\> (header, Variant, Extraction)  
* phase1\_extract.validate\_variant(rec, header, pages, rider\_evidence)  
* phase1\_extract.load\_worker(dir) \-\> variants, rates, riders, complete\_ids, done Counts:  
* assigned ids: 5  
* ids done: 5/5  
* variants: 10  
* variants per id: {'FAR-04': 1, 'MET-02': 1, 'MET-06': 4, 'MET-08': 3, 'NLI-03': 1}  
* rate rows: 0  
* riders: 14  
* premium\_source: {'none': 3, 'stated\_minimum': 7}  
* variants with CHECK warnings: 10  
* variants missing evidence: 0  
* variants with a null mandatory field: 4  
* scanned PDFs: \['MET-02', 'MET-06', 'MET-08'\]  
* text-schema fallback ids: none  
* failed this run: none  
* api calls this run: 0  
* cache hits this run: 0 Model IDs:  
* extract (in order): \['models/gemini-3.6-flash', 'models/gemini-3.5-flash'\]  
* used per id: {'FAR-04': 'models/gemini-3.6-flash', 'MET-02': 'models/gemini-3.6-flash', 'MET-06': 'models/gemini-3.6-flash', 'MET-08': 'models/gemini-3.6-flash', 'NLI-03': 'models/gemini-3.6-flash'} Tests:  
* header: 53 columns, all 10 code columns present: PASS  
* extract.jsonl integrity: 5 complete ids, 0 unfinished, 0 unreadable lines  
* range/enum checks: 0 variants flagged (kept, see extraction\_notes)  
* evidence check: 0 variants have non-null fields without evidence Known unknowns:  
* scanned PDFs (check against the page images): \['MET-02', 'MET-06', 'MET-08'\]  
* plan\_category, profit\_bonus, accidental\_benefit have no definition in the spec: values are Gemini's reading of the brochure Next phase must not assume:  
* any row is verified (all are verification\_status=draft)  
* a rider with empty variant\_id belongs to one variant (it covers the whole brochure)  
* premium data is complete (see premium\_source counts)

\=== PHASE 2 HANDOFF \=== Written: 2026-12-03T11:11:36 by worker D Status: PASS (4 warnings) Schema version: v2 (53 columns); catalogue\_version e541a7ab2c1fba69a1ec7d06deebf44c9ce459ba4274b7527ce41d926040682e Files written:

* bundle/cards.json  
* bundle/catalogue\_version.txt  
* bundle/chroma\_policy.zip  
* bundle/dualsurance.db  
* bundle/logos/FAR.png  
* bundle/logos/MET.png  
* bundle/policies\_master.csv  
* bundle/policy\_ids.json  
* bundle/policy\_vectors.npy  
* bundle/rates.csv  
* bundle/riders.csv  
* bundle/summaries/FAR-01.txt  
* bundle/summaries/FAR-02.txt  
* bundle/summaries/FAR-03.txt  
* bundle/summaries/FAR-04.txt  
* bundle/summaries/FAR-05.txt  
* bundle/summaries/FAR-06.txt  
* bundle/summaries/MET-01.txt  
* bundle/summaries/MET-02.txt  
* bundle/summaries/MET-03.txt  
* bundle/summaries/MET-04.txt  
* bundle/summaries/MET-05.txt  
* bundle/summaries/MET-06.txt  
* bundle/summaries/MET-07.txt  
* bundle/summaries/MET-08.txt  
* bundle/summaries/NLI-01.txt  
* bundle/summaries/NLI-02.txt  
* bundle/summaries/NLI-03.txt  
* bundle/summaries/NLI-04.txt  
* bundle/summaries/NLI-05.txt  
* bundle/summaries/NLI-06.txt  
* bundle/bundle\_manifest.json Functions exposed:  
* merge.build\_bundle(argv) (python run.py bundle \[--allow-partial\], WORKER D)  
* phase2\_index.load\_embedder(), embed\_texts(texts, batch\_size=4) \-\> float32 (n, 1024\)  
* phase2\_index.load\_summary(policy\_id), validate\_summary(text, headings)  
* bundle/policy\_vectors.npy row i \== policy\_index.vector\_row i \== policy\_ids.json\[i\] Counts:  
* rates: 152  
* riders: 38  
* claim\_metrics: 0  
* policies: 20  
* variants: 26  
* chroma: 20  
* rates\_rejected: 0  
* riders\_rejected: 0  
* residual\_unsupported: 1  
* variants\_null\_mandatory: 13 Model IDs:  
* extract: models/gemini-3.5-flash-lite  
* fallback: models/gemini-3.6-flash  
* fast: gemini-flash-lite-latest  
* embed: BAAI/bge-m3  
* embed\_revision: 5617a9f61b028005a4858fdac845db406aefb181  
* dim: 1024 Tests:  
* catalogue\_version.txt \== sha256(policies\_master.csv): PASS  
* no duplicates (registry ids, variant\_id, npz ids, summary files): PASS  
* registry ids \== distinct master policy\_ids: PASS  
* registry \== master \== summaries \== npz \== 20: PASS  
* phase2/DONE.json for every worker: PASS  
* every bundled policy has \>= 1 verified row: PASS  
* vectors float32, dim 1024, \|norm-1\| \< 1e-3: PASS  
* one embed model \+ one revision across all npz: PASS  
* npz summary\_sha256 \== current summary file: PASS  
* every summary passes validate\_summary: PASS  
* grounding report present and not failed: PASS  
* no residual\_unsupported summaries: WARN (ids=\['FAR-05'\])  
* C.COMPANY\_NAMES has no '\<' placeholder: PASS  
* variants with a NULL mandatory field \== 13 (Handoff 1): PASS  
* sqlite integrity\_check=ok; rows {'claim\_metrics': 0, 'meta': 9, 'policies': 26, 'policy\_index': 20, 'rates': 152, 'riders': 38}  
* chroma zip reopened: count 20 \== 20; cosine self-distance \~0  
* smoke test: Chroma top 1 scores as high as the dot-product top 1 for 3/3 queries  
* smoke test relevance: HUMAN CHECK (the code cannot judge relevance) Known unknowns:  
* claim\_metrics: NO SOURCE, table is EMPTY  
* premium data incomplete (RATE COLLECTION REQUIRED); rates.csv covers MET-03 only, per 1,000 BDT SA  
* rates.csv / riders.csv not re-validated by finalize; rejected here: rates 0, riders 0  
* brochure\_url missing for all 20 policies (cards have no links)  
* plan\_category, profit\_bonus, accidental\_benefit have no spec definition (display only)  
* variants with a NULL mandatory field: 13 (kept as NULL)  
* no residual\_unsupported summaries: ids=\['FAR-05'\]  
* master/claim\_metrics.csv not found: no claim\_metrics.csv in bundle  
* master/claim\_metrics.csv not found: claim\_metrics table created EMPTY (never invent claim data)  
* no logo in assets/logos for company codes \['NLI'\] (cards show no image) Next phase must not assume:  
* a Chroma metadata key is always present: a MISSING key means unknown, keep the policy  
* premium data is complete: 'Premium on request' means unknown  
* claim\_metrics has rows (it may be EMPTY)  
* every summary sentence is grounded: residual\_unsupported ids \= \['FAR-05'\]  
* the smoke test proves relevance: it is human-judged  
* a NULL age/term means 0: it means not stated  
* vectors match any embedder: queries must use BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181, normalize\_embeddings=True

\=== PHASE 2 HANDOFF \=== Written: 2026-12-03T10:23:48 by worker A Status: PASS (profile final, phase2/DONE.json written) Schema version: v2; summaries use 11 headings from templates/summary\_template.md (markdown '\#\# Heading') Files written:

* workers/member\_A/phase2/summaries/FAR-03.txt  
* workers/member\_A/phase2/summaries/MET-01.txt  
* workers/member\_A/phase2/summaries/MET-05.txt  
* workers/member\_A/phase2/summaries/NLI-02.txt  
* workers/member\_A/phase2/summaries/NLI-06.txt  
* workers/member\_A/phase2/grounding/\<id\>.json  
* workers/member\_A/phase2/run\_log.json  
* workers/member\_A/phase2/embeddings.npz  
* workers/member\_A/phase2/DONE.json Functions exposed:  
* phase2\_index.main(argv)  
* phase2\_index.load\_embedder(), embed\_texts(texts)  
* phase2\_index.load\_summary(policy\_id), validate\_summary(text, headings) Counts:  
* assigned ids: 5  
* ids valid: 5/5  
* embedded: 5  
* grounding status: {'pass\_after\_regen': 2, 'pass': 3}  
* regenerations this run: 1  
* residual unsupported: none  
* failed this run: none  
* api calls this run: 9  
* cache hits this run: 0 Model IDs:  
* summary/grounding (in order): \['models/gemini-3.5-flash-lite', 'models/gemini-3.6-flash'\]  
* used: \['models/gemini-3.5-flash-lite'\]  
* embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181 Tests:  
* validate\_summary: 5/5 valid  
* embeddings: shape (5, 1024), float32, \|norm-1\| \< 1e-3: PASS Known unknowns:  
* fallback: CUDA not available: embedding on CPU (slower, same vectors up to float error) Next phase must not assume:  
* every summary sentence is grounded (see residual\_unsupported)  
* premium data is complete (RATE COLLECTION REQUIRED)

\=== PHASE 2 HANDOFF \=== Written: 2026-12-03T09:48:56 by worker B Status: PASS (profile final, phase2/DONE.json written) Schema version: v2; summaries use 11 headings from templates/summary\_template.md (markdown '\#\# Heading') Files written:

* workers/member\_B/phase2/summaries/FAR-02.txt  
* workers/member\_B/phase2/summaries/FAR-06.txt  
* workers/member\_B/phase2/summaries/MET-04.txt  
* workers/member\_B/phase2/summaries/NLI-01.txt  
* workers/member\_B/phase2/summaries/NLI-05.txt  
* workers/member\_B/phase2/grounding/\<id\>.json  
* workers/member\_B/phase2/run\_log.json  
* workers/member\_B/phase2/embeddings.npz  
* workers/member\_B/phase2/DONE.json Functions exposed:  
* phase2\_index.main(argv)  
* phase2\_index.load\_embedder(), embed\_texts(texts)  
* phase2\_index.load\_summary(policy\_id), validate\_summary(text, headings) Counts:  
* assigned ids: 5  
* ids valid: 5/5  
* embedded: 5  
* grounding status: {'pass\_after\_regen': 1, 'pass': 4}  
* regenerations this run: 0  
* residual unsupported: none  
* failed this run: none  
* api calls this run: 7  
* cache hits this run: 0 Model IDs:  
* summary/grounding (in order): \['models/gemini-3.5-flash-lite', 'models/gemini-3.6-flash'\]  
* used: \['models/gemini-3.5-flash-lite', 'models/gemini-3.6-flash'\]  
* embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181 Tests:  
* validate\_summary: 5/5 valid  
* embeddings: shape (5, 1024), float32, \|norm-1\| \< 1e-3: PASS Known unknowns:  
* fallback: CUDA not available: embedding on CPU (slower, same vectors up to float error) Next phase must not assume:  
* every summary sentence is grounded (see residual\_unsupported)  
* premium data is complete (RATE COLLECTION REQUIRED)

\=== PHASE 2 HANDOFF \=== Written: 2026-12-03T10:01:25 by worker C Status: PASS (profile final, phase2/DONE.json written) Schema version: v2; summaries use 11 headings from templates/summary\_template.md (markdown '\#\# Heading') Files written:

* workers/member\_C/phase2/summaries/FAR-01.txt  
* workers/member\_C/phase2/summaries/FAR-05.txt  
* workers/member\_C/phase2/summaries/MET-03.txt  
* workers/member\_C/phase2/summaries/MET-07.txt  
* workers/member\_C/phase2/summaries/NLI-04.txt  
* workers/member\_C/phase2/grounding/\<id\>.json  
* workers/member\_C/phase2/run\_log.json  
* workers/member\_C/phase2/embeddings.npz  
* workers/member\_C/phase2/DONE.json Functions exposed:  
* phase2\_index.main(argv)  
* phase2\_index.load\_embedder(), embed\_texts(texts)  
* phase2\_index.load\_summary(policy\_id), validate\_summary(text, headings) Counts:  
* assigned ids: 5  
* ids valid: 5/5  
* embedded: 5  
* grounding status: {'pass\_after\_regen': 1, 'residual\_unsupported': 1, 'pass': 3}  
* regenerations this run: 1  
* residual unsupported: \['FAR-05'\]  
* failed this run: none  
* api calls this run: 9  
* cache hits this run: 4 Model IDs:  
* summary/grounding (in order): \['models/gemini-3.5-flash-lite', 'models/gemini-3.6-flash'\]  
* used: \['models/gemini-3.5-flash-lite'\]  
* embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181 Tests:  
* validate\_summary: 5/5 valid  
* embeddings: shape (5, 1024), float32, \|norm-1\| \< 1e-3: PASS Known unknowns:  
* residual unsupported sentences: \['FAR-05'\]  
* fallback: CUDA not available: embedding on CPU (slower, same vectors up to float error) Next phase must not assume:  
* every summary sentence is grounded (see residual\_unsupported)  
* premium data is complete (RATE COLLECTION REQUIRED)

\=== PHASE 2 HANDOFF \=== Written: 2026-12-03T11:09:51 by worker D Status: PASS (profile final, phase2/DONE.json written) Schema version: v2; summaries use 11 headings from templates/summary\_template.md (markdown '\#\# Heading') Files written:

* workers/member\_D/phase2/summaries/FAR-04.txt  
* workers/member\_D/phase2/summaries/MET-02.txt  
* workers/member\_D/phase2/summaries/MET-06.txt  
* workers/member\_D/phase2/summaries/MET-08.txt  
* workers/member\_D/phase2/summaries/NLI-03.txt  
* workers/member\_D/phase2/grounding/\<id\>.json  
* workers/member\_D/phase2/run\_log.json  
* workers/member\_D/phase2/embeddings.npz  
* workers/member\_D/phase2/DONE.json Functions exposed:  
* phase2\_index.main(argv)  
* phase2\_index.load\_embedder(), embed\_texts(texts)  
* phase2\_index.load\_summary(policy\_id), validate\_summary(text, headings) Counts:  
* assigned ids: 5  
* ids valid: 5/5  
* embedded: 5  
* grounding status: {'pass\_after\_regen': 1, 'pass': 4}  
* regenerations this run: 0  
* residual unsupported: none  
* failed this run: none  
* api calls this run: 0  
* cache hits this run: 0 Model IDs:  
* summary/grounding (in order): \['models/gemini-3.5-flash-lite', 'models/gemini-3.6-flash'\]  
* used: \['models/gemini-3.5-flash-lite'\]  
* embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181 Tests:  
* validate\_summary: 5/5 valid  
* embeddings: shape (5, 1024), float32, \|norm-1\| \< 1e-3: PASS Known unknowns:  
* fallback: CUDA not available: embedding on CPU (slower, same vectors up to float error) Next phase must not assume:  
* every summary sentence is grounded (see residual\_unsupported)  
* premium data is complete (RATE COLLECTION REQUIRED)

\=== PHASE 3 HANDOFF \=== Written: 2026-12-03T19:24:06 by worker D Status: PASS (profile final; method Symmetric Need-Product Filtering (SNPF)) Schema version: catalogue\_version e541a7ab2c1fba69a1ec7d06deebf44c9ce459ba4274b7527ce41d926040682e; reads bundle/dualsurance.db (in-memory copy) Files written:

* workers/member\_D/phase3/selftest.json  
* sessions/D/\<uuid4\>/profile.json, filter\_log.csv, filter\_result.json (by save\_session) Functions exposed:  
* phase3\_filter.UserProfile (Pydantic v2, extra=forbid)  
* phase3\_filter.normalize(profile) \-\> dict (term rule, need breakdown, flags)  
* phase3\_filter.hard\_filter(profile) \-\> FilterResult (fit\_scores, decision\_log)  
* phase3\_filter.need\_document(profile) \-\> 11-heading ideal-policy text  
* phase3\_filter.semantic\_scores(result, profile), rank(result, semantic)  
* phase3\_filter.save\_session(profile, result) \-\> session\_id; load\_session(id) Counts:  
* young single: {'eligible': 5, 'unverified': 5, 'relaxed': \[\], 'mandatory violations': 0}  
* parent of 2: {'eligible': 3, 'unverified': 6, 'relaxed': \[\], 'mandatory violations': 0}  
* age 58: {'eligible': 3, 'unverified': 1, 'relaxed': \['term'\], 'mandatory violations': 0}  
* age 66 (expect 0): {'eligible': 0, 'unverified': 0, 'relaxed': \[\], 'mandatory violations': 0}  
* health-interested: {'eligible': 7, 'unverified': 6, 'relaxed': \[\], 'mandatory violations': 0}  
* budget below all premiums: {'eligible': 6, 'unverified': 1, 'relaxed': \[\], 'mandatory violations': 0}  
* extra: no child, education: {'eligible': 9, 'unverified': 8, 'relaxed': \['term', 'budget', 'purpose'\], 'mandatory violations': 0}  
* extra: Islamic only: {'eligible': 5, 'unverified': 7, 'relaxed': \[\], 'mandatory violations': 0}  
* fuzz: {'profiles': 500, 'n\_problems': 0, 'relaxation\_rate': 0.418, 'zero\_result\_rate': 0.208, 'kept\_mean': 6.84} Model IDs:  
* llm: none (Phase 3 makes no Gemini calls)  
* embed (optional semantic\_scores): BAAI/bge-m3 at the bundle revision Tests:  
* young single: PASS  
* parent of 2: PASS  
* age 58: PASS  
* age 66 (expect 0): PASS  
* health-interested: PASS  
* budget below all premiums: PASS  
* extra: no child, education: PASS  
* extra: Islamic only: PASS  
* zero mandatory violations (scenarios): PASS  
* fuzz 500 profiles: PASS  
* latency p50 2.25 / p95 5.81 / max 14.29 ms \< 50: PASS  
* session round trip: PASS Known unknowns:  
* gender is not asked: rate-table premiums use the lower of the male/female yearly rate  
* premium unknown (no rate row, no stated minimum) at age 30: \['FAR-04', 'FAR-05', 'MET-01', 'MET-02', 'MET-04', 'MET-05', 'NLI-01', 'NLI-02', 'NLI-03', 'NLI-04', 'NLI-05', 'NLI-06'\]  
* is\_islamic NULL: \['FAR-01', 'FAR-02', 'FAR-03', 'FAR-04', 'FAR-05', 'FAR-06', 'MET-01', 'MET-02', 'MET-03', 'MET-04', 'MET-05', 'MET-06', 'MET-07', 'NLI-01', 'NLI-02', 'NLI-03', 'NLI-04', 'NLI-05'\] (islamic\_pref=yes keeps them as unknown:islamic)  
* max\_entry\_age NULL: \['NLI-04'\] \-\> can only ever be unverified\_ids  
* max\_sum\_assured\_bdt NULL: 17 policies \-\> cover\_capacity mostly unknown  
* constants (retirement age, independence age, real rate, 10% premium guide) are documented assumptions Next phase must not assume:  
* unverified\_ids are confirmed eligible: a mandatory field is NULL, show 'confirm with insurer'  
* a premium\_estimate is a quote: it is the cheapest allowed policy (min SA), or the stated minimum  
* relaxed\_rules empty means every preference matched: check soft\_flags 'unknown:' entries too  
* fit\_score is a filter-agreement score, not a suitability judgement by an expert  
* need\_document is deterministic; if Phase 4 uses HyDE, embed both with the same model and revision

\=== PHASE 4 HANDOFF \=== Written: 2026-12-04T09:07:44 by worker D Status: PASS (3 warnings) (profile final) Schema version: HyDE hyde-v1: 3 header lines \+ the 11 headings of templates/summary\_template.md; unknowns \= 'Not specified by the visitor.' Files written:

* workers/member\_D/phase4/run\_log.json  
* workers/member\_D/phase4/samples/\<session\>.{llm,template}.txt  
* cache/hyde/D/\<ab\>/\<sha256\>.json (validated LLM text)  
* /content/chroma\_users collection 'user\_hyde\_queries' (local, not Drive)  
* sessions/D/p4test-\*/hyde.txt Functions exposed:  
* phase4\_hyde.hyde\_text(norm\_profile) \-\> (text, path in {'llm','cache','template'})  
* phase4\_hyde.hyde(norm\_profile, use\_llm=True) \-\> dict (text, path, reason, problems, ms, key)  
* phase4\_hyde.build\_template\_hyde(norm\_profile) \-\> str (deterministic, always valid)  
* phase4\_hyde.hyde\_vector(text) \-\> float32 (1024,), unit norm, checked vs bundle\_manifest.json  
* phase4\_hyde.store\_hyde\_async(session\_id, text, vec, path='') \-\> Future; flush\_stores()  
* phase4\_hyde.audit() \-\> dict (policy count unchanged, user collection separate) Counts:  
* sessions: 6  
* LLM path (llm/cache/template): {'llm': 5, 'cache': 0, 'template': 1}  
* texts failing validation: 0  
* timing: {'llm\_text\_ms': {'n': 5, 'p50': 2014.1, 'max': 4133.7}, 'template\_text\_ms': {'p50': 0.5, 'max': 1.0}, 'embed\_ms (uncached)': {'n': 11, 'p50': 5846.8, 'max': 8046.8}, 'online\_text\_plus\_embed\_ms': {'p50': 9199.3, 'max': 10539.6}, 'embedder\_load\_ms': 82099, 'hyde\_timeout\_s': 6, 'gemini\_deadline\_s': 10, 'device': 'cpu'}  
* cosine LLM vs template (per session): {'age 58': 1.0, 'age 66 (expect 0)': 0.964, 'budget below all premiums': 0.97, 'health-interested': 0.962, 'parent of 2': 0.969, 'young single': 0.955}  
* policy collection count before/after: 20/20  
* user collection count: 11 Model IDs:  
* hyde: gemini-flash-lite-latest  
* temperature: 0.2  
* visitor\_budget\_s: 6  
* gemini\_request\_deadline\_s: 10  
* embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181, dim 1024, normalize\_embeddings=True Tests:  
* 11 headings in order, 1-4 sentences, no markdown (phase2.validate\_summary) on every text: PASS  
* no insurer/product names; every number copied from the profile: checked per text  
* template deterministic (built twice, identical): checked per session  
* embedder \== bundle manifest (model, dim, revision): PASS  
* smoke queries re-embedded \== manifest smoke\_test (same top-1, scores within 0.01): PASS  
* audit: policy count 20 \== policy\_ids.json 20 \== manifest, zip sha256 \== manifest and unchanged, user store separate: PASS  
* top-3 preview per session: HUMAN CHECK (see run\_log.json) Known unknowns:  
* embedding takes \~5.8s per text on CPU: use a GPU runtime for the live app (same vectors), or accept the delay  
* LLM path fell back to the template for 1/6 sessions  
* policy documents in Chroma have no 'Policy name/Company/Policy type' lines but HyDE text does: ablate with/without header lines in Phase 6  
* fallback: config.EMBED\_REVISION is None: pinned to the bundle revision 5617a9f61b028005a4858fdac845db406aefb181 for this process (set it in config.py to make this permanent)  
* fallback: Gemini needs a request deadline \>= 10s: requests use 10s, the visitor waits at most HYDE\_TIMEOUT\_S=6s; a slower answer finishes in the background and is cached for the next identical profile  
* fallback: llm.gemini\_text has no max\_output\_tokens parameter: output length is bounded by the prompt and the 1-4 sentence validation only  
* HyDE wording is LLM-generated: the template path is the reproducible baseline Next phase must not assume:  
* the HyDE text is ever a real policy: it states visitor needs only  
* path \== 'llm': quota, timeout or invalid output gives 'template' (check the path and reason fields)  
* user\_hyde\_queries persists: it lives in /content and is lost when the runtime resets  
* store\_hyde\_async has finished when the response is sent: call flush\_stores() before reading it back

\=== PHASE 5 HANDOFF \=== Written: 2026-12-05T19:49:19 by worker D Status: PARTIAL (1 warnings) (profile final) Schema version: phase5-result-v1; scoring v2 final \= alpha*S\_sem \+ beta*S\_lex \+ (1-alpha-beta)*S\_struct \- 0.05*unverified; catalogue e541a7ab2c1f Files written:

* workers/member\_D/phase5/run\_log.json  
* workers/member\_D/phase5/samples/\<scenario\>.json  
* workers/member\_D/phase5/app\_log.jsonl (app errors)  
* cache/phase5/D/section\_vectors\_*.npz, lexical\_*.json  
* sessions/D/\<sid\>/recommendation.json, latency.json (+ Phase 3 files, hyde.txt) Functions exposed:  
* phase5\_rank.get\_engine() \-\> Engine (loaded once per process)  
* Engine.recommend(profile, \*, hyde\_mode=None, weights=None, diversity=True, session=True) \-\> Result dict  
* Engine.start\_speculative(partial\_profile, visitor=None, delay=0) \-\> job\_id; Engine.get\_result(profile, job\_id)  
* Engine.preview(profile) \-\> eligible/unverified counts (SQL filter only)  
* phase5\_rank.check\_result(engine, profile, filter\_result, result) \-\> hard-check problems  
* phase5\_app.build\_app(engine) \-\> gr.Blocks; phase5\_app.launch(share=True) \-\> public URL Counts:  
* runs: 16  
* picks per scenario \[llm\]: {'young single': \['NLI-03', 'MET-06', 'NLI-02'\], 'parent of 2': \['FAR-02', 'MET-01', 'MET-06'\], 'age 58': \['FAR-04', 'MET-06', 'MET-07'\], 'age 66 (expect 0)': \[\], 'health-interested': \['MET-01', 'FAR-04', 'NLI-03'\], 'budget below all premiums': \['FAR-04', 'NLI-03', 'MET-01'\], 'extra: no child, education': \['MET-06', 'FAR-03', 'FAR-01'\], 'extra: Islamic only': \['MET-01', 'NLI-03', 'MET-06'\]}  
* latency summary: {'device': 'cuda', 'gpu': 'Tesla T4', 'runs\_per\_profile': 10, 'first\_p50\_ms': 2835.8, 'first\_max\_ms': 5240.06, 'warm\_p50\_ms': 27.3, 'warm\_p95\_ms': 488.4, 'speculative\_p50\_ms': 31.1, 'speculative\_hits': 7, 'speculative\_n': 7, 'p95\_target\_ms': None, 'measured\_from': 'submit'}  
* gemini calls in test: 14  
* engine load ms: {'bundle': 3776.4, 'policies': 3.5, 'riders': 0.4, 'links': 161.1, 'weights': 1051.9, 'embedder': 68072.3, 'sections': 18266.7, 'lexical': 33.3, 'total': 91366.2}  
* packages: {'packages': {'FlagEmbedding': '1.4.2', 'accelerate': '1.16.0', 'chromadb': '1.5.9', 'datasets': '4.8.5', 'google-genai': '2.12.1', 'gradio': '6.33.0', 'numpy': '2.4.6', 'peft': '0.22.0', 'sentence-transformers': '6.3.0', 'torch': '2.14.1+cu130', 'transformers': '5.24.0'}, 'bundle\_packages': {'chromadb': '1.5.9', 'google-genai': '2.12.1', 'numpy': '2.4.6', 'sentence-transformers': '6.3.0', 'torch': '2.14.1+cpu'}, 'installed\_now': \['chromadb==1.5.9', 'sentence-transformers==6.3.0', 'gradio==6.33.0', 'FlagEmbedding==1.4.2'\], 'core\_drift': {}, 'flagembedding\_import': "ModuleNotFoundError: No module named 'transformers.modeling\_attn\_mask\_utils'"} Model IDs:  
* embed: BAAI/bge-m3 @ 5617a9f61b028005a4858fdac845db406aefb181, normalize\_embeddings=True  
* lexical: {'available': False, 'reason': "ModuleNotFoundError: No module named 'transformers.modeling\_attn\_mask\_utils'"}  
* hyde: gemini-flash-lite-latest (HYDE\_MODE=llm)  
* weights: {'alpha': 0.5555555555555556, 'beta': 0.0, 'requested': {'alpha': 0.5, 'beta': 0.1}, 'source': 'defaults', 'lexical\_available': False, 'rescaled': True, 'struct': 0.4444444444} Tests:  
* ids within Phase 3 eligible ∪ unverified; 0 mandatory violations; age 66 \-\> 0 picks with reasons, no Gemini call, no embedding; \<= 2 places per insurer after a diversity swap; every match reason has a same-field evidence page, none website-sourced; claim numbers only with year, metric, source and as-of, risk badge when low; no '\<official name\>' placeholder; scores in range; final reproducible: PASS  
* session round trip (Drive sessions \+ HyDE store): PASS  
* 3 profiles' picks and match reasons: HUMAN CHECK (notebook Step 8\) Known unknowns:  
* lexical signal unavailable: ModuleNotFoundError: No module named 'transformers.modeling\_attn\_mask\_utils'  
* fallback: claim\_metrics is empty in the bundle: using master/claim\_metrics.csv until WORKER D rebuilds the bundle (python run.py bundle)  
* fallback: no logo file for \['NLI'\] in bundle/logos or assets/logos: a text wordmark is shown  
* fallback: bundle/weights.json not found: weights alpha=0.5, beta=0.1 (defaults)  
* fallback: doc 7.5 section-weights table missing: S\_sem uses equal weights over the known sections  
* fallback: S\_struct table missing from the doc: pass=1, relaxed fail=0, unknown and n/a left out  
* fallback: F1 decision pending: HYDE\_MODE='llm' is the default, not a documented decision  
* fallback: no PHASE5\_P95\_TARGET\_MS: latency is reported only (no PASS/FAIL gate)  
* fallback: lexical signal unavailable (ModuleNotFoundError: No module named 'transformers.modeling\_attn\_mask\_utils'): beta=0, alpha rescaled to alpha/(1-beta) Next phase must not assume:  
* relative strength is a probability: it is min-max of final within the eligible candidates  
* a premium\_basis is a quote: it is the cheapest allowed policy (rate table x min SA) or the stated minimum  
* unverified picks are confirmed eligible: a mandatory field is NULL ('Verify eligibility with the insurer')  
* S\_lex is always on: lexical may be unavailable (beta=0, alpha rescaled; see result\['weights'\])  
* the section-weights / S\_struct tables / F1 decision are final: defaults while doc 9c is empty  
* user\_hyde\_queries persists: /content is wiped on runtime reset (sessions/\<W\>/\<sid\>/hyde.txt stays)

&nbsp;