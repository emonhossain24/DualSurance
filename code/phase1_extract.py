"""DualSurance - Phase 1 - phase1_extract.py

Gemini extraction of this worker's brochures into plan-VARIANT rows (one brochure -> 1..n variants).

  python run.py phase1            extract my assigned ids (first DEV_N in dev profile); resume-safe
  python run.py phase1 --flush    same, then flush + unmount Google Drive at the end

Writes ONLY to workers/member_<WORKER>/:
  extract.jsonl   one line per variant: every master column + bookkeeping keys that start with "_"
  rates.jsonl     one line per printed rate-table row  (variant_id, policy_id, ...)
  riders.jsonl    one line per rider (variant_id null = applies to the whole brochure)
  run_log.json    final profile only, once every assigned id is done
  DONE.json       final profile only, once every assigned id is done
Resume rule: an id is done when extract.jsonl holds all of its variants (every line carries
_n_variants). Lines of an unfinished id are removed from the three files before it is redone; the
Gemini answer is already in the llm cache, so redoing it costs no API call.
Helpers shared with merge.py: load_header, col_kind, gemini_cols, fact_cols, models, EvidenceItem,
validate_variant, compute_null_fields, is_null, load_worker, to_cell, record_to_row.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ValidationError, create_model

import config as C
import handoff
import llm

SCHEMA_VERSION = "v2"  # as recorded in HANDOFF 0

EXTRACT_JSONL = "extract.jsonl"
RATES_JSONL = "rates.jsonl"
RIDERS_JSONL = "riders.jsonl"
RUN_LOG_JSON = "run_log.json"
DONE_JSON = "DONE.json"

# ---------------------------------------------------------------- column contract
CODE_COLS = ("variant_id", "policy_id", "company_code", "company_name", "source_file", "source_sha256",
             "null_fields", "verification_status", "reviewer", "reviewed_at")   # filled by code, never Gemini

POLICY_TYPES = ("term", "endowment", "money_back", "child_education", "pension", "health_rider",
                "whole_life", "other")
PREMIUM_SOURCES = ("rate_table", "stated_minimum", "example_only", "none")
PAYMENT_MODES = ("monthly", "quarterly", "half_yearly", "yearly", "single")
VERIFICATION_STATUSES = ("draft", "verified", "disputed")
ENUM_COLS = {"policy_type": POLICY_TYPES, "premium_source": PREMIUM_SOURCES,
             "verification_status": VERIFICATION_STATUSES}

LIST_COLS = ("allowed_terms", "payment_modes", "covered_illnesses", "riders", "key_exclusions",
             "premium_example_json", "evidence_json", "null_fields")       # stored in CSV as JSON strings
# Types below are read from the column names (the spec lists only int|bool|str|list). Edit if needed.
INT_COLS = ("min_entry_age", "max_entry_age", "max_maturity_age", "min_term_yrs", "max_term_yrs",
            "min_annual_premium_bdt", "min_sum_assured_bdt", "max_sum_assured_bdt",
            "waiting_period_months", "surrender_after_yrs", "grace_period_days")
BOOL_COLS = ("is_islamic", "is_active", "rate_table_available", "has_health_cover", "has_critical_illness",
             "has_child_education", "has_pension", "has_hospitalization", "has_waiver_of_premium",
             "medical_exam_required", "policy_loan", "tax_benefit")
STR_COLS = ("policy_name", "plan_category", "brochure_date", "premium_basis", "death_benefit",
            "maturity_benefit", "survival_benefit_schedule", "profit_bonus", "accidental_benefit",
            "pre_existing_rule", "extraction_notes")

AGE_COLS = ("min_entry_age", "max_entry_age", "max_maturity_age")
MANDATORY_COLS = ("min_entry_age", "max_entry_age", "max_maturity_age", "min_term_yrs", "max_term_yrs")
NOT_FACT_COLS = ("evidence_json", "extraction_notes")     # no evidence needed, not counted in null_fields
RATE_OK_SOURCES = ("rate_table", "stated_minimum")
SCANNED_CHARS_PER_PAGE = 200
QUOTE_MAX_WORDS = 25

HINTS = {
    "policy_name": "plan name as printed, in English",
    "policy_type": "one of: " + ", ".join(POLICY_TYPES),
    "is_active": "false only if the brochure says the plan is withdrawn, otherwise null",
    "brochure_date": "ISO date (YYYY-MM-DD, or YYYY-MM / YYYY if only that is printed) or null",
    "min_entry_age": "whole years", "max_entry_age": "whole years", "max_maturity_age": "whole years",
    "min_term_yrs": "whole years", "max_term_yrs": "whole years",
    "allowed_terms": "every term offered, in whole years, as strings",
    "payment_modes": "items from: " + ", ".join(PAYMENT_MODES),
    "premium_basis": "exact wording the brochure uses for how the premium is set",
    "premium_source": "one of: " + ", ".join(PREMIUM_SOURCES),
    "min_annual_premium_bdt": "BDT integer, only if a minimum premium is stated; never from an example",
    "premium_example_json": "worked premium examples, each as one string, as printed",
    "min_sum_assured_bdt": "BDT integer", "max_sum_assured_bdt": "BDT integer",
    "riders": "names of the riders you list in riders[]",
    "waiting_period_months": "whole months", "surrender_after_yrs": "whole years",
    "grace_period_days": "whole days",
    "evidence_json": "evidence items, see rule 12",
    "extraction_notes": "short notes on anything uncertain or ambiguous, else null",
}

RULES = """You extract facts from ONE life-insurance brochure (the attached PDF) for a recommender database.
Rules:
1. Return one object in variants[] per plan VARIANT. A brochure may describe several plans (for example different
   entry ages or terms, or a child plan and an adult plan). If it describes one plan, return exactly one variant.
   Number variants variant_n = 1, 2, 3, ... in the order they appear.
