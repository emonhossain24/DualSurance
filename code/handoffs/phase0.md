=== PHASE 0 HANDOFF ===
Written: 2026-11-29T20:05:46 by worker C
Status: PASS
Schema version: v2 (53 columns, 11 headings)
Files written:  - code/config.py
  - code/llm.py
  - code/check_env.py
  - code/run.py
  - code/registry.py
  - master/policy_registry.csv
  - master/assignments.csv
  - templates/csv_template.csv
  - templates/summary_template.txt
Functions exposed:  - llm.gemini_json(prompt, schema=None, pdf_path=None, model=None, ...)
  - llm.gemini_text(...)
  - llm.print_stats()
  - config.my_policy_ids()
  - config.ensure_dirs()
Counts:  - PDFs: 20
  - unique ids: 20
  - per worker: {'C': 5, 'B': 5, 'A': 5, 'D': 5}
Model IDs:  - extract: models/gemini-3.8-flash
  - fast: gemini-flash-lite-latest
  - embed: BAAI/bge-m3
Tests:  - run.py check PASS
  - cache miss then hit PASS
Known unknowns:  - brochure_url missing for: FAR-01, FAR-02, FAR-03, FAR-04, FAR-05, FAR-06, MET-01, MET-02, MET-03, MET-04, MET-05, MET-06, MET-07, MET-08, NLI-01, NLI-02, NLI-03, NLI-04, NLI-05, NLI-06
Next phase must not assume:  - variant split not done yet
  - no premium data verified yet
