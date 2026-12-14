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


# ============================================================================ PHASE 2: build_bundle (WORKER D)
# Paste this block at the END of code/merge.py. It reuses what merge.py already imports
# (argparse, hashlib, json, re, Counter, config as C, handoff, phase1_extract as P) and its constants
# RATES_CSV, RIDERS_CSV, CATALOGUE_VERSION_TXT. New names start with build_bundle / _bb_.
#   python run.py bundle                  final: every gate is a hard failure
#   python run.py bundle --allow-partial  dev: completeness gates (20 ids, DONE.json per worker) become warnings
import gc as _bb_gc
import html as _bb_html
import importlib.metadata as _bb_meta
import io as _bb_io
import os as _bb_os
import shutil as _bb_shutil
import sqlite3 as _bb_sqlite3
import tempfile as _bb_tempfile
import types as _bb_types
import typing as _bb_typing
import zipfile as _bb_zipfile
from pathlib import Path as _BbPath

import numpy as np

CLAIM_METRICS_CSV = C.MASTER_DIR / "claim_metrics.csv"
_BB_CLAIM_COLS = [("company_code", "TEXT"), ("year", "INTEGER"), ("metric", "TEXT"), ("value", "REAL"),
                  ("source", "TEXT"), ("as_of", "TEXT")]
_BB_PREMIUM_RANK = {"rate_table": 3, "stated_minimum": 2, "example_only": 1, "none": 0}
_BB_LOGO_EXT = (".png", ".svg", ".jpg", ".jpeg", ".webp")
_BB_SQL = {"INTEGER": "INTEGER", "REAL": "REAL", "TEXT": "TEXT", "BOOL": "INTEGER", "JSON": "TEXT"}
_BB_CHROMA_KEYS = ("company_code", "policy_type", "min_entry_age", "max_entry_age", "max_maturity_age",
                   "is_islamic", "premium_source", "n_variants", "has_null_mandatory", "scanned_pdf")


def _bb_q(name: str) -> str:
    """Quote an SQLite identifier."""
    return '"' + name.replace('"', '""') + '"'


