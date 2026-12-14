=== PHASE 1 HANDOFF ===
Written: 2026-12-02T19:29:53 by worker D
Status: PASS (8 warnings)
Schema version: v2 (53 columns from templates/master_schema_header.csv)
Files written:  - master/policies_master.csv (cleaned, verified)
  - master/catalogue_version.txt
  - earlier by merge1: master/policies_master_draft.csv, master/rates.csv, master/riders.csv, master/review_queue.csv
Functions exposed:  - merge.status / merge1 / finalize (python run.py status | merge1 | finalize)
  - phase1_extract.load_header(), validate_variant(), compute_null_fields()
  - merge.parse_cell(col, text) - Sheets text -> typed value
Counts:  - brochures: 20
  - variants: 26
  - rate rows: 152
  - riders: 38
  - premium_source: {'example_only': 1, 'none': 11, 'rate_table': 2, 'stated_minimum': 12}
  - rows with null mandatory fields: 13
  - brochures with rate_table/stated_minimum: 9/20
  - RATE COLLECTION REQUIRED: yes
  - catalogue_version: e541a7ab2c1fba69a1ec7d06deebf44c9ce459ba4274b7527ce41d926040682e
Model IDs:  - extract: models/gemini-3.6-flash
Tests:  - finalize: 0 errors (types, enums, ranges, JSON, registry columns, ids)
  - all 26 rows verification_status=verified: PASS
  - every registry policy_id has >= 1 row (20): PASS
  - variant_id unique: PASS
Known unknowns:  - rows with a null mandatory field: ['FAR-01-V1', 'FAR-03-V1', 'FAR-06-V1', 'MET-02-V1', 'MET-03-V1', 'MET-04-V1', 'MET-04-V2', 'MET-07-V1', 'MET-08-V1', 'MET-08-V2', 'MET-08-V3', 'NLI-01-V1', 'NLI-04-V1']
  - 8 rows with fields lacking evidence
  - rates.csv and riders.csv were written by merge1 and not re-validated by finalize
Next phase must not assume:  - every variant has a minimum premium or rate table (RATE COLLECTION REQUIRED)
  - mandatory age/term fields are all filled
  - riders with empty variant_id belong to one variant (they cover the brochure)
