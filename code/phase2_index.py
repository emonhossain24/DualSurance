"""DualSurance - Phase 2 - phase2_index.py

One grounded 11-heading summary and one BGE-M3 vector per policy_id (all variants of a brochure together).

  python run.py phase2                       my assigned ids (first DEV_N in dev profile); resume-safe
  python run.py phase2 --ids MET-01,FAR-02   subset of my ids
  python run.py phase2 --force               redo even if outputs are valid
  python run.py phase2 --no-embed            summaries + grounding only (no embeddings.npz, no DONE.json)

Writes ONLY to workers/member_<WORKER>/phase2/ (the Phase 1 DONE.json is never touched):
  summaries/<policy_id>.txt   grounding/<policy_id>.json   embeddings.npz   run_log.json   DONE.json
Helpers used by merge.build_bundle and later phases: load_embedder, embed_texts, load_summary,
validate_summary, template_headings, parse_summary, split_sentences, check_vectors, load_npz.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import traceback
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, Field, create_model

import config as C
import handoff
import llm
import merge
import phase1_extract as P

PHASE2 = "phase2"
NOT_STATED = C.SUMMARY_NOT_STATED
GOOD_STATUSES = ("pass", "pass_after_regen")
PREMIUM_RANK = {"rate_table": 3, "stated_minimum": 2, "example_only": 1, "none": 0}
# master columns left out of the facts block (bookkeeping, evidence quotes, reviewer notes)
FACTS_SKIP = ("evidence_json", "extraction_notes", "source_file", "source_sha256", "null_fields",
              "verification_status", "reviewer", "reviewed_at")
# heading styles tried in order when C.SUMMARY_HEADING_REGEX is None; the first that finds exactly 11 wins
HEADING_STYLES = (
    ("markdown '## Heading'", r"^#{1,6}\s+\S.*$"),
    ("numbered '1. Heading'", r"^\d{1,2}\s*[.)]\s+\S.*$"),
    ("bold '**Heading**'", r"^\*\*[^*]+\*\*:?$"),
    ("ALL CAPS line", r"^[A-Z][A-Z0-9 &/(),'\-]{2,}:?$"),
    ("'Heading:' line", r"^[A-Z][^.!?]{1,60}:$"),
)

_EMBEDDER: Any = None
_EMBED_REVISION: str | None = None
_TEMPLATE: dict | None = None
_SCHEMA: type[BaseModel] | None = None
FALLBACKS: list[str] = []  # every fallback taken in this process: printed, written to run_log and handoff


# ---------------------------------------------------------------------------- small helpers
def note_fallback(msg: str) -> None:
    """Print and record a fallback (no silent fallbacks)."""
    print(f"[phase2] FALLBACK: {msg}")
    if msg not in FALLBACKS:
        FALLBACKS.append(msg)


def sha256_text(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def jsonable(v: Any) -> Any:
    """Typed value -> JSON-safe value."""
    if isinstance(v, BaseModel):
        return jsonable(v.model_dump(mode="json"))
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [jsonable(x) for x in v]
    if isinstance(v, np.generic):
        return v.item()
    return v


def stats_delta(before: dict, after: dict) -> dict:
    return {k: v - before.get(k, 0) for k, v in after.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool) and k != "call_cap"}


def _rel(p: Path) -> str:
    return P._rel(Path(p))


# ---------------------------------------------------------------------------- paths
def phase2_dir(worker_dir: Path | None = None) -> Path:
    return Path(worker_dir or C.MY_WORKER_DIR) / PHASE2


def summary_path(pid: str, worker_dir: Path | None = None) -> Path:
    return phase2_dir(worker_dir) / "summaries" / f"{pid}.txt"


def grounding_path(pid: str, worker_dir: Path | None = None) -> Path:
    return phase2_dir(worker_dir) / "grounding" / f"{pid}.json"


def owner_summary_path(pid: str) -> Path:
    """The one workers/member_*/phase2/summaries/<pid>.txt; raise if none or several."""
    hits = [summary_path(pid, d) for d in C.WORKER_DIRS.values() if summary_path(pid, d).exists()]
    if not hits:
        raise FileNotFoundError(f"{pid}: no Phase 2 summary in any worker folder")
    if len(hits) > 1:
        raise RuntimeError(f"{pid}: summary exists in several worker folders: {[_rel(h) for h in hits]}")
    return hits[0]


def load_summary(policy_id: str) -> str:
    """Summary text: bundle/summaries if present, else the owner's worker folder."""
    b = C.BUNDLE_DIR / "summaries" / f"{policy_id}.txt"
    if b.exists():
        return b.read_text(encoding="utf-8")
    return owner_summary_path(policy_id).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------- template
def template_path() -> Path:
    """C.SUMMARY_TEMPLATE_MD if it exists, else TEMPLATES_DIR/summary_template.txt, else raise."""
    md = Path(C.SUMMARY_TEMPLATE_MD)
    if md.exists():
        return md
    txt = C.TEMPLATES_DIR / "summary_template.txt"
    if txt.exists():
        note_fallback(f"summary template: {_rel(md)} not found, using {_rel(txt)}")
        return txt
    raise FileNotFoundError(f"no summary template: neither {_rel(md)} nor {_rel(txt)} exists")