2. Write values in English. Copy evidence quotes exactly as printed; keep Bangla quotes in Bangla, do not translate.
3. Ages and terms are whole years.
4. Money is BDT as an integer: 1 lakh = 100000, 1 crore = 10000000 (for example "5 lakh" -> 500000).
5. Yes/no fields: true only if the brochure explicitly offers it, false only if it explicitly says it is not
   offered, otherwise null.
6. premium_basis: the exact wording the brochure uses.
7. Never compute a minimum premium from an example.
8. premium_source: rate_table if a premium rate table is printed; stated_minimum if a minimum premium is stated;
   example_only if only a worked example is given; none if there is no premium information.
9. If a premium rate table is printed, return every row in rates[] with its variant_n and page.
10. brochure_date: ISO or null.
11. Riders go in riders[] (variant_n, or null if the rider applies to every variant) and their names in the
    variant's riders field.
12. evidence_json: for EVERY non-null field except evidence_json and extraction_notes, at least one item
    {field: the exact field name, quote: at most 25 words copied from the brochure, page: 1-based PDF page
    number, language: "en" or "bn"}.
13. Use only this brochure. No outside knowledge. Unknown -> null.
"""


class ExtractError(Exception):
    """One brochure could not be extracted; the run continues with the next id."""


# ---------------------------------------------------------------- header + types
def load_header() -> list[str]:
    """Master columns, in order, from config.SCHEMA_HEADER_CSV (comma or tab separated)."""
    p = Path(C.SCHEMA_HEADER_CSV)
    if not p.exists():
        raise FileNotFoundError(f"{p} not found (config.SCHEMA_HEADER_CSV)")
    lines = [ln for ln in p.read_text(encoding="utf-8-sig").splitlines() if ln.strip()]
    if not lines:
        raise ValueError(f"{p} is empty")
    first = lines[0]
    delim = "\t" if "\t" in first and "," not in first else ","
    cols = [c.strip() for c in next(csv.reader([first], delimiter=delim)) if c.strip()]
    dup = [c for c, n in Counter(cols).items() if n > 1]
    missing = [c for c in CODE_COLS if c not in cols]
    if dup or missing:
        raise ValueError(f"{p.name}: duplicate columns {dup}, missing code columns {missing}")
    return cols


def col_kind(col: str) -> str:
    if col == "payment_modes":
        return "enum_list"
    if col == "evidence_json":
        return "evidence"
    if col in ENUM_COLS:
        return "enum"
    if col in LIST_COLS:
        return "list"
    if col in INT_COLS:
        return "int"
    if col in BOOL_COLS:
        return "bool"
    return "str"


def gemini_cols(header: list[str]) -> list[str]:
    return [c for c in header if c not in CODE_COLS]


def fact_cols(header: list[str]) -> list[str]:
    return [c for c in gemini_cols(header) if c not in NOT_FACT_COLS]


def untyped_cols(header: list[str]) -> list[str]:
    known = set(CODE_COLS) | set(ENUM_COLS) | set(LIST_COLS) | set(INT_COLS) | set(BOOL_COLS) | set(STR_COLS)
    return [c for c in header if c not in known]


# ---------------------------------------------------------------- Pydantic models
class EvidenceItem(BaseModel):
    field: str
    quote: str
    page: int
    language: Literal["en", "bn"]


class RateRow(BaseModel):
    variant_n: int
    age: Optional[int]
    term_yrs: Optional[int]
    mode: Optional[str]
    rate_per_1000_sa: Optional[float]
    page: int


class Rider(BaseModel):
    variant_n: Optional[int]
    name: str
    covers: Optional[str]
    extra_premium_basis: Optional[str]
    evidence: list[EvidenceItem]


def _py_type(col: str):
    k = col_kind(col)
    if k == "int":
        return Optional[int]
    if k == "bool":
        return Optional[bool]
    if k == "enum":
        return Optional[Literal[ENUM_COLS[col]]]
    if k == "enum_list":
        return Optional[list[Literal[PAYMENT_MODES]]]
    if k == "evidence":
        return list[EvidenceItem]
    if k == "list":
        return Optional[list[str]]
    return Optional[str]


_MODELS = None


def models():
    """(header, Variant, Extraction), built once from the header file. No defaults (Gemini rejects them)."""
    global _MODELS
    if _MODELS is None:
        header = load_header()
        fields = {"variant_n": (int, ...)}
        for c in gemini_cols(header):
            fields[c] = (_py_type(c), ...)
        Variant = create_model("Variant", **fields)
        Extraction = create_model("Extraction", variants=(list[Variant], ...), rates=(list[RateRow], ...),
                                  riders=(list[Rider], ...))
        _MODELS = (header, Variant, Extraction)
    return _MODELS


# ---------------------------------------------------------------- prompt
def _type_text(col: str) -> str:
    k = col_kind(col)
    return {"int": "integer|null", "bool": "true|false|null", "str": "string|null",
            "list": "[string]|null", "enum_list": "[" + "|".join(PAYMENT_MODES) + "]|null",
            "evidence": "[evidence item]"}.get(k) or ("|".join(ENUM_COLS.get(col, ())) + "|null")


def build_prompt(pid: str, reg: dict, header: list[str]) -> str:
    lines = [RULES, f"Brochure: {pid}, company {C.COMPANY_NAMES[reg['company_code']]}, "
                    f"file {reg['filename']}, {reg.get('pages') or '?'} pages.",
             "", "Fields of each variant (name: type - note):", "- variant_n: integer - 1, 2, 3, ..."]
    for c in gemini_cols(header):
        hint = HINTS.get(c, "")
        lines.append(f"- {c}: {_type_text(c)}" + (f" - {hint}" if hint else ""))
    lines += ["", "rates[] rows: variant_n, age, term_yrs, mode (" + "|".join(PAYMENT_MODES) + "), "
              "rate_per_1000_sa (premium per 1000 BDT sum assured, as printed), page.",
              "riders[] items: variant_n (or null), name, covers, extra_premium_basis (exact wording), "
              "evidence (evidence items)."]
    return "\n".join(lines)


def schema_text(header: list[str]) -> str:
    """Plain-text schema, appended to the prompt when the structured-output schema is rejected."""
    keys = ", ".join([f'"variant_n": integer'] + [f'"{c}": {_type_text(c)}' for c in gemini_cols(header)])
    return ("Return ONLY one JSON object, no code fences, of exactly this shape. Include every key; use null "
            "when unknown.\n"
            '{"variants": [{' + keys + '}],\n'
            ' "rates": [{"variant_n": integer, "age": integer|null, "term_yrs": integer|null, '
            '"mode": string|null, "rate_per_1000_sa": number|null, "page": integer}],\n'
            ' "riders": [{"variant_n": integer|null, "name": string, "covers": string|null, '
            '"extra_premium_basis": string|null, "evidence": [evidence item]}]}\n'
            'evidence item = {"field": string, "quote": string (<= 25 words), "page": integer, '
            '"language": "en"|"bn"}')


# ---------------------------------------------------------------- small helpers
def is_null(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, (list, dict)) and not v)


def compute_null_fields(rec: dict, header: list[str]) -> list[str]:
    return [c for c in fact_cols(header) if is_null(rec.get(c))]


def to_cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def record_to_row(rec: dict, fields: list[str]) -> dict:
    return {c: to_cell(rec.get(c)) for c in fields}


def _rel(p: Path) -> str:
    try:
        return Path(p).relative_to(C.ROOT).as_posix()
    except ValueError:
        return str(p)


def _short(e: Exception, n: int = 200) -> str:
    return re.sub(r"\s+", " ", f"{type(e).__name__}: {e}")[:n]


def _norm_token(s) -> str:
    return re.sub(r"[\s\-/]+", "_", str(s).strip().lower())


_SYNONYMS = {"payment_modes": {"annual": "yearly", "annually": "yearly", "semi_annual": "half_yearly",
                               "semi_annually": "half_yearly", "halfyearly": "half_yearly"},
             "policy_type": {"moneyback": "money_back"}}


# ---------------------------------------------------------------- validation (also used by merge.py)
def validate_variant(rec: dict, header: list[str], pages: int | None = None,
                     rider_evidence: bool = False) -> tuple[list[str], list[str], list[str]]:
    """Return (problems, fields_without_evidence, evidence_warnings). Never changes rec."""
    problems, ev_warn = [], []

    def num(c):
        v = rec.get(c)
        return v if isinstance(v, int) and not isinstance(v, bool) else None

    for c in AGE_COLS:
        v = num(c)
        if v is not None and not 0 <= v <= 100:
            problems.append(f"{c}={v} outside 0-100")
    a, b = num("min_entry_age"), num("max_entry_age")
    if a is not None and b is not None and a > b:
        problems.append(f"min_entry_age {a} > max_entry_age {b}")
    t1, t2 = num("min_term_yrs"), num("max_term_yrs")
    if t1 is not None and t2 is not None and t1 > t2:
        problems.append(f"min_term_yrs {t1} > max_term_yrs {t2}")
    m = num("max_maturity_age")
    if b is not None and m is not None and not b < m:
        problems.append(f"max_entry_age {b} not < max_maturity_age {m}")
    for c, allowed in ENUM_COLS.items():
        v = rec.get(c)
        if c in header and v is not None and v not in allowed:
            problems.append(f"{c}={v!r} not in {list(allowed)}")
    pm = rec.get("payment_modes")
    if isinstance(pm, list):
        bad = [x for x in pm if x not in PAYMENT_MODES]
        if bad:
            problems.append(f"payment_modes items not allowed: {bad}")

    ev = rec.get("evidence_json")
    if ev is not None and not isinstance(ev, list):
        problems.append("evidence_json is not a list")
        ev = []
    have, cols = set(), set(header)
    for e in ev or []:
        if not isinstance(e, dict):
            ev_warn.append("evidence item is not an object")
            continue
        f = e.get("field")
        have.add(f)
        if f not in cols:
            ev_warn.append(f"evidence for unknown field {f!r}")
        q = str(e.get("quote") or "")
        if not q.strip():
            ev_warn.append(f"empty evidence quote for {f}")
        elif len(q.split()) > QUOTE_MAX_WORDS:
            ev_warn.append(f"evidence quote for {f} has {len(q.split())} words (> {QUOTE_MAX_WORDS})")
        p = e.get("page")
        if not isinstance(p, int) or isinstance(p, bool) or p < 1 or (pages and p > pages):
            ev_warn.append(f"evidence page {p!r} for {f} outside 1-{pages or '?'}")
        if e.get("language") not in ("en", "bn"):
            ev_warn.append(f"evidence language {e.get('language')!r} for {f}")

    missing = []
    for c in fact_cols(header):
        v = rec.get(c)
        if is_null(v) or (c == "is_active" and v is True) or (c == "riders" and rider_evidence):
            continue
        if c not in have:
            missing.append(c)
    return problems, missing, ev_warn


# ---------------------------------------------------------------- fallback normalisation
def _int_like(v, col, warn):
    if v is None or (isinstance(v, int) and not isinstance(v, bool)):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    t = str(v).replace(",", "").replace(" ", "")
    if re.fullmatch(r"-?\d+(\.0+)?", t):
        return int(float(t))
    warn.append(f"{col}={v!r} is not a whole number: set to null")
    return None


def _bool_like(v, col, warn):
    if v is None or isinstance(v, bool):
        return v
    t = str(v).strip().lower()
    if t in ("true", "yes"):
        return True
    if t in ("false", "no"):
        return False
    warn.append(f"{col}={v!r} is not true/false: set to null")
    return None


def _evidence_list(items, warn):
    out = []
    for e in items or []:
        if not isinstance(e, dict):
            warn.append("dropped an evidence item that is not an object")
            continue
        e = dict(e)
        e.setdefault("field", "")
        e["quote"] = "" if e.get("quote") is None else str(e["quote"])
        e["language"] = str(e.get("language") or "").strip().lower()
        if e["language"] not in ("en", "bn"):
            warn.append(f"dropped evidence for {e['field']}: language {e['language']!r}")
            continue
        p = _int_like(e.get("page"), "evidence page", warn)
        if p is None:
            warn.append(f"dropped evidence for {e['field']}: no page")
            continue
        e["page"] = p
        out.append(e)
    return out


def normalize_raw(obj, header: list[str]) -> tuple[dict, list[list[str]]]:
    """Make a schema-less answer validate: fill missing keys with null, coerce obvious types, null bad enums.
    Returns (obj, warnings per variant in order)."""
    if isinstance(obj, list):
        obj = {"variants": obj}
    if not isinstance(obj, dict):
        raise ExtractError(f"Gemini returned {type(obj).__name__}, expected a JSON object")
    for k in ("variants", "rates", "riders"):
        if not isinstance(obj.get(k), list):
            obj[k] = []
    pre = []
    for v in obj["variants"]:
        w = []
        pre.append(w)
        if not isinstance(v, dict):
            raise ExtractError("a variant is not a JSON object")
        v["variant_n"] = _int_like(v.get("variant_n"), "variant_n", w)
        for c in gemini_cols(header):
            k, val = col_kind(c), v.get(c)
            if k == "int":
                v[c] = _int_like(val, c, w)
            elif k == "bool":
                v[c] = _bool_like(val, c, w)
            elif k == "enum":
                if val is not None:
                    t = _SYNONYMS.get(c, {}).get(_norm_token(val), _norm_token(val))
                    if t not in ENUM_COLS[c]:
                        w.append(f"{c}={val!r} not in {list(ENUM_COLS[c])}: set to null")
                        t = None
                    val = t
                v[c] = val
            elif k == "enum_list":
                if isinstance(val, str):
                    val = [val]
                if isinstance(val, list):
                    keep = []
                    for x in val:
                        t = _SYNONYMS["payment_modes"].get(_norm_token(x), _norm_token(x))
                        if t in PAYMENT_MODES:
                            keep.append(t)
                        else:
                            w.append(f"payment_modes item {x!r} dropped (not in {list(PAYMENT_MODES)})")
                    val = keep or None
                v[c] = val
            elif k == "evidence":
                v[c] = _evidence_list(val, w)
            elif k == "list":
                if isinstance(val, str):
                    val = [val]
                v[c] = [str(x) for x in val] if isinstance(val, list) else None
            else:
                v[c] = None if val is None else str(val)
    for r in obj["rates"]:
        if isinstance(r, dict):
            for k in ("variant_n", "age", "term_yrs", "mode", "rate_per_1000_sa", "page"):
                r.setdefault(k, None)
            if r["variant_n"] is None:
                r["variant_n"] = 1 if len(obj["variants"]) == 1 else None
    obj["rates"] = [r for r in obj["rates"] if isinstance(r, dict)]
    for r in obj["riders"]:
        if isinstance(r, dict):
            for k in ("variant_n", "name", "covers", "extra_premium_basis"):
                r.setdefault(k, None)
            r["evidence"] = _evidence_list(r.get("evidence"), [])
    obj["riders"] = [r for r in obj["riders"] if isinstance(r, dict)]
    return obj, pre


# ---------------------------------------------------------------- Gemini call with schema fallback
_SCHEMA_REJECTED = False


def extract_models() -> list[str]:
    """[GEMINI_MODEL_EXTRACT, optional GEMINI_MODEL_EXTRACT_FALLBACK] from config."""
    ms = [C.GEMINI_MODEL_EXTRACT]
    fb = str(getattr(C, "GEMINI_MODEL_EXTRACT_FALLBACK", "") or "").strip()
    if fb and fb not in ms and not fb.startswith("PASTE_"):
        ms.append(fb)
    return ms


def call_gemini(prompt: str, pdf: Path, header: list[str], Extraction):
    """Return (extraction, 'schema' | 'fallback', per-variant warnings, model used).
    If a model is still overloaded (5xx / timeout after all retries) or out of daily quota, the next model in
    extract_models() is tried. CallCapReached always stops the run."""
    ms = extract_models()
    for i, model in enumerate(ms):
        last = i == len(ms) - 1
        try:
            ext, mode, pre = _call_model(prompt, pdf, header, Extraction, model)
            return ext, mode, pre, model
        except llm.CallCapReached:
            raise
        except llm.QuotaExhausted as e:
            if last:
                raise
            print(f"[phase1]   {model}: quota exhausted ({_short(e, 100)}); trying {ms[i + 1]}")
        except llm.LLMError as e:
            if last or not (isinstance(e, llm.LLMTimeout) or "retries" in str(e)):
                raise
            print(f"[phase1]   {model} still unavailable after retries; trying {ms[i + 1]}")


def _call_model(prompt: str, pdf: Path, header: list[str], Extraction, model: str):
    """One model: structured schema first, text-schema fallback if the schema is rejected."""
    global _SCHEMA_REJECTED
    fb_prompt = prompt + "\n\n" + schema_text(header)
    use_schema = not _SCHEMA_REJECTED
    if use_schema and not llm.is_cached_json(prompt, Extraction, pdf, model) \
            and llm.is_cached_json(fb_prompt, None, pdf, model):
        use_schema = False  # an earlier run already fell back for this PDF: reuse that cached answer
    if use_schema:
        try:
            return llm.gemini_json(prompt, schema=Extraction, pdf_path=pdf, model=model), "schema", []
        except (llm.StopRun, llm.LLMTimeout):
            raise
        except llm.LLMJSONError as e:
            print(f"[phase1]   structured answer invalid ({_short(e, 120)}); text-schema fallback")
        except llm.LLMError as e:
            if "retries" in str(e):
                raise  # server overload (5xx) or network after all retries: not a schema problem
            _SCHEMA_REJECTED = True
            print(f"[phase1]   response schema rejected ({_short(e, 160)}); "
                  f"text-schema fallback for the rest of this run")
    raw = llm.gemini_json(fb_prompt, schema=None, pdf_path=pdf, model=model)
    raw, pre = normalize_raw(raw, header)
    try:
        ext = Extraction.model_validate(raw).model_dump(mode="json")
    except ValidationError as e:
        raise ExtractError(f"fallback answer failed local validation: {_short(e, 400)}") from None
    return ext, "fallback", pre


# ---------------------------------------------------------------- one brochure
def scan_check(pdf: Path) -> tuple[bool, float | None]:
    """(scanned?, text chars per page) via pypdf."""
    try:
        from pypdf import PdfReader
        r = PdfReader(str(pdf))
        if r.is_encrypted:
            r.decrypt("")
        n = len(r.pages) or 1
        chars = sum(len((p.extract_text() or "").strip()) for p in r.pages)
        cpp = chars / n
        return cpp < SCANNED_CHARS_PER_PAGE, cpp
    except Exception as e:
        print(f"[phase1]   pypdf could not read text of {pdf.name} ({type(e).__name__}): flagged as scanned")
        return True, None


def _join_notes(gem_note, checks: list[str]) -> str | None:
    parts = [str(gem_note).strip()] if not is_null(gem_note) else []
    if checks:
        parts.append("CHECK: " + "; ".join(checks))
    return " | ".join(parts) or None


def build_records(pid: str, reg: dict, ext: dict, header: list[str], pages: int | None, scanned: bool,
                  cpp: float | None, mode: str, pre: list[list[str]], model: str):
    variants = list(ext.get("variants") or [])
    if not variants:
        raise ExtractError("Gemini returned no variants")
    brochure_checks = []
    ns = [v.get("variant_n") for v in variants]
    renum = {}
    if len(set(ns)) != len(ns) or any(not isinstance(n, int) or n < 1 for n in ns):
        brochure_checks.append(f"variant_n {ns} not unique positive integers: renumbered 1..{len(ns)} in order")
        for i, v in enumerate(variants, 1):
            renum.setdefault(v.get("variant_n"), i)
            v["variant_n"] = i
    valid = {v["variant_n"] for v in variants}

    def new_n(n):
        return renum.get(n, n) if renum else n

    rates = []
    for r in ext.get("rates") or []:
        n = new_n(r.get("variant_n"))
        if n not in valid:
            brochure_checks.append(f"rate row (page {r.get('page')}) has unknown variant_n {r.get('variant_n')}")
        if r.get("mode") is not None and r["mode"] not in PAYMENT_MODES:
            brochure_checks.append(f"rate row (page {r.get('page')}) mode {r['mode']!r} not in {list(PAYMENT_MODES)}")
        rates.append({"variant_id": f"{pid}-V{n}" if n in valid else None, "policy_id": pid,
                      **{k: r.get(k) for k in ("age", "term_yrs", "mode", "rate_per_1000_sa", "page")},
                      "variant_n": n})
    riders, rider_ev = [], set()
    for r in ext.get("riders") or []:
        n = r.get("variant_n")
        n = new_n(n) if n is not None else None
        if n is not None and n not in valid:
            brochure_checks.append(f"rider {r.get('name')!r} has unknown variant_n {r.get('variant_n')}")
            n = None
        if r.get("evidence"):
            rider_ev.add(n)
        riders.append({"variant_id": f"{pid}-V{n}" if n is not None else None, "policy_id": pid,
                       "variant_n": n, "name": r.get("name"), "covers": r.get("covers"),
                       "extra_premium_basis": r.get("extra_premium_basis"), "evidence": r.get("evidence") or []})

    now, recs = C.now_iso(), []
    for i, v in enumerate(variants):
        n = v["variant_n"]
        rec = {c: (None if c in CODE_COLS else v.get(c)) for c in header}
        rec.update(variant_id=f"{pid}-V{n}", policy_id=pid, company_code=reg["company_code"],
                   company_name=C.COMPANY_NAMES[reg["company_code"]], source_file=reg["rel_path"],
                   source_sha256=reg["sha256"], verification_status="draft", reviewer=None, reviewed_at=None)
        if "is_active" in rec and rec["is_active"] is None:
            rec["is_active"] = True
        if "evidence_json" in rec and rec["evidence_json"] is None:
            rec["evidence_json"] = []
        checks = list(pre[i]) if i < len(pre) else []
        checks += brochure_checks
        if scanned:
            checks.append(f"scanned PDF? {cpp:.0f} text chars/page via pypdf" if cpp is not None
                          else "scanned PDF? pypdf could not read text")
        problems, missing, ev_warn = validate_variant(rec, header, pages, (n in rider_ev) or (None in rider_ev))
        checks += problems + ev_warn + ([f"no evidence for: {', '.join(missing)}"] if missing else [])
        if "extraction_notes" in rec:
            rec["extraction_notes"] = _join_notes(rec["extraction_notes"], checks)
        rec["null_fields"] = compute_null_fields(rec, header)
        rec.update({"_n_variants": len(variants), "_scanned": scanned,
                    "_chars_per_page": None if cpp is None else round(cpp, 1), "_llm_mode": mode,
                    "_model": model, "_extracted_at": now, "_checks": checks,
                    "_problems": problems})
        recs.append(rec)
    return recs, rates, riders


def append_jsonl(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with open(path, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())


def extract_id(pid: str, reg: dict, header: list[str], Extraction, wdir: Path) -> list[dict]:
    pdf = C.ROOT / reg["rel_path"]
    if not pdf.exists():
        raise ExtractError(f"PDF not found: {reg['rel_path']}")
    if llm.sha256_file(pdf) != reg["sha256"]:
        raise ExtractError(f"{reg['rel_path']} sha256 differs from policy_registry.csv: WORKER "
                           f"{C.INTEGRATOR} reruns `python run.py registry` first")
    pages = int(reg["pages"]) if str(reg.get("pages", "")).strip().isdigit() else None
    scanned, cpp = scan_check(pdf)
    if scanned:
        print(f"[phase1]   SCANNED? {pid}: {'?' if cpp is None else f'{cpp:.0f}'} chars/page; sending PDF anyway")
    ext, mode, pre, model = call_gemini(build_prompt(pid, reg, header), pdf, header, Extraction)
    recs, rates, riders = build_records(pid, reg, ext, header, pages, scanned, cpp, mode, pre, model)
    append_jsonl(wdir / RATES_JSONL, rates)
    append_jsonl(wdir / RIDERS_JSONL, riders)
    append_jsonl(wdir / EXTRACT_JSONL, recs)          # variants last: they mark the id complete
    n_chk = sum(1 for r in recs if r["_checks"])
    print(f"[phase1]   {pid}: {len(recs)} variant(s), {len(rates)} rate rows, {len(riders)} riders, "
          f"{n_chk} with CHECK [{mode}, {model}]")
    return recs


# ---------------------------------------------------------------- worker folder (also used by merge.py)
def read_jsonl(path: Path) -> tuple[list[dict], int]:
    rows, bad = [], 0
    if not Path(path).exists():
        return rows, bad
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    rows.append(obj)
                else:
                    bad += 1
            except ValueError:
                bad += 1
    return rows, bad


def load_worker(wdir: Path, repair: bool = False) -> dict:
    """Complete variants/rates/riders of one worker folder. repair=True (own folder only) rewrites the three
    JSONL files without the lines of unfinished ids."""
    wdir = Path(wdir)
    ext, b1 = read_jsonl(wdir / EXTRACT_JSONL)
    rates, b2 = read_jsonl(wdir / RATES_JSONL)
    riders, b3 = read_jsonl(wdir / RIDERS_JSONL)
    by_id: dict[str, list[dict]] = {}
    for r in ext:
        by_id.setdefault(str(r.get("policy_id")), []).append(r)
    complete, incomplete = set(), set()
    for pid, rows in by_id.items():
        ns = {r.get("_n_variants") for r in rows}
        vids = {r.get("variant_id") for r in rows}
        n = next(iter(ns)) if len(ns) == 1 else None
        (complete if isinstance(n, int) and len(rows) == len(vids) == n else incomplete).add(pid)
    orphans = ({str(r.get("policy_id")) for r in rates + riders} - complete) - incomplete
    if repair and (incomplete or orphans or b1 or b2 or b3):
        for name, rows in ((EXTRACT_JSONL, ext), (RATES_JSONL, rates), (RIDERS_JSONL, riders)):
            keep = [r for r in rows if str(r.get("policy_id")) in complete]
            if (wdir / name).exists():
                C.atomic_write_text(wdir / name, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in keep))
        print(f"[phase1] resume: removed unfinished lines for {sorted(incomplete | orphans)} "
              f"and {b1 + b2 + b3} unreadable lines; they will be redone (cached answers cost no call)")
    done = None
    if (wdir / DONE_JSON).exists():
        try:
            done = json.loads((wdir / DONE_JSON).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            done = {"_unreadable": True}
    mt = [p.stat().st_mtime for p in wdir.iterdir() if p.is_file()] if wdir.exists() else []
    return {"variants": [r for r in ext if str(r.get("policy_id")) in complete],
            "rates": [r for r in rates if str(r.get("policy_id")) in complete],
            "riders": [r for r in riders if str(r.get("policy_id")) in complete],
            "complete_ids": sorted(complete), "incomplete_ids": sorted(incomplete | orphans),
            "bad_lines": b1 + b2 + b3, "done": done,
            "mtime": datetime.fromtimestamp(max(mt), timezone.utc).replace(microsecond=0).isoformat() if mt else None}


# ---------------------------------------------------------------- main
def flush_drive() -> None:
    try:
        from google.colab import drive
        drive.flush_and_unmount()
        print("[phase1] Drive flushed and unmounted: remount it before the next command")
    except Exception as e:
        print(f"[phase1] Drive flush skipped ({_short(e, 120)}); run drive.flush_and_unmount() in a cell")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="run.py phase1")
    ap.add_argument("--flush", action="store_true", help="flush + unmount Google Drive at the end")
    args = ap.parse_args(argv if argv is not None else [])
    return run(flush=args.flush)


def run(flush: bool = False) -> int:
    t_run = time.monotonic()
    W, wdir = C.WORKER, C.MY_WORKER_DIR
    names = getattr(C, "COMPANY_NAMES", None)
    if not isinstance(names, dict) or set(C.COMPANY_CODES.values()) - set(names):
        print("config.COMPANY_NAMES is missing or incomplete: add it to config.py section 4 "
              "(see the Phase 1 notes), e.g. COMPANY_NAMES = {\"MET\": \"...\", \"NLI\": \"...\", \"FAR\": \"...\"}")
        return 78
    if not C.models_configured():
        print("model IDs not set in config.py (GEMINI_MODEL_EXTRACT / GEMINI_MODEL_FAST)")
        return 78
    if not C.has_gemini_key():
        print("GEMINI_API_KEY is not set: run the bootstrap cell")
        return 78
    wdir.mkdir(parents=True, exist_ok=True)
    header, _Variant, Extraction = models()
    if untyped_cols(header):
        print(f"[phase1] WARNING columns with no type rule, treated as text: {untyped_cols(header)}")
    registry = {r["policy_id"]: r for r in C.read_csv(C.POLICY_REGISTRY_CSV)}
    ids = C.my_policy_ids()
    unknown = [i for i in ids if i not in registry]
    if unknown:
        print(f"assignments.csv ids not in policy_registry.csv: {unknown}")
        return 1
    state = load_worker(wdir, repair=True)
    todo = [i for i in ids if i not in state["complete_ids"]]
    print(f"[phase1] WORKER {W} profile {C.PROFILE}: {len(ids)} ids {ids}; done {len(ids) - len(todo)}; "
          f"to do {todo}")

    timings, failed, modes, stopped = {}, {}, {}, None
    for pid in todo:
        reg = registry[pid]
        print(f"[phase1] {pid} ({reg.get('pages')} pages, {reg['rel_path']})")
        t0 = time.monotonic()
        try:
            recs = extract_id(pid, reg, header, Extraction, wdir)
            modes[pid] = recs[0]["_llm_mode"]
        except llm.StopRun as e:
            stopped = str(e)
            print(f"[phase1] CLEAN STOP at {pid}: {e}")
            break
        except (ExtractError, llm.LLMError, ValidationError, OSError, ValueError) as e:
            failed[pid] = _short(e, 300)
            print(f"[phase1]   FAILED {pid}: {failed[pid]}")
        timings[pid] = round(time.monotonic() - t0, 1)

    # ---- real counts from disk
    state = load_worker(wdir)
    done_ids = [i for i in ids if i in state["complete_ids"]]
    left = [i for i in ids if i not in done_ids]
    mine = [r for r in state["variants"] if r["policy_id"] in ids]
    rates = [r for r in state["rates"] if r["policy_id"] in ids]
    riders = [r for r in state["riders"] if r["policy_id"] in ids]
    per_id = {i: sum(1 for r in mine if r["policy_id"] == i) for i in done_ids}
    warnings = {r["variant_id"]: r.get("_checks") or [] for r in mine if r.get("_checks")}
    no_ev = [r["variant_id"] for r in mine if any(c.startswith("no evidence for") for c in r.get("_checks") or [])]
    scanned = sorted({r["policy_id"] for r in mine if r.get("_scanned")})
    fallback = sorted({r["policy_id"] for r in mine if r.get("_llm_mode") == "fallback"})
    psrc = dict(Counter(r.get("premium_source") or "null" for r in mine))
    high = [r["variant_id"] for r in mine if any(is_null(r.get(c)) for c in MANDATORY_COLS)]
    all_done = not left and stopped is None
    if stopped:
        print(f"[phase1] ids left for a rerun: {left}")

    written = [f"{_rel(wdir / n)} ({sum(1 for _ in open(wdir / n, encoding='utf-8'))} lines)"
               for n in (EXTRACT_JSONL, RATES_JSONL, RIDERS_JSONL) if (wdir / n).exists()]
    if all_done and C.PROFILE == "final":
        C.atomic_write_json(wdir / RUN_LOG_JSON, {
            "worker": W, "profile": C.PROFILE, "ids": ids, "variants_per_id": per_id, "warnings": warnings,
            "failed": failed, "llm_modes": modes, "scanned_ids": scanned, "llm_stats": llm.stats(),
            "timings_s": {"per_id": timings, "total": round(time.monotonic() - t_run, 1)},
            "finished_at": C.now_iso()})
        C.atomic_write_json(wdir / DONE_JSON, {"worker": W, "ids": ids, "variant_count": len(mine),
                                               "finished_at": C.now_iso()})
        written += [_rel(wdir / RUN_LOG_JSON), _rel(wdir / DONE_JSON)]
        print(f"[phase1] DONE.json written for WORKER {W}")
    elif C.PROFILE == "final" and (wdir / DONE_JSON).exists():
        (wdir / DONE_JSON).unlink()
        print(f"[phase1] removed stale DONE.json (ids not finished: {left})")
    if flush:
        flush_drive()

    status = "PASS" if all_done and not failed else ("PARTIAL" if done_ids else "FAILED")
    s = llm.stats()
    info = {
        "Status": f"{status} (profile {C.PROFILE}{', DONE.json written' if all_done and C.PROFILE == 'final' else ''})",
        "Schema version": f"{SCHEMA_VERSION} ({len(header)} columns from {_rel(C.SCHEMA_HEADER_CSV)}; "
                          f"{len(gemini_cols(header))} filled by Gemini)",
        "Files written": written or ["(none)"],
        "Functions exposed": ["phase1_extract.main(argv) / run(flush)",
                              "phase1_extract.load_header(), models() -> (header, Variant, Extraction)",
                              "phase1_extract.validate_variant(rec, header, pages, rider_evidence)",
                              "phase1_extract.load_worker(dir) -> variants, rates, riders, complete_ids, done"],
        "Counts": {"assigned ids": len(ids), "ids done": f"{len(done_ids)}/{len(ids)}",
                   "variants": len(mine), "variants per id": per_id, "rate rows": len(rates),
                   "riders": len(riders), "premium_source": psrc,
                   "variants with CHECK warnings": len(warnings), "variants missing evidence": len(no_ev),
                   "variants with a null mandatory field": len(high), "scanned PDFs": scanned or "none",
                   "text-schema fallback ids": fallback or "none", "failed this run": failed or "none",
                   "api calls this run": s.get("calls", 0), "cache hits this run": s.get("cache_hits", 0)},
        "Model IDs": {"extract (in order)": extract_models(),
                      "used per id": {i: next(r["_model"] for r in mine if r["policy_id"] == i) for i in done_ids}},
        "Tests": [f"header: {len(header)} columns, all {len(CODE_COLS)} code columns present: PASS",
                  f"extract.jsonl integrity: {len(state['complete_ids'])} complete ids, "
                  f"{len(state['incomplete_ids'])} unfinished, {state['bad_lines']} unreadable lines",
                  f"range/enum checks: {sum(1 for r in mine if r.get('_problems'))} variants flagged "
                  f"(kept, see extraction_notes)",
                  f"evidence check: {len(no_ev)} variants have non-null fields without evidence"],
        "Known unknowns": ([f"ids left: {left}"] if left else []) +
                          [f"failed {k}: {v}" for k, v in failed.items()] +
                          ([f"scanned PDFs (check against the page images): {scanned}"] if scanned else []) +
                          ([f"stopped: {stopped}"] if stopped else []) +
                          ["plan_category, profit_bonus, accidental_benefit have no definition in the spec: "
                           "values are Gemini's reading of the brochure"],
        "Next phase must not assume": ["any row is verified (all are verification_status=draft)",
                                       "a rider with empty variant_id belongs to one variant (it covers the whole brochure)",
                                       "premium data is complete (see premium_source counts)"],
    }
    llm.print_stats()
    handoff.write_handoff(1, info, worker=W)
    return 2 if stopped else (0 if status == "PASS" else 1)


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
