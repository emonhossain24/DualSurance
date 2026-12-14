=== PHASE 1 HANDOFF ===
Written: 2026-12-02T19:29:37 by worker D
Status: PASS (profile final, DONE.json written)
Schema version: v2 (53 columns from templates/master_schema_header.csv; 43 filled by Gemini)
Files written:  - workers/member_D/extract.jsonl (10 lines)
  - workers/member_D/riders.jsonl (14 lines)
  - workers/member_D/run_log.json
  - workers/member_D/DONE.json
Functions exposed:  - phase1_extract.main(argv) / run(flush)
  - phase1_extract.load_header(), models() -> (header, Variant, Extraction)
  - phase1_extract.validate_variant(rec, header, pages, rider_evidence)
  - phase1_extract.load_worker(dir) -> variants, rates, riders, complete_ids, done
Counts:  - assigned ids: 5
  - ids done: 5/5
  - variants: 10
  - variants per id: {'FAR-04': 1, 'MET-02': 1, 'MET-06': 4, 'MET-08': 3, 'NLI-03': 1}
  - rate rows: 0
  - riders: 14
  - premium_source: {'none': 3, 'stated_minimum': 7}
  - variants with CHECK warnings: 10
  - variants missing evidence: 0
  - variants with a null mandatory field: 4
  - scanned PDFs: ['MET-02', 'MET-06', 'MET-08']
  - text-schema fallback ids: none
  - failed this run: none
  - api calls this run: 0
  - cache hits this run: 0
Model IDs:  - extract (in order): ['models/gemini-3.6-flash', 'models/gemini-3.5-flash']
  - used per id: {'FAR-04': 'models/gemini-3.6-flash', 'MET-02': 'models/gemini-3.6-flash', 'MET-06': 'models/gemini-3.6-flash', 'MET-08': 'models/gemini-3.6-flash', 'NLI-03': 'models/gemini-3.6-flash'}
Tests:  - header: 53 columns, all 10 code columns present: PASS
  - extract.jsonl integrity: 5 complete ids, 0 unfinished, 0 unreadable lines
  - range/enum checks: 0 variants flagged (kept, see extraction_notes)
  - evidence check: 0 variants have non-null fields without evidence
Known unknowns:  - scanned PDFs (check against the page images): ['MET-02', 'MET-06', 'MET-08']
  - plan_category, profit_bonus, accidental_benefit have no definition in the spec: values are Gemini's reading of the brochure
Next phase must not assume:  - any row is verified (all are verification_status=draft)
  - a rider with empty variant_id belongs to one variant (it covers the whole brochure)
  - premium data is complete (see premium_source counts)