def _sections(lines: list[str], rx: re.Pattern) -> list[tuple[str, list[str]]]:
    secs: list[tuple[str, list[str]]] = []
    for s in lines:
        if rx.match(s):
            secs.append((s, []))
        elif secs and s:
            secs[-1][1].append(s)
    return secs


def template() -> dict:
    """{'path', 'style', 'regex', 'sections': [(heading line exactly as in the file, guidance)]}.
    Headings are parsed from the file, never retyped in code."""
    global _TEMPLATE
    if _TEMPLATE is None:
        path = template_path()
        lines = [ln.strip() for ln in path.read_text(encoding="utf-8-sig").splitlines()]
        styles = ([("config SUMMARY_HEADING_REGEX", C.SUMMARY_HEADING_REGEX)] if C.SUMMARY_HEADING_REGEX
                  else list(HEADING_STYLES))
        tried = []
        for name, pat in styles:
            rx = re.compile(pat)
            secs = _sections(lines, rx)
            tried.append(f"{name}: {len(secs)}")
            if len(secs) == C.SUMMARY_N_HEADINGS:
                if not C.SUMMARY_HEADING_REGEX:
                    print(f"[phase2] template {_rel(path)}: headings detected as {name} "
                          f"(set C.SUMMARY_HEADING_REGEX to pin it)")
                _TEMPLATE = {"path": path, "style": name, "regex": rx,
                             "sections": [(h, " ".join(g)) for h, g in secs]}
                break
        else:
            raise ValueError(f"{_rel(path)}: no heading style gives exactly {C.SUMMARY_N_HEADINGS} headings "
                             f"({'; '.join(tried)}). Set C.SUMMARY_HEADING_REGEX in config.py.")
    return _TEMPLATE


def template_headings() -> list[str]:
    return [h for h, _ in template()["sections"]]


def summary_schema() -> type[BaseModel]:
    """Exactly one required str field per heading (h01..h11), in template order."""
    global _SCHEMA
    if _SCHEMA is None:
        fields = {}
        for i, (h, guide) in enumerate(template()["sections"], 1):
            desc = f"Body text for the heading '{h}'." + (f" Template guidance: {guide}" if guide else "")
            fields[f"h{i:02d}"] = (str, Field(..., description=desc))
        _SCHEMA = create_model("SummarySchema", **fields)
    return _SCHEMA


class UnsupportedSentence(BaseModel):
    heading: str
    sentence_no: int
    sentence: str
    reason: str


class GroundingSchema(BaseModel):
    unsupported: list[UnsupportedSentence]


# ---------------------------------------------------------------------------- sentences + validation
# abbreviations whose "." does not end a sentence; matched as whole words only ("years." is NOT "rs.")
_ABBREV_RX = re.compile(r"(?<![A-Za-z])(?:Rs|Tk|e\.g|i\.e|approx|Approx|etc|No|vs|Mr|Mrs|Ms|Dr|Ltd|Co|Inc|p\.a|yrs|yr|"
                        r"max|min|Sec|Govt|BDT)\.")