def _bb_fmt(v) -> str:
    """12345 -> '12,345'; 12.5 -> '12.50'; text unchanged."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return str(v)
    return f"{int(v):,}" if float(v).is_integer() else f"{v:,.2f}"


# ----------------------------------------------------------------------------- typing
def _bb_kind_of_annotation(ann) -> str | None:
    """Variant field annotation -> INTEGER | TEXT | BOOL | JSON (None = unknown)."""
    origin, args = _bb_typing.get_origin(ann), _bb_typing.get_args(ann)
    if origin in (_bb_typing.Union, _bb_types.UnionType):
        inner = [a for a in args if a is not type(None)]
        return _bb_kind_of_annotation(inner[0]) if len(inner) == 1 else "TEXT"
    if origin is _bb_typing.Literal:
        return "TEXT"
    if origin in (list, dict) or ann in (list, dict):
        return "JSON"
    return {bool: "BOOL", int: "INTEGER", float: "REAL", str: "TEXT"}.get(ann)


def _bb_column_kinds(header: list[str]) -> dict[str, str]:
    """Types from phase1_extract.models() Variant; code columns (not in Variant) from P.col_kind."""
    _, variant, _ = P.models()
    anns = {k: f.annotation for k, f in variant.model_fields.items()}
    by_kind = {"int": "INTEGER", "bool": "BOOL", "list": "JSON", "enum_list": "JSON", "evidence": "JSON",
               "enum": "TEXT", "str": "TEXT"}
    return {c: (_bb_kind_of_annotation(anns[c]) if c in anns else None) or by_kind[P.col_kind(c)] for c in header}


def _bb_sql_value(v, kind: str):
    """Typed value -> SQLite value. None / '' / [] stay NULL (never 0)."""
    if P.is_null(v):
        return None
    if kind == "BOOL":
        if not isinstance(v, bool):
            raise TypeError(f"expected bool, got {v!r}")
        return int(v)
    if kind == "JSON":
        return json.dumps(v, ensure_ascii=False)
    if kind == "INTEGER":
        return int(v)
    if kind == "REAL":
        return float(v)
    return str(v)


def _bb_infer_kinds(cols: list[str], rows: list[dict]) -> dict[str, str]:
    """rates / riders / claim_metrics have no schema: INTEGER / REAL if every non-empty value parses."""
    kinds = {}
    for c in cols:
        vals = [(r.get(c) or "").replace(",", "").strip() for r in rows]
        vals = [v for v in vals if v]
        if c in ("policy_id", "variant_id", "company_code") or not vals:
            kinds[c] = "TEXT"
        elif all(re.fullmatch(r"-?\d+", v) for v in vals):
            kinds[c] = "INTEGER"
        elif all(re.fullmatch(r"-?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", v) for v in vals):
            kinds[c] = "REAL"
        else:
            kinds[c] = "TEXT"
    return kinds


def _bb_csv_value(raw: str, kind: str):
    s = (raw or "").strip()
    if s == "":
        return None
    if kind == "INTEGER":
        return int(s.replace(",", ""))
    if kind == "REAL":
        return float(s.replace(",", ""))
    return s


# ----------------------------------------------------------------------------- per-policy aggregation
def _bb_agg(pid: str, typed: list[dict]) -> dict:
    """Policy-level facts over all its variants. Unknown = None (omitted from Chroma metadata)."""
    def vals(c):
        return [t[c] for t in typed if t.get(c) is not None]

    def ints(c):
        return [x for x in vals(c) if isinstance(x, int) and not isinstance(x, bool)]

    srcs = vals("premium_source")
    names = list(dict.fromkeys(vals("policy_name")))
    isl = vals("is_islamic")
    return {
        "company_code": (vals("company_code") or [None])[0],
        "policy_name": names[0] if names else None,
        "variant_names": names,
        "policy_type": (vals("policy_type") or [None])[0],
        "policy_types": sorted(set(vals("policy_type"))),
        "min_entry_age": min(ints("min_entry_age"), default=None),
        "max_entry_age": max(ints("max_entry_age"), default=None),
        "max_maturity_age": max(ints("max_maturity_age"), default=None),
        "min_term_yrs": min(ints("min_term_yrs"), default=None),
        "max_term_yrs": max(ints("max_term_yrs"), default=None),
        "is_islamic": any(isl) if isl else None,
        "premium_source": max(srcs, key=lambda s: _BB_PREMIUM_RANK.get(s, -1)) if srcs else None,
        "min_annual_premium_bdt": min(ints("min_annual_premium_bdt"), default=None),
        "premium_example": next((x[0] for x in vals("premium_example_json") if isinstance(x, list) and x), None),
        "n_variants": len(typed),
        "has_null_mandatory": any(t.get(c) is None for t in typed for c in P.MANDATORY_COLS),
        "scanned_pdf": pid in C.SCANNED_PDF_IDS,
    }


def _bb_premium_line(a: dict) -> str:
    """Only figures the master gives. Rates are per 1,000 BDT sum assured, never shown as a premium."""
    src = a["premium_source"]
    if src in ("stated_minimum", "rate_table") and a["min_annual_premium_bdt"] is not None:
        return f"From BDT {_bb_fmt(a['min_annual_premium_bdt'])} per year"
    if src == "rate_table":
        return "Premium from rate table (per 1,000 BDT sum assured)"
    if src == "example_only" and a["premium_example"]:
        ex = str(a["premium_example"])
        return "Example: " + (ex if len(ex) <= 140 else ex[:137] + "...")
    return "Premium on request"


def _bb_card(pid: str, a: dict, company: str, logo: str | None, ideal: str | None) -> str:
    """One self-contained card: html-escaped, no links (brochure_url is empty), no JS."""
    def e(v):
        return _bb_html.escape("Not stated" if v is None or v == "" else str(v), quote=True)

    def rng(lo, hi, unit):
        if lo is None and hi is None:
            return "Not stated"
        if lo is None:
            return f"up to {hi} {unit} (minimum not stated)"
        if hi is None:
            return f"from {lo} {unit} (maximum not stated)"
        if lo == hi:
            return f"{lo} {unit}"
        return f"{lo}–{hi} {unit}"

    term = rng(a["min_term_yrs"], a["max_term_yrs"], "years")
    if a["max_maturity_age"] is not None:
        term += f"; maturity by age {a['max_maturity_age']}"
    ptype = ", ".join(t.replace("_", " ") for t in a["policy_types"]) or None
    out = [f'<div class="ds-card" data-policy-id="{e(pid)}">']
    if logo:
        out.append(f'<img class="ds-logo" src="logos/{e(logo)}" alt="{e(company)} logo">')
    out += [f'<div class="ds-company">{e(company)}</div>',
            f'<div class="ds-name">{e(a["policy_name"])}</div>',
            f'<div class="ds-type">{e(ptype)}</div>',
            f'<div class="ds-row"><span>Entry age</span> {e(rng(a["min_entry_age"], a["max_entry_age"], "years"))}</div>',
            f'<div class="ds-row"><span>Term / maturity</span> {e(term)}</div>',
            f'<div class="ds-row"><span>Premium</span> {e(_bb_premium_line(a))}</div>']
    if a["is_islamic"]:
        out.append('<span class="ds-badge ds-islamic">Islamic</span>')
    n = a["n_variants"]
    out += [f'<div class="ds-variants">{n} variant{"s" if n != 1 else ""}</div>',
            f'<p class="ds-ideal">{e(ideal)}</p>', "</div>"]
    return "".join(out)


def _bb_find_logo(code: str | None) -> _BbPath | None:
    if not code or not C.LOGOS_DIR.exists():
        return None
    for p in sorted(C.LOGOS_DIR.iterdir()):
        if p.is_file() and p.suffix.lower() in _BB_LOGO_EXT and p.stem.lower() == code.lower():
            return p
    return None


# ----------------------------------------------------------------------------- gates
class _BbGates:
    """kind: hard (always fails) | complete (fails unless --allow-partial) | warn (never fails)."""

    def __init__(self, allow_partial: bool):
        self.allow_partial, self.rows, self.warnings = allow_partial, [], []

    def add(self, name: str, ok: bool, detail: str = "", kind: str = "hard") -> bool:
        if ok:
            res = "PASS"
        elif kind == "warn" or (kind == "complete" and self.allow_partial):
            res = "WARN"
            self.warnings.append(f"{name}: {detail}")
        else:
            res = "FAIL"
        self.rows.append({"gate": name, "result": res, "kind": kind, "detail": detail})
        return ok

    def warn(self, msg: str) -> None:
        print(f"[bundle] WARNING {msg}")
        self.warnings.append(msg)

    @property
    def failed(self) -> list[dict]:
        return [r for r in self.rows if r["result"] == "FAIL"]

    @property
    def partial(self) -> bool:
        return any(r["result"] == "WARN" and r["kind"] == "complete" for r in self.rows)

    def print_table(self) -> None:
        w = max(len(r["gate"]) for r in self.rows)
        print("\n" + "=" * 100 + "\nBUNDLE GATES")
        for r in self.rows:
            print(f"  {r['result']:<4}  {r['gate']:<{w}}  {r['detail'][:150]}")
        print("=" * 100)


# ----------------------------------------------------------------------------- main
def build_bundle(argv: list[str] | None = None) -> int:
    """WORKER D: gate every Phase 2 output, then write bundle/ (vectors, SQLite, Chroma zip, cards, manifest)."""
    C.require_integrator("bundle")
    ap = argparse.ArgumentParser(prog="run.py bundle")
    ap.add_argument("--allow-partial", action="store_true",
                    help="dev: count / DONE.json gates become warnings; integrity gates stay hard")
    args = ap.parse_args(argv if argv is not None else [])
    import phase2_index as P2

    created_at = C.now_iso()
    G = _BbGates(args.allow_partial)
    BD = C.BUNDLE_DIR

    # ---------------------------------------------------------- 1. load
    header, master_rows = P2.load_master()
    master_bytes = C.POLICIES_MASTER_CSV.read_bytes()
    cat_file = CATALOGUE_VERSION_TXT.read_text(encoding="utf-8").strip() if CATALOGUE_VERSION_TXT.exists() else None
    catalogue_version = hashlib.sha256(master_bytes).hexdigest()
    reg_ids = list(P2.registry().keys())
    master_ids = sorted({r["policy_id"] for r in master_rows})
    vids = [r["variant_id"] for r in master_rows]
    master_variants = {(r["policy_id"], r["variant_id"]) for r in master_rows}

    npz, dup_npz, models_seen, revs_seen, done_missing, summary_files = {}, [], set(), set(), [], {}
    for w, wdir in C.WORKER_DIRS.items():
        d = P2.phase2_dir(wdir)
        for f in sorted((d / "summaries").glob("*.txt")) if (d / "summaries").exists() else []:
            summary_files.setdefault(f.stem, []).append(f)
        if not (d / "DONE.json").exists():
            done_missing.append(w)
        if not (d / "embeddings.npz").exists():
            continue
        z = P2.load_npz(d / "embeddings.npz")
        models_seen.add(str(z["model"]))
        revs_seen.add(str(z["revision"]))
        for i, pid in enumerate(z["ids"].tolist()):
            if pid in npz:
                dup_npz.append(pid)
            npz[pid] = {"worker": w, "vector": z["vectors"][i], "dtype": z["vectors"].dtype, "dim": int(z["dim"]),
                        "sha": str(z["summary_sha256"][i])}
    dup_sum = sorted(p for p, fs in summary_files.items() if len(fs) > 1)

    # ---------------------------------------------------------- 2. gates
    exp = C.EXPECTED_POLICY_COUNT
    G.add("catalogue_version.txt == sha256(policies_master.csv)", cat_file == catalogue_version,
          f"file={cat_file and cat_file[:12]} actual={catalogue_version[:12]} (master edited after finalize?)")
    G.add("no duplicates (registry ids, variant_id, npz ids, summary files)",
          len(reg_ids) == len(set(reg_ids)) and len(vids) == len(set(vids)) and not dup_npz and not dup_sum,
          f"variant dups={sorted(k for k, n in Counter(vids).items() if n > 1)}, npz dups={dup_npz}, "
          f"summary dups={dup_sum}")
    G.add("registry ids == distinct master policy_ids", set(reg_ids) == set(master_ids),
          f"registry only={sorted(set(reg_ids) - set(master_ids))}, master only={sorted(set(master_ids) - set(reg_ids))}")
    G.add(f"registry == master == summaries == npz == {exp}",
          len(reg_ids) == len(master_ids) == exp and set(summary_files) == set(npz) == set(reg_ids),
          f"registry={len(reg_ids)} master={len(master_ids)} summaries={len(summary_files)} npz={len(npz)}",
          kind="complete")
    G.add("phase2/DONE.json for every worker", not done_missing, f"missing for {done_missing}", kind="complete")

    ids = [p for p in reg_ids if p in npz and p in summary_files]
    if not ids:
        G.add("at least one policy with a summary and a vector", False, "nothing to bundle")
        G.print_table()
        print("bundle stopped: no policy has both a summary and a vector")
        return 1

    typed, no_ver = {}, []
    for pid in ids:
        try:
            typed[pid] = [P2.typed_row(r, header) for r in P2.verified_rows(pid, master_rows)]
        except LookupError as e:
            no_ver.append(str(e))
    G.add("every bundled policy has >= 1 verified row", not no_ver, "; ".join(no_ver))

    bad_vec = [p for p in ids if npz[p]["dtype"] != np.float32 or npz[p]["vector"].shape != (C.EMBED_DIM,)
               or npz[p]["dim"] != C.EMBED_DIM or not np.isfinite(npz[p]["vector"]).all()
               or abs(float(np.linalg.norm(npz[p]["vector"])) - 1) >= 1e-3]
    G.add(f"vectors float32, dim {C.EMBED_DIM}, |norm-1| < 1e-3", not bad_vec, f"bad: {bad_vec}")
    G.add("one embed model + one revision across all npz",
          models_seen == {C.EMBED_MODEL} and len(revs_seen) == 1 and "None" not in revs_seen,
          f"models={sorted(models_seen)} revisions={sorted(revs_seen)}")

    headings = P2.template_headings()
    texts, sha_bad, invalid, residual, g_bad = {}, [], [], [], []
    for pid in ids:
        f = summary_files[pid][0]
        texts[pid] = f.read_text(encoding="utf-8")
        if P2.sha256_text(texts[pid]) != npz[pid]["sha"]:
            sha_bad.append(pid)
        probs = P2.validate_summary(texts[pid], headings)
        if probs:
            invalid.append(f"{pid}: {probs}")
        st = (P2._read_json(f.parent.parent / "grounding" / f"{pid}.json") or {}).get("status", "missing")
        if st == "residual_unsupported":
            residual.append(pid)
        elif st not in P2.GOOD_STATUSES:
            g_bad.append(f"{pid}={st}")
    G.add("npz summary_sha256 == current summary file", not sha_bad, f"edited after embedding: {sha_bad}")
    G.add("every summary passes validate_summary", not invalid, "; ".join(invalid))
    G.add("grounding report present and not failed", not g_bad, f"{g_bad}")
    G.add("no residual_unsupported summaries", not residual, f"ids={residual}", kind="warn")
    placeholders = sorted(k for k, v in C.COMPANY_NAMES.items() if "<" in str(v))
    G.add("C.COMPANY_NAMES has no '<' placeholder", not placeholders, f"codes={placeholders}",
          kind="hard" if C.PROFILE == "final" else "warn")
    aggs = {pid: _bb_agg(pid, typed.get(pid, [])) for pid in ids}
    n_null = sum(1 for pid in ids for t in typed.get(pid, []) if any(t.get(c) is None for c in P.MANDATORY_COLS))
    if len(ids) == exp:
        G.add("variants with a NULL mandatory field == 13 (Handoff 1)", n_null == 13, f"found {n_null}", kind="warn")

    G.print_table()
    if G.failed:
        handoff.write_handoff(2, {
            "Status": "FAILED", "Schema version": P.SCHEMA_VERSION,
            "Files written": ["none (gates failed before writing)"],
            "Tests": [f"{r['gate']}: {r['result']} {r['detail'][:120]}" for r in G.rows],
            "Next phase must not assume": ["bundle/ is current: this run FAILED its gates"]})
        handoff.combine()
        print(f"bundle stopped, nothing written: {len(G.failed)} gate(s) failed")
        return 1
    if G.partial:
        print(f"[bundle] --allow-partial: building {len(ids)} of {len(reg_ids)} policies: {ids}")

    # ---------------------------------------------------------- 3. bundle files
    vectors = np.stack([npz[p]["vector"] for p in ids]).astype(np.float32)
    P2.check_vectors(vectors, len(ids), "policy_vectors")
    files: dict[str, bytes] = {}
    buf = _bb_io.BytesIO()
    np.save(buf, vectors)
    files["policy_vectors.npy"] = buf.getvalue()
    files["policy_ids.json"] = (json.dumps(ids, ensure_ascii=False, indent=1) + "\n").encode()
    for pid in ids:
        files[f"summaries/{pid}.txt"] = texts[pid].encode("utf-8")
    files["policies_master.csv"] = master_bytes
    for name, src in (("rates.csv", RATES_CSV), ("riders.csv", RIDERS_CSV), ("claim_metrics.csv", CLAIM_METRICS_CSV)):
        if src.exists():
            files[name] = src.read_bytes()
        else:
            G.warn(f"{P._rel(src)} not found: no {name} in bundle")
            if (BD / name).exists():
                (BD / name).unlink()
    files["catalogue_version.txt"] = (catalogue_version + "\n").encode()
    for old in sorted((BD / "summaries").glob("*.txt")) if (BD / "summaries").exists() else []:
        if old.stem not in ids:
            old.unlink()
            print(f"[bundle] removed stale bundle/summaries/{old.name}")
    for rel, data in files.items():
        C.atomic_write_bytes(BD / rel, data)
    print(f"[bundle] wrote {len(files)} files (catalogue_version {catalogue_version[:12]})")

    # ---------------------------------------------------------- 4. SQLite (built in /content, then copied)
    local_db = C.LOCAL_DIR / "dualsurance.db"
    local_db.parent.mkdir(parents=True, exist_ok=True)
    for suf in ("", "-journal", "-wal", "-shm"):
        _BbPath(str(local_db) + suf).unlink(missing_ok=True)
    kinds = _bb_column_kinds(header)
    counts, rejects = {}, {}
    con = _bb_sqlite3.connect(local_db)
    try:
        cur = con.cursor()
        cur.execute(f"CREATE TABLE policies ({', '.join(f'{_bb_q(c)} {_BB_SQL[kinds[c]]}' for c in header)}, "
                    f"PRIMARY KEY (variant_id))")
        cur.execute("CREATE INDEX idx_policies_policy_id ON policies (policy_id)")
        for pid in ids:
            for t in typed[pid]:
                cur.execute(f"INSERT INTO policies VALUES ({', '.join('?' * len(header))})",
                            [_bb_sql_value(t[c], kinds[c]) for c in header])
        cur.execute("CREATE TABLE policy_index (policy_id TEXT PRIMARY KEY, company_code TEXT, display_name TEXT, "
                    "vector_row INTEGER NOT NULL, summary_sha256 TEXT NOT NULL)")
        for row, pid in enumerate(ids):
            cur.execute("INSERT INTO policy_index VALUES (?, ?, ?, ?, ?)",
                        (pid, aggs[pid]["company_code"], aggs[pid]["policy_name"], row, P2.sha256_text(texts[pid])))

        def load_table(table: str, src: _BbPath, check_refs: bool) -> None:
            rows = C.read_csv(src)
            cols = list(rows[0].keys()) if rows else []
            k = _bb_infer_kinds(cols, rows)
            cur.execute(f"CREATE TABLE {table} ({', '.join(f'{_bb_q(c)} {k[c]}' for c in cols)})")
            if "policy_id" in cols:
                cur.execute(f"CREATE INDEX idx_{table}_policy_id ON {table} (policy_id)")
            n, rej, skipped = 0, [], 0
            for i, r in enumerate(rows, 2):
                if check_refs:
                    pid, vid = (r.get("policy_id") or "").strip(), (r.get("variant_id") or "").strip()
                    if pid not in master_ids:
                        rej.append(f"line {i}: unknown policy_id {pid!r}")
                        continue
                    if vid and (pid, vid) not in master_variants:
                        rej.append(f"line {i}: variant_id {vid!r} not in master")
                        continue
                    if pid not in ids:
                        skipped += 1
                        continue
                cur.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(cols))})",
                            [_bb_csv_value(r.get(c), k[c]) for c in cols])   # empty variant_id -> NULL
                n += 1
            counts[table] = n
            if rej:
                rejects[table] = rej
                G.warn(f"{table}: {len(rej)} rows rejected (first: {rej[:3]})")
            if skipped:
                G.warn(f"{table}: {skipped} rows skipped (policy not in this partial bundle)")
            print(f"[bundle] {table}: {n} rows loaded, {len(rej)} rejected, {skipped} skipped")

        for table, src in (("rates", RATES_CSV), ("riders", RIDERS_CSV)):
            if src.exists():
                load_table(table, src, check_refs=True)
        if CLAIM_METRICS_CSV.exists():
            load_table("claim_metrics", CLAIM_METRICS_CSV, check_refs=False)
        else:
            cur.execute(f"CREATE TABLE claim_metrics ({', '.join(f'{c} {t}' for c, t in _BB_CLAIM_COLS)})")
            counts["claim_metrics"] = 0
            G.warn("master/claim_metrics.csv not found: claim_metrics table created EMPTY (never invent claim data)")
        cur.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        meta = {"catalogue_version": catalogue_version, "created_at": created_at, "profile": C.PROFILE,
                "schema_version": P.SCHEMA_VERSION, "embed_model": C.EMBED_MODEL, "embed_revision": next(iter(revs_seen)),
                "embed_dim": str(C.EMBED_DIM), "n_policies": str(len(ids)), "partial": str(G.partial)}
        cur.executemany("INSERT INTO meta VALUES (?, ?)", sorted(meta.items()))
        con.commit()
        integrity = cur.execute("PRAGMA integrity_check").fetchone()[0]
        tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        db_counts = {t: cur.execute(f"SELECT COUNT(*) FROM {_bb_q(t)}").fetchone()[0] for t in tables}
        null_kept = cur.execute("SELECT COUNT(*) FROM policies WHERE "
                                + " OR ".join(f"{_bb_q(c)} IS NULL" for c in P.MANDATORY_COLS)).fetchone()[0]
    finally:
        con.close()
    print(f"[bundle] sqlite integrity_check={integrity} rows={db_counts} variants with NULL mandatory={null_kept}")
    if integrity != "ok" or db_counts["policies"] != sum(len(typed[p]) for p in ids):
        print("bundle stopped: SQLite check failed")
        return 1
    C.atomic_write_bytes(BD / "dualsurance.db", local_db.read_bytes())

    # ---------------------------------------------------------- 5. Chroma (built in /content, zipped, verified)
    import chromadb
    from chromadb.api.client import SharedSystemClient
    cver = chromadb.__version__
    print(f"[bundle] chromadb {cver}")
    cdir = C.CHROMA_BUILD_DIR
    _bb_shutil.rmtree(cdir, ignore_errors=True)
    cdir.mkdir(parents=True, exist_ok=True)

    def chroma_meta(pid: str) -> dict:
        # Chroma rejects None and lists: an unknown value is OMITTED (missing key = unknown, keep the policy)
        return {k: aggs[pid][k] for k in _BB_CHROMA_KEYS if aggs[pid][k] is not None}

    client = chromadb.PersistentClient(path=str(cdir))
    if int(cver.split(".")[0]) >= 1:
        col = client.create_collection(C.CHROMA_COLLECTION, configuration={"hnsw": {"space": "cosine"}},
                                       embedding_function=None)
    else:
        col = client.create_collection(C.CHROMA_COLLECTION, metadata={"hnsw:space": "cosine"}, embedding_function=None)
    col.add(ids=ids, embeddings=vectors.tolist(), documents=[texts[p] for p in ids],
            metadatas=[chroma_meta(p) for p in ids])
    print(f"[bundle] chroma {C.CHROMA_COLLECTION}: {col.count()} items, "
          f"space={(getattr(col, 'configuration', None) or {}).get('hnsw', {}).get('space', col.metadata)}")
    del col, client
    SharedSystemClient.clear_system_cache()
    _bb_gc.collect()
    zbuf = _bb_io.BytesIO()
    with _bb_zipfile.ZipFile(zbuf, "w", _bb_zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(cdir.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(cdir).as_posix())
    C.atomic_write_bytes(BD / "chroma_policy.zip", zbuf.getvalue())
    with _bb_tempfile.TemporaryDirectory() as td:
        with _bb_zipfile.ZipFile(BD / "chroma_policy.zip") as zf:
            zf.extractall(td)
        c2 = chromadb.PersistentClient(path=td)
        col2 = c2.get_collection(C.CHROMA_COLLECTION)
        n_zip = col2.count()
        hit = col2.query(query_embeddings=[vectors[0].tolist()], n_results=1)
        del col2, c2
        SharedSystemClient.clear_system_cache()
        _bb_gc.collect()
    if n_zip != len(ids) or hit["ids"][0][0] != ids[0] or abs(hit["distances"][0][0]) > 1e-3:
        print(f"bundle stopped: chroma zip verify failed (count {n_zip} vs {len(ids)}, self-query {hit['ids']})")
        return 1
    print(f"[bundle] chroma_policy.zip verified: reopened count={n_zip}, cosine self-distance "
          f"{hit['distances'][0][0]:.1e}")

    # ---------------------------------------------------------- 6-7. logos + cards
    logo_for, no_logo = {}, []
    for code in sorted({aggs[p]["company_code"] for p in ids if aggs[p]["company_code"]}):
        lp = _bb_find_logo(code)
        if lp:
            C.atomic_write_bytes(BD / "logos" / lp.name, lp.read_bytes())
            logo_for[code] = lp.name
        else:
            no_logo.append(code)
    if no_logo:
        G.warn(f"no logo in {P._rel(C.LOGOS_DIR)} for company codes {no_logo} (cards show no image)")
    cards = {}
    for pid in ids:
        a = aggs[pid]
        secs, _ = P2.parse_summary(texts[pid], headings)
        s11 = P2.split_sentences(secs[-1][1]) if secs else []
        cards[pid] = _bb_card(pid, a, C.COMPANY_NAMES.get(a["company_code"], a["company_code"]),
                              logo_for.get(a["company_code"]), s11[0] if s11 else None)
    C.atomic_write_json(BD / "cards.json", cards)

    # ---------------------------------------------------------- 9. smoke test
    rev_npz = next(iter(revs_seen))
    if P2.embed_revision() != rev_npz:
        G.warn(f"query embedder revision {P2.embed_revision()} != catalogue revision {rev_npz}")
    qv = P2.embed_texts(list(C.SMOKE_QUERIES), batch_size=C.EMBED_BATCH_SIZE)
    client = chromadb.PersistentClient(path=str(cdir))
    col = client.get_collection(C.CHROMA_COLLECTION)
    smoke, disagree, k = [], [], min(3, len(ids))
    print("\n[bundle] SMOKE TEST (Chroma top 3 | top 1 by dot product on policy_vectors.npy)")
    for q, v in zip(C.SMOKE_QUERIES, qv):
        res = col.query(query_embeddings=[v.tolist()], n_results=k)
        c_ids, c_sc = res["ids"][0], [1 - d for d in res["distances"][0]]
        dots = vectors @ v
        d_idx = np.argsort(-dots, kind="stable")[:k]
        if float(dots[ids.index(c_ids[0])]) < float(dots[d_idx[0]]) - 1e-4:   # ties are not a disagreement
            disagree.append(q)
        print(f"  Q: {q!r}   (dot-product top 1: {ids[d_idx[0]]})")
        for pid, sc in zip(c_ids, c_sc):
            print(f"     {pid:<7} {sc:6.3f}  {', '.join(aggs[pid]['policy_types']):<22} {aggs[pid]['policy_name']}")
        smoke.append({"query": q, "chroma_top": [[p, round(s, 4)] for p, s in zip(c_ids, c_sc)],
                      "dot_top": [[ids[i], round(float(dots[i]), 4)] for i in d_idx]})
    print("HUMAN CHECK: are these sensible?\n")
    del col, client
    SharedSystemClient.clear_system_cache()

    # ---------------------------------------------------------- 8. manifest
    def ver(pkg):
        try:
            return _bb_meta.version(pkg)
        except _bb_meta.PackageNotFoundError:
            return "not installed"

    counts.update({"policies": len(ids), "variants": sum(len(typed[p]) for p in ids), "chroma": n_zip,
                   "rates_rejected": len(rejects.get("rates", [])), "riders_rejected": len(rejects.get("riders", [])),
                   "residual_unsupported": len(residual), "variants_null_mandatory": null_kept})
    models = {"extract": C.GEMINI_MODEL_EXTRACT, "fallback": C.GEMINI_MODEL_EXTRACT_FALLBACK,
              "fast": C.GEMINI_MODEL_FAST, "embed": C.EMBED_MODEL, "embed_revision": rev_npz, "dim": C.EMBED_DIM}
    sums = {p.relative_to(BD).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(BD.rglob("*")) if p.is_file() and p.name != "bundle_manifest.json"
            and not p.name.startswith(".")}
    C.atomic_write_json(BD / "bundle_manifest.json", {
        "created_at": created_at, "catalogue_version": catalogue_version, "profile": C.PROFILE,
        "partial": G.partial, "schema_version": P.SCHEMA_VERSION, "policy_ids": ids, "counts": counts,
        "files_sha256": sums, "models": models,
        "packages": {p: ver(p) for p in ("chromadb", "sentence-transformers", "torch", "google-genai", "numpy")},
        "chroma": {"collection": C.CHROMA_COLLECTION, "space": "cosine", "metadata_keys": list(_BB_CHROMA_KEYS),
                   "note": "a missing metadata key means UNKNOWN: Phase 3 filters must keep the policy"},
        "gates": G.rows, "smoke_test": smoke, "rejects": rejects, "warnings": G.warnings})
    _bb_os.sync()

    # ---------------------------------------------------------- 10. HANDOFF 2
    status = ("FAILED" if disagree else "PARTIAL" if G.partial
              else f"PASS ({len(G.warnings)} warnings)" if G.warnings else "PASS")
    handoff.write_handoff(2, {
        "Status": status,
        "Schema version": f"{P.SCHEMA_VERSION} ({len(header)} columns); catalogue_version {catalogue_version}",
        "Files written": [P._rel(BD / n) for n in sorted(sums)] + [P._rel(BD / "bundle_manifest.json")],
        "Functions exposed": ["merge.build_bundle(argv)  (python run.py bundle [--allow-partial], WORKER D)",
                              "phase2_index.load_embedder(), embed_texts(texts, batch_size=4) -> float32 (n, 1024)",
                              "phase2_index.load_summary(policy_id), validate_summary(text, headings)",
                              "bundle/policy_vectors.npy row i == policy_index.vector_row i == policy_ids.json[i]"],
        "Counts": counts,
        "Model IDs": models,
        "Tests": [f"{r['gate']}: {r['result']}" + (f" ({r['detail'][:100]})" if r["result"] != "PASS" else "")
                  for r in G.rows]
                 + [f"sqlite integrity_check={integrity}; rows {db_counts}",
                    f"chroma zip reopened: count {n_zip} == {len(ids)}; cosine self-distance ~0",
                    f"smoke test: Chroma top 1 scores as high as the dot-product top 1 for {len(smoke) - len(disagree)}/{len(smoke)} queries"
                    + (f" (DISAGREE: {disagree})" if disagree else ""),
                    "smoke test relevance: HUMAN CHECK (the code cannot judge relevance)"],
        "Known unknowns": [
            "claim_metrics: " + ("loaded" if CLAIM_METRICS_CSV.exists() else "NO SOURCE, table is EMPTY"),
            "premium data incomplete (RATE COLLECTION REQUIRED); rates.csv covers MET-03 only, per 1,000 BDT SA",
            f"rates.csv / riders.csv not re-validated by finalize; rejected here: rates "
            f"{len(rejects.get('rates', []))}, riders {len(rejects.get('riders', []))}",
            "brochure_url missing for all 20 policies (cards have no links)",
            "plan_category, profit_bonus, accidental_benefit have no spec definition (display only)",
            f"variants with a NULL mandatory field: {null_kept} (kept as NULL)"] + G.warnings,
        "Next phase must not assume": [
            "a Chroma metadata key is always present: a MISSING key means unknown, keep the policy",
            "premium data is complete: 'Premium on request' means unknown",
            "claim_metrics has rows (it may be EMPTY)",
            f"every summary sentence is grounded: residual_unsupported ids = {residual or 'none'}",
            "the smoke test proves relevance: it is human-judged",
            "a NULL age/term means 0: it means not stated",
            f"vectors match any embedder: queries must use {C.EMBED_MODEL}@{rev_npz}, normalize_embeddings=True"],
    })
    handoff.combine()
    C.print_handoff("bundle", "FAILED" if disagree else "PARTIAL" if G.partial else "OK",
                    counts=counts, notes=G.warnings or None)
    if disagree:
        print(f"bundle FAILED: Chroma and dot-product top 1 disagree for {disagree}")
        return 1
    return 0
