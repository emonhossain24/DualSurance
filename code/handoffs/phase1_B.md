=== PHASE 1 HANDOFF ===
Written: 2026-11-30T08:23:44 by worker B
Status: PASS (profile final, DONE.json written)
Schema version: v2 (53 columns from templates/master_schema_header.csv; 43 filled by Gemini)
Files written:  - workers/member_B/extract.jsonl (6 lines)
  - workers/member_B/riders.jsonl (9 lines)
  - workers/member_B/run_log.json
  - workers/member_B/DONE.json
Functions exposed:  - phase1_extract.main(argv) / run(flush)
  - phase1_extract.load_header(), models() -> (header, Variant, Extraction)
  - phase1_extract.validate_variant(rec, header, pages, rider_evidence)
  - phase1_extract.load_worker(dir) -> variants, rates, riders, complete_ids, done
Counts:  - assigned ids: 5
  - ids done: 5/5
  - variants: 6
  - variants per id: {'FAR-02': 1, 'FAR-06': 1, 'MET-04': 2, 'NLI-01': 1, 'NLI-05': 1}
  - rate rows: 0
  - riders: 9
  - premium_source: {'stated_minimum': 2, 'none': 4}
  - variants with CHECK warnings: 4
  - variants missing evidence: 0
  - variants with a null mandatory field: 3
  - scanned PDFs: ['MET-04']
  - text-schema fallback ids: none
  - failed this run: none
  - api calls this run: 5
  - cache hits this run: 0
Model IDs:  - extract (in order): ['models/gemini-3.6-flash', 'models/gemini-3.5-flash']
  - used per id: {'FAR-02': 'models/gemini-3.6-flash', 'FAR-06': 'models/gemini-3.6-flash', 'MET-04': 'models/gemini-3.6-flash', 'NLI-01': 'models/gemini-3.6-flash', 'NLI-05': 'models/gemini-3.6-flash'}
Tests:  - header: 53 columns, all 10 code columns present: PASS
  - extract.jsonl integrity: 5 complete ids, 0 unfinished, 0 unreadable lines
  - range/enum checks: 0 variants flagged (kept, see extraction_notes)
  - evidence check: 0 variants have non-null fields without evidence
Known unknowns:  - scanned PDFs (check against the page images): ['MET-04']
  - plan_category, profit_bonus, accidental_benefit have no definition in the spec: values are Gemini's reading of the brochure
Next phase must not assume:  - any row is verified (all are verification_status=draft)
  - a rider with empty variant_id belongs to one variant (it covers the whole brochure)
  - premium data is complete (see premium_source counts)
