"""DualSurance - Phase 1 - merge.py

  python run.py status            per worker: ids done/assigned, variants, DONE.json, last modified (anyone)
  python run.py merge1 [--force]  worker JSONL -> master/ draft sheet + rates + riders + review queue (D)
  python run.py finalize          reviewed master/policies_master.csv -> cleaned, validated, versioned (D)

merge1 writes  master/policies_master_draft.csv  (exact header order, verification_status=draft)
               master/rates.csv, master/riders.csv, master/review_queue.csv
Human review:  import the draft into Google Sheets, review against the PDFs, log every change in
               master/review_log.csv, set verification_status=verified, download as CSV to
               master/policies_master.csv
finalize       cleans Sheets artifacts, re-validates, writes master/policies_master.csv atomically,
               master/catalogue_version.txt (sha256), HANDOFF 1, HANDOFFS.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter

import config as C
import handoff
import phase1_extract as P

DRAFT_CSV = C.MASTER_DIR / "policies_master_draft.csv"
RATES_CSV = C.MASTER_DIR / "rates.csv"
RIDERS_CSV = C.MASTER_DIR / "riders.csv"
REVIEW_QUEUE_CSV = C.MASTER_DIR / "review_queue.csv"
REVIEW_LOG_CSV = C.MASTER_DIR / "review_log.csv"
CATALOGUE_VERSION_TXT = C.MASTER_DIR / "catalogue_version.txt"

RATE_FIELDS = ["variant_id", "policy_id", "variant_n", "age", "term_yrs", "mode", "rate_per_1000_sa", "page"]
RIDER_FIELDS = ["variant_id", "policy_id", "variant_n", "name", "covers", "extra_premium_basis", "evidence"]
QUEUE_FIELDS = ["priority", "variant_id", "policy_id", "policy_name", "null_fields", "fields_without_evidence",
                "range_warnings", "evidence_warnings", "scanned"]
REVIEW_LOG_FIELDS = ["variant_id", "field", "old", "new", "page", "reviewer"]
RATE_COLLECTION_MIN = 12          # brochures that need a rate_table / stated_minimum variant
REGISTRY_MAP = {"company_code": "company_code", "source_file": "rel_path", "source_sha256": "sha256"}


def _registry() -> dict[str, dict]:
    return {r["policy_id"]: r for r in C.read_csv(C.POLICY_REGISTRY_CSV)}


def _pages(reg: dict) -> int | None:
    s = str(reg.get("pages", "")).strip()
    return int(s) if s.isdigit() else None


def _rider_evidence(riders: list[dict]) -> dict[str, set]:
    """policy_id -> set of variant_ids (None = whole brochure) that have a rider with evidence."""
    out: dict[str, set] = {}
    for r in riders:
        if r.get("evidence"):
            out.setdefault(r["policy_id"], set()).add(r.get("variant_id") or None)
    return out


def _rate_collection(rows: list[dict], n_registry: int) -> tuple[int, bool]:
    ok = {r["policy_id"] for r in rows if r.get("premium_source") in P.RATE_OK_SOURCES}
    return len(ok), len(ok) < RATE_COLLECTION_MIN


# ---------------------------------------------------------------- status
def status(argv: list[str] | None = None) -> int:
    assigned: dict[str, list[str]] = {w: [] for w in C.WORKERS}
    if C.ASSIGNMENTS_CSV.exists():
        for a in C.read_csv(C.ASSIGNMENTS_CSV):
            assigned.setdefault(a.get("worker", "").upper(), []).append(a["policy_id"])
    print(f"{'worker':<7}{'ids done':<10}{'variants':>9}  {'DONE':<5} last modified (UTC)")
    for w in C.WORKERS:
        st = P.load_worker(C.WORKER_DIRS[w])
        ids = sorted(assigned.get(w, []))
        done = [i for i in ids if i in st["complete_ids"]]
        print(f"{w:<7}{f'{len(done)}/{len(ids)}':<10}{len(st['variants']):>9}  "
              f"{'yes' if st['done'] else 'no':<5} {st['mtime'] or '-'}")
        if st["incomplete_ids"] or st["bad_lines"]:
            print(f"       unfinished: {st['incomplete_ids']}  unreadable lines: {st['bad_lines']}")
    return 0


# ---------------------------------------------------------------- merge1
def merge1(argv: list[str] | None = None) -> int:
    C.require_integrator("merge1")
    ap = argparse.ArgumentParser(prog="run.py merge1")
    ap.add_argument("--force", action="store_true", help="partial test merge: ignore missing DONE.json / ids")
    force = ap.parse_args(argv if argv is not None else []).force
    header = P.load_header()
    registry = _registry()

    states = {w: P.load_worker(C.WORKER_DIRS[w]) for w in C.WORKERS}
    no_done = [w for w in C.WORKERS if not states[w]["done"]]
    if no_done:
        print(f"workers without DONE.json: {no_done}")
        if not force:
            print("stop: every worker must finish `python run.py phase1` (final profile) first, "
                  "or use `python run.py merge1 --force` for a partial test merge")
            return 1
        print("--force: partial TEST merge, using whatever complete ids exist")
    variants, rates, riders, errors = [], [], [], []
    for w in C.WORKERS:
        st = states[w]
        if not (st["done"] or force):
            continue
        d = st["done"] or {}
        stale = sorted(set(d.get("ids", [])) - set(st["complete_ids"]))
        if stale:
            errors.append(f"worker {w}: DONE.json lists ids that are not complete: {stale}")
        variants += st["variants"]
        rates += st["rates"]
        riders += st["riders"]

    vid_count = Counter(v["variant_id"] for v in variants)
    dups = sorted(k for k, n in vid_count.items() if n > 1)
    unknown = sorted({v["policy_id"] for v in variants} - set(registry))
    missing = sorted(set(registry) - {v["policy_id"] for v in variants})
    if dups:
        errors.append(f"duplicate variant_id (two workers extracted the same brochure?): {dups}")
    if unknown:
        errors.append(f"policy_ids not in policy_registry.csv: {unknown}")
    if missing and not force:
        errors.append(f"registry policy_ids with no variant: {missing}")
    if errors:
        print("merge1 stopped, nothing written:\n  - " + "\n  - ".join(errors))
        return 1

    variants.sort(key=lambda v: (v["policy_id"], int(v.get("variant_n") or 0), v["variant_id"]))
    for v in variants:
        v["null_fields"] = P.compute_null_fields(v, header)
    rider_ev = _rider_evidence(riders)
    queue = []
    for v in variants:
        rev = rider_ev.get(v["policy_id"], set())
        problems, no_ev, ev_warn = P.validate_variant(v, header, _pages(registry[v["policy_id"]]),
                                                      v["variant_id"] in rev or None in rev)
        high = any(P.is_null(v.get(c)) for c in P.MANDATORY_COLS)
        queue.append({"priority": "high" if high else "normal", "variant_id": v["variant_id"],
                      "policy_id": v["policy_id"], "policy_name": v.get("policy_name"),
                      "null_fields": ", ".join(v["null_fields"]), "fields_without_evidence": ", ".join(no_ev),
                      "range_warnings": "; ".join(problems), "evidence_warnings": "; ".join(ev_warn),
                      "scanned": bool(v.get("_scanned"))})
    queue.sort(key=lambda q: (q["priority"] != "high", q["variant_id"]))

    C.atomic_write_csv(DRAFT_CSV, [P.record_to_row(v, header) for v in variants], header)
    C.atomic_write_csv(RATES_CSV, [P.record_to_row(r, RATE_FIELDS) for r in
                                   sorted(rates, key=lambda r: (r["policy_id"], str(r.get("variant_id"))))],
                       RATE_FIELDS)
    C.atomic_write_csv(RIDERS_CSV, [P.record_to_row(r, RIDER_FIELDS) for r in
                                    sorted(riders, key=lambda r: (r["policy_id"], str(r.get("variant_id"))))],
                       RIDER_FIELDS)
    C.atomic_write_csv(REVIEW_QUEUE_CSV, [P.record_to_row(q, QUEUE_FIELDS) for q in queue], QUEUE_FIELDS)

    per = Counter(v["policy_id"] for v in variants)
    print(f"\nvariants per brochure ({len(variants)} variants, {len(per)}/{len(registry)} brochures):")
    for pid in sorted(registry):
        print(f"  {pid:<8} {per.get(pid, 0)}")
    print("variants by premium_source:")
    for k, n in sorted(Counter(v.get("premium_source") or "null" for v in variants).items()):
        print(f"  {k:<15} {n}")
    n_high = sum(1 for q in queue if q["priority"] == "high")
    print(f"high-priority variants (null age/term field): {n_high}")
    print(f"rate rows: {len(rates)}   riders: {len(riders)}")
    n_ok, required = _rate_collection(variants, len(registry))
    print(f"brochures with a rate_table/stated_minimum variant: {n_ok}/{len(registry)}")
    if required:
        print("RATE COLLECTION REQUIRED")
    if force and (missing or no_done):
        print(f"\nTEST MERGE ONLY (--force): missing ids {missing}, workers without DONE {no_done}")
    print(f"\nwritten: {', '.join(P._rel(p) for p in (DRAFT_CSV, RATES_CSV, RIDERS_CSV, REVIEW_QUEUE_CSV))}")
    print("next: import policies_master_draft.csv into Google Sheets, review (start with review_queue.csv), "
          "download as CSV to master/policies_master.csv, then `python run.py finalize`")
    return 0


# ---------------------------------------------------------------- finalize
_ISO_DATE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")


def _clean_text(s) -> str:
    return (s or "").replace(" ", " ").replace("​", "").strip()


def parse_cell(col: str, raw: str):
    """Sheets text -> typed value. Raises ValueError with a readable reason."""
    s = _clean_text(raw)
    if s == "":
        return None
    kind = P.col_kind(col)
    if kind == "int":
        t = s.replace(",", "").replace(" ", "")
        if not re.fullmatch(r"-?\d+(\.0+)?", t):
            raise ValueError(f"not a whole number: {s!r}")
        return int(float(t))
    if kind == "bool":
        if s.upper() in ("TRUE", "FALSE"):
            return s.upper() == "TRUE"
        raise ValueError(f"not TRUE/FALSE: {s!r}")
    if kind in ("list", "enum_list", "evidence"):
        try:
            v = json.loads(s)
        except ValueError as e:
            raise ValueError(f"invalid JSON ({e.msg} at char {e.pos})") from None
        if v is None:
            return None
        if not isinstance(v, list):
            raise ValueError(f"JSON must be a list, got {type(v).__name__}")
        if kind == "evidence":
            out = []
            for i, e in enumerate(v):
                try:
                    out.append(P.EvidenceItem.model_validate(e).model_dump(mode="json"))
                except Exception as ex:
                    raise ValueError(f"evidence item {i}: {P._short(ex, 160)}") from None
            return out
        v = [str(x).strip() if not isinstance(x, str) else x.strip() for x in v]
        if kind == "enum_list":
            v = [x.lower() for x in v]
            bad = [x for x in v if x not in P.PAYMENT_MODES]
            if bad:
                raise ValueError(f"items not in {list(P.PAYMENT_MODES)}: {bad}")
        return v or None
    if kind == "enum":
        t = s.lower()
        if t not in P.ENUM_COLS[col]:
            raise ValueError(f"{s!r} not in {list(P.ENUM_COLS[col])}")
        return t
    return s


def finalize(argv: list[str] | None = None) -> int:
    C.require_integrator("finalize")
    header = P.load_header()
    registry = _registry()
    src = C.POLICIES_MASTER_CSV
    if not src.exists():
        print(f"{P._rel(src)} not found: download the reviewed Google Sheet as CSV to that path first")
        return 1
    raw_rows = C.read_csv(src)
    errors, warnings = [], []
    cols_in = list(raw_rows[0].keys()) if raw_rows else []
    miss_cols = [c for c in header if c not in cols_in]
    extra_cols = [c for c in cols_in if c not in header and c]
    if miss_cols:
        errors.append(f"columns missing from the sheet: {miss_cols}")
    if extra_cols:
        warnings.append(f"extra sheet columns ignored: {extra_cols}")

    riders = []
    if RIDERS_CSV.exists():
        for r in C.read_csv(RIDERS_CSV):
            try:
                ev = json.loads(r.get("evidence") or "[]")
            except ValueError:
                ev = []
            riders.append({"policy_id": r["policy_id"], "variant_id": r.get("variant_id") or None, "evidence": ev})
    rider_ev = _rider_evidence(riders)

    rows, seen = [], Counter()
    for rownum, raw in enumerate(raw_rows, start=2):          # sheet row number; header is row 1
        if all(_clean_text(v) == "" for v in raw.values() if isinstance(v, str)):
            continue                                          # blank row exported by Sheets
        rec, where = {}, f"row {rownum}"
        for c in header:
            if c == "null_fields":
                continue
            try:
                rec[c] = parse_cell(c, raw.get(c))
            except ValueError as e:
                errors.append(f"{where} ({raw.get('variant_id', '?')}), column {c}: {e}")
                rec[c] = None
        vid, pid = rec.get("variant_id"), rec.get("policy_id")
        where = f"row {rownum} ({vid})"
        seen[vid] += 1
        reg = registry.get(pid)
        if reg is None:
            errors.append(f"{where}: policy_id {pid!r} not in policy_registry.csv")
        else:
            if not re.fullmatch(rf"{re.escape(pid)}-V[1-9]\d*", vid or ""):
                errors.append(f"{where}: variant_id must look like {pid}-V<n>")
            for col, rcol in REGISTRY_MAP.items():
                if col in rec and rec[col] != reg.get(rcol):
                    errors.append(f"{where}: {col} {rec[col]!r} differs from registry {reg.get(rcol)!r}")
            want = getattr(C, "COMPANY_NAMES", {}).get(reg["company_code"])
            if want and rec.get("company_name") != want:
                errors.append(f"{where}: company_name {rec.get('company_name')!r} differs from config {want!r}")
        if rec.get("verification_status") != "verified":
            errors.append(f"{where}: verification_status is {rec.get('verification_status')!r}, must be 'verified'")
        if rec.get("brochure_date") and not _ISO_DATE.match(rec["brochure_date"]):
            errors.append(f"{where}: brochure_date {rec['brochure_date']!r} is not ISO "
                          f"(Sheets may have reformatted it)")
        if rec.get("is_active") is None and "is_active" in header:
            warnings.append(f"{where}: is_active blank")
        rev = rider_ev.get(pid, set())
        problems, no_ev, ev_warn = P.validate_variant(rec, header, _pages(reg or {}), vid in rev or None in rev)
        errors += [f"{where}: {p}" for p in problems]
        if no_ev:
            warnings.append(f"{where}: no evidence for {', '.join(no_ev)}")
        warnings += [f"{where}: {w}" for w in ev_warn]
        if not rec.get("reviewer") or not rec.get("reviewed_at"):
            warnings.append(f"{where}: reviewer / reviewed_at blank")
        rec["null_fields"] = P.compute_null_fields(rec, header)
        rows.append(rec)

    dups = sorted(k for k, n in seen.items() if n > 1)
    if dups:
        errors.append(f"duplicate variant_id: {dups}")
    absent = sorted(set(registry) - {r.get("policy_id") for r in rows})
    if absent:
        errors.append(f"registry policy_ids with no row: {absent}")
    if not REVIEW_LOG_CSV.exists():
        warnings.append(f"{P._rel(REVIEW_LOG_CSV)} is missing (columns {', '.join(REVIEW_LOG_FIELDS)})")

    for w in warnings:
        print(f"WARNING {w}")
    if errors:
        print(f"\nfinalize stopped, nothing written: {len(errors)} errors")
        for e in errors:
            print(f"  ERROR {e}")
        return 1

    rows.sort(key=lambda r: (r["policy_id"], r["variant_id"]))
    C.atomic_write_csv(src, [P.record_to_row(r, header) for r in rows], header)
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    C.atomic_write_text(CATALOGUE_VERSION_TXT, digest + "\n")

    n_rates = len(C.read_csv(RATES_CSV)) if RATES_CSV.exists() else 0
    n_riders = len(C.read_csv(RIDERS_CSV)) if RIDERS_CSV.exists() else 0
    psrc = dict(sorted(Counter(r.get("premium_source") or "null" for r in rows).items()))
    null_mand = [r["variant_id"] for r in rows if any(P.is_null(r.get(c)) for c in P.MANDATORY_COLS)]
    n_ok, required = _rate_collection(rows, len(registry))
    if required:
        print("RATE COLLECTION REQUIRED")
    info = {
        "Status": f"PASS ({len(warnings)} warnings)",
        "Schema version": f"{P.SCHEMA_VERSION} ({len(header)} columns from {P._rel(C.SCHEMA_HEADER_CSV)})",
        "Files written": [P._rel(src) + " (cleaned, verified)", P._rel(CATALOGUE_VERSION_TXT),
                          "earlier by merge1: " + ", ".join(P._rel(p) for p in
                                                            (DRAFT_CSV, RATES_CSV, RIDERS_CSV, REVIEW_QUEUE_CSV))],
        "Functions exposed": ["merge.status / merge1 / finalize (python run.py status | merge1 | finalize)",
                              "phase1_extract.load_header(), validate_variant(), compute_null_fields()",
                              "merge.parse_cell(col, text) - Sheets text -> typed value"],
        "Counts": {"brochures": len({r['policy_id'] for r in rows}), "variants": len(rows),
                   "rate rows": n_rates, "riders": n_riders, "premium_source": psrc,
                   "rows with null mandatory fields": len(null_mand),
                   "brochures with rate_table/stated_minimum": f"{n_ok}/{len(registry)}",
                   "RATE COLLECTION REQUIRED": "yes" if required else "no",
                   "catalogue_version": digest},
        "Model IDs": {"extract": C.GEMINI_MODEL_EXTRACT},
        "Tests": ["finalize: 0 errors (types, enums, ranges, JSON, registry columns, ids)",
                  f"all {len(rows)} rows verification_status=verified: PASS",
                  f"every registry policy_id has >= 1 row ({len(registry)}): PASS",
                  "variant_id unique: PASS"],
        "Known unknowns": ([f"rows with a null mandatory field: {null_mand}"] if null_mand else []) +
                          ([f"{sum(1 for w in warnings if 'no evidence' in w)} rows with fields lacking evidence"]
                           if any('no evidence' in w for w in warnings) else []) +
                          (["review_log.csv missing"] if not REVIEW_LOG_CSV.exists() else []) +
                          ["rates.csv and riders.csv were written by merge1 and not re-validated by finalize"],
        "Next phase must not assume": ["every variant has a minimum premium or rate table"
                                       + (" (RATE COLLECTION REQUIRED)" if required else ""),
                                       "mandatory age/term fields are all filled" if null_mand
                                       else "rates.csv covers every variant",
                                       "riders with empty variant_id belong to one variant (they cover the brochure)"],
    }
    handoff.write_handoff(1, info)
    handoff.combine()
    return 0