_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])|(?<=[.!?][\"')\]])\s+(?=[\"'(\[]?[A-Z0-9])")


def split_sentences(text: str) -> list[str]:
    """Simple sentence splitter, safe for Rs., e.g., approx. and decimals."""
    t = " ".join(text.split())
    if not t:
        return []
    t = _ABBREV_RX.sub(lambda m: m.group(0).replace(".", "\x00"), t)
    return [p.replace("\x00", ".").strip() for p in _SPLIT.split(t) if p.strip()]


def parse_summary(text: str, headings: list[str]) -> tuple[list[tuple[str, str]], str]:
    """-> ([(heading, body)], text before the first heading). A heading is a template heading line or any
    line in the template's heading style."""
    rx, hs = template()["regex"], set(headings)
    secs: list[tuple[str, list[str]]] = []
    pre: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if s in hs or rx.match(s):
            secs.append((s, []))
        elif s:
            (secs[-1][1] if secs else pre).append(s)
    return [(h, " ".join(b)) for h, b in secs], " ".join(pre)


def validate_summary(text: str, headings: list[str]) -> list[str]:
    """Problems with a rendered summary; empty list = valid."""
    problems: list[str] = []
    secs, pre = parse_summary(text, headings)
    if pre:
        problems.append(f"text before the first heading: {pre[:80]!r}")
    found = [h for h, _ in secs]
    if found != list(headings):
        extra = [h for h in found if h not in headings]
        missing = [h for h in headings if h not in found]
        if extra:
            problems.append(f"extra headings: {extra}")
        if missing:
            problems.append(f"missing headings: {missing}")
        if not extra and not missing:
            problems.append(f"headings out of order or repeated: {found}")
    if "{" in text or "```" in text:
        problems.append("JSON/code leftovers ('{' or '```') in the text")
    for h, body in secs:
        if not body.strip():
            problems.append(f"'{h}': empty body")
            continue
        n = len(split_sentences(body))
        if not 1 <= n <= 4:
            problems.append(f"'{h}': {n} sentences (must be 1-4)")
        if re.match(r"^\s*([-*•#]|\d+[.)]\s)", body) or "**" in body:
            problems.append(f"'{h}': bullet points or markdown")
    return problems


def render_summary(fields: dict, headings: list[str]) -> str:
    """Exact template headings + model bodies (whitespace collapsed), one blank line between sections."""
    blocks = []
    for i, h in enumerate(headings, 1):
        body = " ".join(str(fields.get(f"h{i:02d}", "") or "").split())
        blocks.append(f"{h}\n{body}")
    return "\n\n".join(blocks) + "\n"


# ---------------------------------------------------------------------------- master, registry, facts
def load_master() -> tuple[list[str], list[dict[str, str]]]:
    """master/policies_master.csv; its columns must equal the schema header."""
    header = P.load_header()
    rows = C.read_csv(C.POLICIES_MASTER_CSV)
    cols = list(rows[0].keys()) if rows else []
    if cols != header:
        raise ValueError(f"{_rel(C.POLICIES_MASTER_CSV)} columns differ from the schema header "
                         f"(missing {[c for c in header if c not in cols]}, extra {[c for c in cols if c not in header]})")
    return header, rows


def verified_rows(pid: str, rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """All verified variant rows of a policy, sorted by variant number. Raise if none."""
    sel = [r for r in rows if r.get("policy_id") == pid]
    if not sel:
        raise LookupError(f"{pid}: no rows in {_rel(C.POLICIES_MASTER_CSV)}")
    ver = [r for r in sel if (r.get("verification_status") or "").strip().lower() == "verified"]
    if not ver:
        raise LookupError(f"{pid}: no verification_status=verified row "
                          f"(statuses {sorted({r.get('verification_status') for r in sel})})")
    return sorted(ver, key=lambda r: (int(re.sub(r"\D", "", r["variant_id"].rsplit("-V", 1)[-1]) or 0), r["variant_id"]))


def typed_row(row: dict[str, str], header: list[str]) -> dict[str, Any]:
    """Sheets text -> typed values via merge.parse_cell (empty / [] -> None, never 0)."""
    out = {}
    for c in header:
        v = merge.parse_cell(c, row.get(c) or "")
        out[c] = None if P.is_null(v) else v
    return out


def read_optional_csv(path: Path, label: str) -> list[dict[str, str]]:
    if path.exists():
        return C.read_csv(path)
    note_fallback(f"{label}: {_rel(path)} not found, treated as empty")
    return []


def rider_facts(pid: str, riders: list[dict[str, str]]) -> list[dict]:
    """Riders of a policy: name, covers, extra_premium_basis. Empty variant_id = whole brochure."""
    out = []
    for r in riders:
        if r.get("policy_id") != pid:
            continue
        d = {"name": (r.get("name") or "").strip()}
        for k in ("covers", "extra_premium_basis"):
            if (r.get(k) or "").strip():
                d[k] = r[k].strip()
        d["applies_to"] = (r.get("variant_id") or "").strip() or "whole brochure"
        out.append(d)
    return sorted(out, key=lambda d: (d["applies_to"], d["name"]))


def _num(x: float) -> int | float:
    return int(x) if float(x).is_integer() else round(float(x), 2)


def rate_facts(pid: str, rates: list[dict[str, str]]) -> dict | None:
    """Compact summary of master/rates.csv for a policy (never the whole table)."""
    sel = [r for r in rates if r.get("policy_id") == pid]
    if not sel:
        return None

    def nums(rows, col):
        out = []
        for r in rows:
            try:
                out.append(float((r.get(col) or "").replace(",", "")))
            except ValueError:
                pass
        return out

    by_mode = {}
    for mode in sorted({(r.get("mode") or "").strip() or "unspecified" for r in sel}):
        rs = [r for r in sel if ((r.get("mode") or "").strip() or "unspecified") == mode]
        v = nums(rs, "rate_per_1000_sa")
        if v:
            by_mode[mode] = {"min": _num(min(v)), "max": _num(max(v))}
    ages, terms = nums(sel, "age"), sorted({_num(t) for t in nums(sel, "term_yrs")})
    return {
        "n_rows": len(sel),
        "variant_ids": sorted({(r.get("variant_id") or "").strip() or "whole brochure" for r in sel}),
        "age_range": [_num(min(ages)), _num(max(ages))] if ages else None,
        "terms_yrs": terms or None,
        "rate_per_1000_bdt_sum_assured_by_mode": by_mode,
        "unit_note": "Rates are BDT per 1,000 BDT sum assured, NOT premiums. Never state them as a premium amount.",
    }


def build_facts(pid: str, header: list[str], master_rows: list[dict], riders: list[dict], rates: list[dict]) -> dict:
    """Compact facts block with a fixed key order (stable prompt -> stable llm cache key)."""
    keep = [c for c in header if c not in FACTS_SKIP]
    facts_cols = set(P.fact_cols(header))
    variants, sources = [], set()
    for r in verified_rows(pid, master_rows):
        t = typed_row(r, header)
        if t.get("premium_source"):
            sources.add(t["premium_source"])
        variants.append({
            "variant_id": t["variant_id"],
            "fields": {c: jsonable(t[c]) for c in keep if t[c] is not None and c != "variant_id"},
            "not_stated_fields": [c for c in header if c in facts_cols and t[c] is None],
        })
    return {"policy_id": pid, "n_variants": len(variants), "premium_sources": sorted(sources) or ["none"],
            "variants": variants, "riders": rider_facts(pid, riders), "rate_summary": rate_facts(pid, rates)}


def facts_json(facts: dict) -> str:
    return json.dumps(facts, ensure_ascii=False, indent=1)


def registry() -> dict[str, dict]:
    return {r["policy_id"]: r for r in C.read_csv(C.POLICY_REGISTRY_CSV)}


def pdf_for(pid: str, reg: dict[str, dict]) -> Path:
    """Brochure PDF: C.ROOT / rel_path from policy_registry.csv, sha256 must match (as in Phase 1)."""
    r = reg.get(pid)
    if r is None:
        raise LookupError(f"{pid}: not in {_rel(C.POLICY_REGISTRY_CSV)}")
    pdf = C.ROOT / r[C.REGISTRY_PATH_COLUMN]
    if not pdf.exists():
        raise FileNotFoundError(f"{pid}: PDF not found: {r[C.REGISTRY_PATH_COLUMN]}")
    if r.get("sha256") and llm.sha256_file(pdf) != r["sha256"]:
        raise ValueError(f"{pid}: {r[C.REGISTRY_PATH_COLUMN]} sha256 differs from policy_registry.csv")
    return pdf


# ---------------------------------------------------------------------------- prompts
SUMMARY_RULES = """RULES:
- The verified facts block is authoritative. Where it conflicts with the PDF, follow the facts block.
- 1–4 sentences per heading, plain English, no bullet points, no markdown, no sales language.
- If a heading has no supporting information, write exactly: Not stated in the reviewed source.
- Multi-variant policies: describe the variants together and name them where they differ.
- No premium figures unless they are in the facts block. Label example_only figures as an example.
- Never invent ages, terms, sums assured, bonus rates, claim ratios or URLs.
- Heading 11: describe the ideal customer (life stage, goal, budget band if known, who should NOT buy it). Base it only on the facts. Do not recommend the product."""

GROUNDING_RULES = """Check every numbered sentence below against the attached PDF brochure AND the verified facts block.
A sentence counts as supported if the PDF OR the verified facts block supports it.
Do not list sentences that are "Not stated in the reviewed source." and do not list sentences under the last
(ideal customer) heading that only restate or summarise the facts.
List ONLY unsupported sentences, each with its heading, sentence number, the sentence text and a short reason.
If every sentence is supported return {"unsupported": []}."""


def summary_prompt(pid: str, fjson: str) -> str:
    keys = "\n".join(f'  "h{i:02d}": {h}' + (f"   (template guidance: {g})" if g else "")
                     for i, (h, g) in enumerate(template()["sections"], 1))
    return (f"You are writing a neutral, factual summary of the life-insurance policy {pid} from the attached "
            f"brochure PDF and the verified facts block below.\n\n{SUMMARY_RULES}\n"
            "- Fields listed in not_stated_fields are unknown: never give a value for them (no number, never 0).\n"
            "- premium_source says how premiums are known: rate_table | stated_minimum | example_only | none. "
            "min_annual_premium_bdt is a stated minimum annual premium in BDT; premium_example_json items are "
            "worked examples only; rate_summary rates are per 1,000 BDT sum assured, not premiums.\n"
            "- Brochure text may be in Bangla: write the summary in English.\n\n"
            f"Return JSON with exactly these {C.SUMMARY_N_HEADINGS} string fields, one per heading, in this order "
            f"(body text only, never the heading itself):\n{keys}\n\n"
            f"VERIFIED FACTS BLOCK (JSON):\n{fjson}\n")


def fix_block(problems: list[str], text: str) -> str:
    return ("\nYOUR PREVIOUS ANSWER HAD THESE PROBLEMS; FIX ALL OF THEM:\n"
            + "\n".join(f"- {p}" for p in problems) + f"\n\nPREVIOUS ANSWER (rendered):\n{text}")


def ground_fix_block(unsupported: list[dict], text: str) -> str:
    return ("\nTHE PREVIOUS SUMMARY CONTAINED SENTENCES NOT SUPPORTED BY THE PDF OR THE FACTS BLOCK.\n"
            "Remove or rewrite these sentences; if a heading becomes empty use 'Not stated in the reviewed source.'\n"
            + json.dumps(unsupported, ensure_ascii=False, indent=1) + f"\n\nPREVIOUS SUMMARY:\n{text}")


def numbered_sentences(text: str) -> list[dict]:
    """Sentences numbered 1..N across headings; NOT_STATED sentences keep their number but are not sent."""
    secs, _ = parse_summary(text, template_headings())
    out, n = [], 0
    for h, body in secs:
        for s in split_sentences(body):
            n += 1
            if s != NOT_STATED:
                out.append({"sentence_no": n, "heading": h, "sentence": s})
    return out


def grounding_prompt(pid: str, fjson: str, text: str) -> str:
    sents = "\n".join(f"[{s['sentence_no']}] ({s['heading']}) {s['sentence']}" for s in numbered_sentences(text))
    return (f"Grounding check for the summary of policy {pid}.\n\n{GROUNDING_RULES}\n\n"
            f"VERIFIED FACTS BLOCK (JSON):\n{fjson}\n\nNUMBERED SUMMARY SENTENCES:\n{sents}\n")


# ---------------------------------------------------------------------------- Gemini (via llm.py only)
def call_json(pid: str, what: str, prompt: str, schema: type[BaseModel], pdf: Path) -> tuple[dict, str]:
    """llm.gemini_json with GEMINI_MODEL_EXTRACT, one retry with GEMINI_MODEL_EXTRACT_FALLBACK.
    A model that already has this answer cached is tried first, so a rerun is always a cache hit."""
    ms = P.extract_models()
    cached = [m for m in ms if llm.is_cached_json(prompt, schema, pdf, m)]
    order = cached[:1] + [m for m in ms if m not in cached[:1]]
    for i, m in enumerate(order):
        last = i == len(order) - 1
        try:
            return llm.gemini_json(prompt, schema=schema, pdf_path=pdf, model=m), m
        except llm.CallCapReached:
            raise
        except llm.QuotaExhausted as e:
            if last:
                raise
            note_fallback(f"{pid}: {what}: {m} quota exhausted ({P._short(e, 100)}); retrying with {order[i + 1]}")
        except llm.StopRun:
            raise
        except llm.LLMError as e:
            if last:
                raise
            note_fallback(f"{pid}: {what}: {m} failed ({P._short(e, 160)}); retrying with {order[i + 1]}")
    raise RuntimeError("unreachable")


def ground(pid: str, fjson: str, text: str, pdf: Path) -> tuple[list[dict], str | None]:
    if not numbered_sentences(text):
        return [], None
    d, m = call_json(pid, "grounding", grounding_prompt(pid, fjson, text), GroundingSchema, pdf)
    return [UnsupportedSentence(**u).model_dump() for u in d.get("unsupported", [])], m


# ---------------------------------------------------------------------------- one policy
def _read_json(p: Path) -> dict | None:
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except (OSError, ValueError):
        return None


def process_one(pid: str, ctx: dict, force: bool) -> dict:
    """summary -> validate (1 regen) -> grounding (1 regen + 1 re-check). Writes only after validation."""
    headings = template_headings()
    sp, gp = summary_path(pid), grounding_path(pid)
    old_g = _read_json(gp)
    if not force and sp.exists() and old_g and old_g.get("status") in GOOD_STATUSES \
            and not validate_summary(sp.read_text(encoding="utf-8"), headings):
        print(f"[phase2] {pid}: valid summary + grounding '{old_g['status']}' on disk -> skip (--force to redo)")
        return {"policy_id": pid, "status": old_g["status"], "skipped": True, "regens": 0,
                "models": [old_g.get("model_summary"), old_g.get("model_grounding")]}

    fjson = facts_json(build_facts(pid, ctx["header"], ctx["master_rows"], ctx["riders"], ctx["rates"]))
    pdf = pdf_for(pid, ctx["registry"])
    base = summary_prompt(pid, fjson)
    schema = summary_schema()
    regens, extra = 0, {}

    fields, m_sum = call_json(pid, "summary", base, schema, pdf)
    text = render_summary(fields, headings)
    problems = validate_summary(text, headings)
    if problems:
        regens += 1
        print(f"[phase2] {pid}: summary invalid {problems} -> one regeneration")
        fields, m_sum = call_json(pid, "summary (fix)", base + fix_block(problems, text), schema, pdf)
        text = render_summary(fields, headings)
        problems = validate_summary(text, headings)
        if problems:
            C.atomic_write_json(gp, {
                "policy_id": pid, "model_summary": m_sum, "model_grounding": None, "first_unsupported": None,
                "final_unsupported": None, "status": "failed", "created_at": C.now_iso(), "problems": problems,
                "raw_output": fields, "facts_sha256": sha256_text(fjson), "n_regens": regens})
            print(f"[phase2] {pid}: FAILED validation twice: {problems}")
            return {"policy_id": pid, "status": "failed", "regens": regens, "models": [m_sum], "problems": problems}

    first, m_gr = ground(pid, fjson, text, pdf)
    final, status = first, "pass"
    if first:
        regens += 1
        print(f"[phase2] {pid}: {len(first)} unsupported sentence(s) -> one regeneration")
        f2, m2 = call_json(pid, "summary (grounding fix)", base + ground_fix_block(first, text), schema, pdf)
        text2 = render_summary(f2, headings)
        p2 = validate_summary(text2, headings)
        if p2:
            note_fallback(f"{pid}: grounding regeneration was invalid ({p2}); kept the validated first summary")
            status, extra["regen_invalid_problems"] = "residual_unsupported", p2
        else:
            text, m_sum = text2, m2
            final, m_gr2 = ground(pid, fjson, text, pdf)
            m_gr = m_gr2 or m_gr
            status = "residual_unsupported" if final else "pass_after_regen"

    C.atomic_write_text(sp, text)
    rec = {"policy_id": pid, "model_summary": m_sum, "model_grounding": m_gr, "first_unsupported": first,
           "final_unsupported": final, "status": status, "created_at": C.now_iso(),
           "summary_sha256": sha256_text(text), "facts_sha256": sha256_text(fjson), "pdf": pdf.name,
           "n_regens": regens, **extra}
    if old_g and {k: v for k, v in old_g.items() if k != "created_at"} == \
            {k: v for k, v in jsonable(rec).items() if k != "created_at"}:
        rec["created_at"] = old_g["created_at"]  # unchanged rerun -> byte-identical grounding file
    C.atomic_write_json(gp, rec)
    print(f"[phase2] {pid}: {status} (regens={regens}, summary={m_sum}, grounding={m_gr})")
    return {"policy_id": pid, "status": status, "regens": regens, "models": [m_sum, m_gr],
            "residual": len(final) if status == "residual_unsupported" else 0}


# ---------------------------------------------------------------------------- embeddings
def _resolve_revision(model: Any) -> str:
    """Actual HF commit hash of the loaded embedder (never 'None')."""
    sha = None
    try:
        sha = getattr(model[0].auto_model.config, "_commit_hash", None)
    except Exception:  # noqa: BLE001
        sha = None
    if not sha:
        from huggingface_hub import snapshot_download
        sha = Path(snapshot_download(C.EMBED_MODEL, revision=C.EMBED_REVISION, cache_dir=str(C.HF_MODELS_DIR),
                                     local_files_only=True)).name
    if not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
        raise RuntimeError(f"could not resolve the HF commit hash of {C.EMBED_MODEL} (got {sha!r})")
    if C.EMBED_REVISION and re.fullmatch(r"[0-9a-f]{40}", C.EMBED_REVISION) and sha != C.EMBED_REVISION:
        raise RuntimeError(f"loaded revision {sha} != pinned C.EMBED_REVISION {C.EMBED_REVISION}")
    return sha


def load_embedder():
    """SentenceTransformer(C.EMBED_MODEL), loaded once per process, cached in C.HF_MODELS_DIR (/content)."""
    global _EMBEDDER, _EMBED_REVISION
    if _EMBEDDER is None:
        import torch
        from sentence_transformers import SentenceTransformer
        device = "cuda" if torch.cuda.is_available() else "cpu"
        if device == "cpu":
            note_fallback("CUDA not available: embedding on CPU (slower, same vectors up to float error)")
        C.HF_MODELS_DIR.mkdir(parents=True, exist_ok=True)
        m = SentenceTransformer(C.EMBED_MODEL, device=device, cache_folder=str(C.HF_MODELS_DIR),
                                revision=C.EMBED_REVISION)
        m.max_seq_length = C.EMBED_MAX_LEN
        dim = m.get_sentence_embedding_dimension()
        if dim != C.EMBED_DIM:
            raise RuntimeError(f"{C.EMBED_MODEL} dim {dim} != C.EMBED_DIM {C.EMBED_DIM}")
        _EMBED_REVISION = _resolve_revision(m)
        _EMBEDDER = m
        print(f"[phase2] embedder {C.EMBED_MODEL} @ {_EMBED_REVISION} on {device}, "
              f"max_seq_length={C.EMBED_MAX_LEN}")
    return _EMBEDDER


def embed_revision() -> str:
    load_embedder()
    return _EMBED_REVISION  # type: ignore[return-value]


def check_vectors(v: np.ndarray, n: int, where: str) -> None:
    """Shape (n, EMBED_DIM), float32, finite, |norm-1| < 1e-3 per row."""
    if v.dtype != np.float32 or v.shape != (n, C.EMBED_DIM):
        raise AssertionError(f"{where}: vectors {v.dtype} {v.shape}, expected float32 ({n}, {C.EMBED_DIM})")
    if not np.isfinite(v).all():
        raise AssertionError(f"{where}: non-finite values")
    bad = np.where(np.abs(np.linalg.norm(v, axis=1) - 1.0) >= 1e-3)[0]
    if len(bad):
        raise AssertionError(f"{where}: rows {bad.tolist()} are not unit-norm")


def embed_texts(texts: list[str], batch_size: int = 4) -> np.ndarray:
    """float32 (n, 1024), normalize_embeddings=True."""
    m = load_embedder()
    v = np.asarray(m.encode(list(texts), batch_size=batch_size, normalize_embeddings=True,
                            convert_to_numpy=True, show_progress_bar=False), dtype=np.float32)
    check_vectors(v, len(texts), "embed_texts")
    return v


def load_npz(path: Path) -> dict:
    with np.load(path, allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


def write_embeddings(ids: list[str], texts: list[str], force: bool) -> dict:
    """Embed all valid summaries of this worker in policy_id order; reuse embeddings.npz if nothing changed."""
    out = phase2_dir() / "embeddings.npz"
    shas = [sha256_text(t) for t in texts]
    if out.exists() and not force:
        z = load_npz(out)
        if (z["ids"].tolist() == ids and z["summary_sha256"].tolist() == shas and str(z["model"]) == C.EMBED_MODEL
                and (not C.EMBED_REVISION or str(z["revision"]) == C.EMBED_REVISION)):
            check_vectors(z["vectors"], len(ids), _rel(out))
            print(f"[phase2] embeddings.npz up to date ({len(ids)} ids, revision {z['revision']}): not re-embedded")
            return {"n": len(ids), "revision": str(z["revision"]), "reused": True}
    vecs = embed_texts(texts, batch_size=C.EMBED_BATCH_SIZE)
    rev = embed_revision()
    buf = io.BytesIO()
    np.savez(buf, ids=np.array(ids, dtype=str), vectors=vecs, model=np.array(C.EMBED_MODEL),
             revision=np.array(rev), dim=np.array(C.EMBED_DIM), summary_sha256=np.array(shas, dtype=str),
             created_at=np.array(C.now_iso()))
    C.atomic_write_bytes(out, buf.getvalue())  # temp file + os.replace
    check_vectors(load_npz(out)["vectors"], len(ids), _rel(out))
    print(f"[phase2] wrote {_rel(out)} ({len(ids)} x {C.EMBED_DIM}, revision {rev})")
    return {"n": len(ids), "revision": rev, "reused": False}


# ---------------------------------------------------------------------------- main
def _parse(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="run.py phase2")
    ap.add_argument("--ids", default="", help="comma-separated subset of my ids")
    ap.add_argument("--force", action="store_true", help="redo even if outputs are valid")
    ap.add_argument("--no-embed", action="store_true", help="skip embeddings (and DONE.json)")
    return ap.parse_args(argv if argv is not None else [])


def main(argv: list[str] | None = None) -> int:
    """Phase 2 for this worker. 0 = DONE, 1 = PARTIAL. Re-raises llm.StopRun after writing run_log.json."""
    args = _parse(argv)
    W = C.WORKER
    if not C.models_configured():
        print("model IDs not set in config.py (GEMINI_MODEL_EXTRACT / GEMINI_MODEL_FAST)")
        return 78
    if not C.has_gemini_key():
        print("GEMINI_API_KEY is not set: run the bootstrap cell")
        return 78
    C.ensure_dirs()
    my_ids = sorted(C.my_policy_ids())
    ids = my_ids
    if args.ids:
        ids = sorted({s.strip() for s in args.ids.split(",") if s.strip()})
        if not set(ids) <= set(my_ids):
            print(f"--ids {sorted(set(ids) - set(my_ids))} are not assigned to WORKER {W} "
                  f"(profile {C.PROFILE}: {my_ids})")
            return 64
    for sub in ("summaries", "grounding"):
        (phase2_dir() / sub).mkdir(parents=True, exist_ok=True)
    print(f"[phase2] WORKER {W} profile {C.PROFILE}: ids {ids}")

    template()  # fail early on a bad template
    header, master_rows = load_master()
    ctx = {"header": header, "master_rows": master_rows, "registry": registry(),
           "riders": read_optional_csv(merge.RIDERS_CSV, "riders"),
           "rates": read_optional_csv(merge.RATES_CSV, "rates")}

    stats0 = llm.stats()
    records, stop_exc = [], None
    for pid in ids:
        try:
            records.append(process_one(pid, ctx, args.force))
        except llm.StopRun as e:
            stop_exc = e
            print(f"[phase2] CLEAN STOP at {pid}: {e} (finished ids are on disk)")
            break
        except Exception as e:  # noqa: BLE001 - record and continue with the next id
            print(f"[phase2] {pid}: ERROR {P._short(e, 300)}")
            records.append({"policy_id": pid, "status": "error", "error": P._short(e, 500),
                            "traceback": traceback.format_exc()[-2000:]})

    # embed ALL valid summaries of this worker for this profile (not only those done in this run)
    headings = template_headings()
    status_of = {pid: (_read_json(grounding_path(pid)) or {}).get("status", "missing") for pid in my_ids}
    valid = [pid for pid in my_ids if summary_path(pid).exists() and status_of[pid] not in ("failed", "missing")
             and not validate_summary(summary_path(pid).read_text(encoding="utf-8"), headings)]
    emb = None
    if stop_exc is None and not args.no_embed and valid:
        emb = write_embeddings(valid, [summary_path(p).read_text(encoding="utf-8") for p in valid], args.force)

    delta = stats_delta(stats0, llm.stats())
    embedded = valid if emb else []
    complete = stop_exc is None and set(my_ids) <= set(embedded)
    counts = dict(Counter(status_of.values()))
    residual = [p for p in my_ids if status_of[p] == "residual_unsupported"]
    failed = [r["policy_id"] for r in records if r["status"] in ("failed", "error")]
    models = sorted({m for r in records for m in (r.get("models") or []) if m})
    log = {"worker": W, "profile": C.PROFILE, "ids": my_ids, "ids_this_run": ids,
           "status": "DONE" if complete else "PARTIAL", "stopped": None if stop_exc is None else str(stop_exc),
           "records": records, "valid_ids": valid, "embedded": emb, "grounding_status_counts": counts,
           "models_used": models, "llm_stats_delta": delta, "fallbacks": FALLBACKS, "created_at": C.now_iso()}
    C.atomic_write_json(phase2_dir() / "run_log.json", log)

    done_path = phase2_dir() / "DONE.json"
    if complete:
        C.atomic_write_json(done_path, {
            "worker": W, "profile": C.PROFILE, "ids": my_ids,
            "counts": {"assigned": len(my_ids), "valid": len(valid), "embedded": len(embedded)},
            "grounding_status_counts": counts, "models_used": models, "embed_model": C.EMBED_MODEL,
            "embed_revision": emb["revision"], "llm_stats": llm.stats(), "created_at": C.now_iso()})
    elif done_path.exists():
        done_path.unlink()
        print(f"[phase2] removed stale {_rel(done_path)} (this run is PARTIAL)")
    os.sync()  # never drive.flush_and_unmount(): it unmounts Drive mid-session

    status = "PASS" if complete and not failed else "PARTIAL"
    n_regen = sum(r.get("regens", 0) for r in records)
    written = [_rel(summary_path(p)) for p in valid] + [_rel(phase2_dir() / "grounding") + "/<id>.json",
                                                        _rel(phase2_dir() / "run_log.json")]
    if emb:
        written.append(_rel(phase2_dir() / "embeddings.npz"))
    if complete:
        written.append(_rel(done_path))
    C.print_handoff("PHASE 2 worker", status,
                    counts={"ids done": f"{len(valid)}/{len(my_ids)}", "embedded": len(embedded),
                            "regenerations": n_regen, "residual unsupported": residual or "none",
                            "failed ids": failed or "none", "api calls": delta.get("calls", 0),
                            "cache hits": delta.get("cache_hits", 0)},
                    notes=FALLBACKS or None,
                    next_step="" if complete else "fix the ids above, then rerun: python run.py phase2")
    handoff.write_handoff(2, {
        "Status": f"{status} (profile {C.PROFILE}{', phase2/DONE.json written' if complete else ''})",
        "Schema version": f"{P.SCHEMA_VERSION}; summaries use {C.SUMMARY_N_HEADINGS} headings from "
                          f"{_rel(template()['path'])} ({template()['style']})",
        "Files written": written,
        "Functions exposed": ["phase2_index.main(argv)", "phase2_index.load_embedder(), embed_texts(texts)",
                              "phase2_index.load_summary(policy_id), validate_summary(text, headings)"],
        "Counts": {"assigned ids": len(my_ids), "ids valid": f"{len(valid)}/{len(my_ids)}",
                   "embedded": len(embedded), "grounding status": counts, "regenerations this run": n_regen,
                   "residual unsupported": residual or "none", "failed this run": failed or "none",
                   "api calls this run": delta.get("calls", 0), "cache hits this run": delta.get("cache_hits", 0)},
        "Model IDs": {"summary/grounding (in order)": P.extract_models(), "used": models,
                      "embed": f"{C.EMBED_MODEL} @ {emb['revision'] if emb else 'n/a'}"},
        "Tests": [f"validate_summary: {len(valid)}/{len(my_ids)} valid",
                  f"embeddings: shape ({len(embedded)}, {C.EMBED_DIM}), float32, |norm-1| < 1e-3: "
                  f"{'PASS' if emb else 'not run'}"],
        "Known unknowns": ([f"residual unsupported sentences: {residual}"] if residual else [])
                          + ([f"failed: {failed}"] if failed else []) + [f"fallback: {f}" for f in FALLBACKS]
                          + ([f"stopped: {stop_exc}"] if stop_exc else []),
        "Next phase must not assume": ["every summary sentence is grounded (see residual_unsupported)",
                                       "premium data is complete (RATE COLLECTION REQUIRED)"],
    }, worker=W)
    if stop_exc is not None:
        raise stop_exc
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
