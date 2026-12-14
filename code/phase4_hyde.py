"""DualSurance - Phase 4 - phase4_hyde.py

HyDE: turn a normalized visitor profile (Phase 3) into an "ideal policy" document written in the SAME
11-heading format as the policy summaries, then embed it with the SAME BGE-M3 settings as Phase 2.

  python run.py phase4                    run the 6 Phase 3 example sessions through both paths, HANDOFF 4
  python run.py phase4 --examples PATH    use another normalize_examples.json
  python run.py phase4 --no-store         skip the Chroma / sessions writes

Online API (used by Phase 5):
  hyde_text(norm_profile)          -> (text, path)   path in {'llm', 'cache', 'template'}; never raises for LLM trouble
  hyde(norm_profile)               -> dict           same, plus reason / problems / timing / cache key
  build_template_hyde(norm_profile)-> str            deterministic rule-based fallback (always valid)
  hyde_vector(text)                -> np.ndarray     float32 (1024,), unit norm, checked against the bundle manifest
  store_hyde_async(session_id, text, vec, path=...) -> Future   background write, never blocks the request
  flush_stores(timeout)            -> list[str]      wait for pending writes; returns their errors
  audit()                          -> dict           policy collection untouched, user collection separate

Where things go
  HyDE cache       cache/hyde/<WORKER>/ab/<sha256>.json   (validated LLM text only; template is recomputed)
  user vectors     /content/chroma_users  collection 'user_hyde_queries'   (local, NEVER 'policy_summaries')
  session log      sessions/<WORKER>/<session_id>/hyde.txt   (append)
  test run         workers/member_<WORKER>/phase4/run_log.json, samples/*.txt
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import os
import re
import threading
import time
import zipfile
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from pathlib import Path
from typing import Any

import numpy as np

import config as C
import handoff
import llm
import phase2_index as P2

PHASE4 = "phase4"
HYDE_PROMPT_VERSION = "hyde-v1"            # bump to invalidate the HyDE cache after a prompt change
HYDE_TEMPERATURE = 0.2
HYDE_MAX_OUTPUT_TOKENS = 600
# The Gemini API refuses a request deadline below 10 s ("Manually set deadline 6s is too short"). Gemini gets this
# deadline; the 6 s visitor budget (config.HYDE_TIMEOUT_S) is enforced here with a wall-clock wait instead.
GEMINI_MIN_DEADLINE_S = 10
VEC_CACHE_MAX = 512                         # in-memory vectors keyed by text sha256 (same text -> same vector)
NOT_SPECIFIED = "Not specified by the visitor."
HEADER_POLICY_NAME = "Policy name: Ideal policy for visitor"
HEADER_COMPANY = "Company: Any"
HEADER_TYPE_PREFIX = "Policy type: "
HEADER_PREFIXES = ("Policy name:", "Company:", "Policy type:")

USER_COLLECTION = "user_hyde_queries"
CHROMA_USERS_DIR = Path(getattr(C, "CHROMA_USERS_DIR", os.environ.get("DUALSURANCE_CHROMA_USERS",
                                                                      "/content/chroma_users")))
HYDE_CACHE_DIR = C.CACHE_DIR / "hyde" / C.WORKER        # per worker, like cache/llm/<WORKER>
POLICY_AUDIT_DIR = C.LOCAL_DIR / "chroma_policy_p4audit"  # throwaway local copy of bundle/chroma_policy.zip
_SESSION_ID_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,63}$")

# Insurers active in Bangladesh plus large foreign groups. Matched as whole words, case-insensitive.
# C.COMPANY_NAMES (and their distinctive words) are added at load time.
BANNED_INSURERS = (
    "MetLife", "Met Life", "American Life", "ALICO", "National Life", "Fareast", "Far East", "Far-East",
    "Delta Life", "Guardian Life", "Pragati Life", "Jiban Bima", "Jibon Bima", "Sonali Life", "Meghna Life",
    "Popular Life", "Padma Islami", "Rupali Life", "Sandhani", "Chartered Life", "Zenith Islami", "Prime Islami",
    "Prime Life", "Progressive Life", "Baira Life", "Golden Life", "Homeland Life", "Astha Life", "Akij Takaful",
    "Mercantile Islami", "NRB Islamic", "Trust Islami", "Swadesh Life", "Diamond Life",
    "Sunlife", "Sun Life", "Bengal Islami", "Protective Islami", "LIC", "AIA", "Prudential", "Allianz",
    "AXA", "Manulife", "Chubb", "Zurich", "Green Delta", "Pragati Insurance",
)
# words too common to ban on their own (company-name tokens and product-name tokens)
GENERIC_WORDS = {
    "life", "insurance", "company", "co", "ltd", "plc", "limited", "islami", "islamic", "national", "bangladesh",
    "plan", "policy", "scheme", "bima", "protection", "child", "children", "education", "pension", "savings",
    "saving", "term", "deposit", "endowment", "money", "back", "family", "health", "critical", "illness",
    "retirement", "monthly", "yearly", "single", "premium", "payment", "with", "profit", "profits", "bonus",
    "without", "and", "the", "of", "for", "plus", "special", "new", "takaful", "assurance", "group", "personal",
    "accident", "benefit", "secure", "security", "future", "kids", "women", "woman", "three", "two", "four",
    "five", "fixed", "installment", "instalment", "double", "triple", "mudaraba", "mudarabah", "hajj", "marriage",
}

PURPOSE_TYPES = {
    "protection": "Term life protection plan",
    "savings": "Savings plan with life cover",
    "education": "Child education plan",
    "retirement": "Pension and retirement plan",
    "health": "Health and critical illness plan",
}
OCCUPATIONS = {
    "private_salaried": "private-sector salaried employee", "government": "government employee",
    "business": "business owner", "self_employed": "self-employed person", "student": "student",
    "homemaker": "homemaker", "retired": "retired person", "professional": "professional",
}
ISLAMIC_REQUIRED = {"only", "required", "require", "must", "yes", "islamic", "islamic_only", "true"}
ISLAMIC_PREFERRED = {"prefer", "preferred", "islamic_preferred"}

FALLBACKS: list[str] = []          # every fallback taken in this process (printed, logged, in the handoff)
_LOCK = threading.Lock()
_MEM_CACHE: dict[str, str] = {}
_LLM_OFF: str | None = None        # circuit breaker after quota / call cap / missing key
_BANNED_RX: re.Pattern | None = None
_BANNED_INFO: dict = {}
_EXPECTED_EMBED: dict | None = None
_EMBED_CHECKED: dict | None = None
_MANIFEST: dict | None = None
_EXECUTOR: ThreadPoolExecutor | None = None
_LLM_EXEC: ThreadPoolExecutor | None = None
_VEC_CACHE: "OrderedDict[str, np.ndarray]" = OrderedDict()
_PENDING: list[Future] = []
_STORE_ERRORS: list[str] = []
_USER_CLIENT: Any = None


# ---------------------------------------------------------------------------- small helpers
def note_fallback(msg: str) -> None:
    """Record a fallback; printed the first time it happens in this process (no silent fallbacks)."""
    with _LOCK:
        if msg in FALLBACKS:
            return
        FALLBACKS.append(msg)
    print(f"[phase4] FALLBACK: {msg}")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _rel(p: Path) -> str:
    try:
        return str(Path(p).resolve().relative_to(C.ROOT.resolve()))
    except ValueError:
        return str(p)


def _short(e: Exception | str, n: int = 200) -> str:
    return re.sub(r"\s+", " ", str(e))[:n]


def _as_dict(profile: Any) -> dict:
    if isinstance(profile, dict):
        return profile
    if hasattr(profile, "model_dump"):
        return profile.model_dump(mode="json")
    raise TypeError(f"norm_profile must be a dict or a Pydantic model, got {type(profile).__name__}")


def _num(x: Any) -> int | float | None:
    if x is None or isinstance(x, bool):
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(f):
        return None
    return int(f) if f.is_integer() else round(f, 2)


def _fmt(x: Any) -> str:
    """12400000 -> '12,400,000'; 2.5 -> '2.5'."""
    v = _num(x)
    return f"{v:,}" if isinstance(v, int) else f"{v:,.2f}".rstrip("0").rstrip(".")


def _join(words: list[str]) -> str:
    words = [w for w in words if w]
    if len(words) <= 1:
        return words[0] if words else ""
    return ", ".join(words[:-1]) + " and " + words[-1]


def _plural(n: Any, word: str) -> str:
    """'1 dependent', '2 dependents' (number formatted like _fmt)."""
    return f"{_fmt(n)} {word}" + ("" if _num(n) == 1 else "s")


def _truthy(v: Any) -> bool | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("yes", "y", "true", "1")


# ---------------------------------------------------------------------------- facts (what the prompt may use)
def best_policy_type(purposes: list[str]) -> str:
    """Deterministic: first purpose is the visitor's priority; protection + savings together = endowment."""
    ps = [str(p).strip().lower() for p in purposes or [] if str(p).strip()]
    if not ps:
        return "Life insurance plan"
    if ps[0] in ("protection", "savings") and {"protection", "savings"} <= set(ps):
        return "Endowment plan (protection with savings)"
    return PURPOSE_TYPES.get(ps[0], "Life insurance plan")


def hyde_facts(norm_profile: Any) -> dict:
    """The profile fields the HyDE prompt may use: {'known': {...}, 'not_specified': [...]}.
    Income, family cost, ratios and flag texts are left out on purpose (not needed to describe a policy)."""
    p = _as_dict(norm_profile)
    purposes = [str(x).strip().lower() for x in (p.get("purposes") or []) if str(x).strip()]
    age, term = _num(p.get("age")), _num(p.get("suggested_term"))
    k: dict[str, Any] = {
        "age": age,
        "purposes": purposes,
        "policy_type": best_policy_type(purposes),
        "monthly_budget_bdt": _num(p.get("monthly_budget_bdt")),
        "annual_budget_bdt": _num(p.get("annual_budget_bdt")),
        "num_dependents": _num(p.get("num_dependents")),
        "children_ages": [_num(a) for a in (p.get("children_ages") or []) if _num(a) is not None],
        "suggested_term_yrs": term,
        "preferred_term_yrs": _num(p.get("preferred_term_yrs")),
        "age_at_end_of_term": (age + term) if age is not None and term is not None else None,
        "protection_need_bdt": _num(p.get("protection_need_bdt")),
        "existing_cover_bdt": _num(p.get("existing_cover_bdt")),
        "loans_bdt": _num(p.get("loans_bdt")),
        "education_cost_bdt": _num(p.get("education_cost_bdt")),
        "years_to_education": _num(p.get("years_to_education")),
        "retirement_age": _num(p.get("retirement_age")) if "retirement" in purposes else None,
        "wants_health": bool(p.get("wants_health")) or "health" in purposes,
        "ongoing_condition": _truthy(p.get("ongoing_condition")),
        "tobacco": _truthy(p.get("tobacco")),
        "occupation_type": (p.get("occupation_type") or None),
        "islamic_pref": (str(p.get("islamic_pref")).strip().lower() if p.get("islamic_pref") else None),
        "payment_mode_pref": (p.get("payment_mode_pref") or None),
    }
    if not k["children_ages"]:
        k["children_ages"] = None
    known = {key: v for key, v in k.items() if v is not None}
    return {"known": known, "not_specified": sorted(key for key, v in k.items() if v is None)}


def allowed_numbers(facts: dict) -> set[float]:
    out: set[float] = set()

    def walk(v):
        if isinstance(v, bool):
            return
        if isinstance(v, (int, float)):
            out.add(float(v))
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
    walk(facts["known"])
    return out


def facts_json(facts: dict) -> str:
    return json.dumps(facts, ensure_ascii=False, sort_keys=True, indent=1)


def cache_key(facts: dict) -> str:
    """sha256 of the sorted JSON of the HyDE facts (+ prompt version + model): same facts -> same document."""
    blob = json.dumps({"facts": facts, "v": HYDE_PROMPT_VERSION, "model": C.GEMINI_MODEL_FAST},
                      ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_text(blob)


# ---------------------------------------------------------------------------- validation
_NUM_RX = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.,])\d+(?:\.\d+)?")


def _distinctive(name: str) -> bool:
    toks = re.findall(r"[A-Za-z]+", name.lower())
    return any(t not in GENERIC_WORDS and len(t) > 2 for t in toks)


def _product_names() -> tuple[list[str], str]:
    """Distinctive product names from bundle/ (or master/) policies_master.csv; never fails."""
    for path in (C.BUNDLE_DIR / "policies_master.csv", C.POLICIES_MASTER_CSV):
        if not path.exists():
            continue
        try:
            rows = C.read_csv(path)
        except Exception as e:  # noqa: BLE001
            return [], f"{_rel(path)} unreadable ({_short(e, 80)})"
        cols = [c for c in (rows[0].keys() if rows else []) if re.search(r"(policy|product|plan)_?name", c)]
        if not cols:
            return [], f"{_rel(path)} has no *_name column"
        names = sorted({(r.get(c) or "").strip() for r in rows for c in cols} - {""})
        return [n for n in names if _distinctive(n)], f"{_rel(path)} columns {cols}"
    return [], "no policies_master.csv in bundle/ or master/"


def banned_regex() -> re.Pattern:
    global _BANNED_RX
    if _BANNED_RX is None:
        terms = set(BANNED_INSURERS)
        for full in C.COMPANY_NAMES.values():
            terms.add(full.strip().rstrip("."))
            terms |= {t for t in re.findall(r"[A-Za-z]+", full) if t.lower() not in GENERIC_WORDS and len(t) > 2}
        products, src = _product_names()
        if not products:
            note_fallback(f"product-name ban list empty ({src}); only insurer names are banned")
        terms |= set(products)
        parts = sorted((re.escape(t).replace(r"\ ", r"[\s\-]+") for t in terms if t), key=len, reverse=True)
        _BANNED_RX = re.compile(r"(?<![A-Za-z])(?:" + "|".join(parts) + r")(?![A-Za-z])", re.I)
        _BANNED_INFO.update({"n_insurer_terms": len(terms) - len(products), "n_product_names": len(products),
                             "product_source": src})
    return _BANNED_RX


def hyde_problems(body_text: str, facts: dict) -> list[str]:
    """Problems with the 11-section part of a HyDE document (no header lines); [] = valid."""
    headings = P2.template_headings()
    problems = list(P2.validate_summary(body_text, headings))   # 11 headings in order, 1-4 sentences, no markdown
    secs, _ = P2.parse_summary(body_text, headings)
    bodies = " ".join(b for _, b in secs)
    hits = sorted({m.group(0) for m in banned_regex().finditer(bodies)})
    if hits:
        problems.append(f"names an insurer or product: {hits}")
    ok = allowed_numbers(facts)
    bad = []
    for m in _NUM_RX.finditer(bodies):
        v = float(m.group(0).replace(",", ""))
        if not any(abs(v - a) < 1e-6 for a in ok):
            bad.append(m.group(0))
    if bad:
        problems.append(f"numbers not in the visitor profile: {sorted(set(bad))[:10]}")
    return problems


def split_header(text: str) -> tuple[list[str], str]:
    """-> (header lines, the 11-section body). Header lines are the 'Policy name/Company/Policy type' lines."""
    lines = text.strip().splitlines()
    head = []
    while lines and (not lines[0].strip() or lines[0].strip().startswith(HEADER_PREFIXES)):
        if lines[0].strip():
            head.append(lines[0].strip())
        lines.pop(0)
    return head, "\n".join(lines).strip() + "\n"


def compose(policy_type: str, sections: list[tuple[str, str]]) -> str:
    """Header lines + exact template headings + bodies (whitespace collapsed), as in phase2.render_summary."""
    head = f"{HEADER_POLICY_NAME}\n{HEADER_COMPANY}\n{HEADER_TYPE_PREFIX}{policy_type}\n\n"
    return head + "\n\n".join(f"{h}\n{' '.join(b.split())}" for h, b in sections) + "\n"


def _clean_llm_output(raw: str) -> str:
    t = raw.strip()
    m = re.match(r"^```[a-zA-Z]*\s*(.*?)\s*```$", t, flags=re.S)
    if m:
        t = m.group(1)
    _, body = split_header(t)   # drop echoed header lines; the code writes its own
    return body


# ---------------------------------------------------------------------------- rule-based template
def _sec_purpose(k: dict) -> str:
    ps = k.get("purposes") or []
    s = f"The visitor needs a {k['policy_type'].lower()}"
    s += f" that serves these goals: {_join(ps)}." if ps else "."
    if k.get("protection_need_bdt"):
        s += f" The main need is financial protection of about {_fmt(k['protection_need_bdt'])} BDT for the family."
    return s


def _sec_eligibility(k: dict) -> str:
    out = []
    if "age" in k:
        out.append(f"The policy must accept a {_fmt(k['age'])}-year-old applicant.")
    if "age_at_end_of_term" in k:
        out.append(f"The visitor would be {_fmt(k['age_at_end_of_term'])} years old at the end of the term.")
    if k.get("tobacco") is not None:
        out.append("The visitor uses tobacco." if k["tobacco"] else "The visitor does not use tobacco.")
    return " ".join(out) or NOT_SPECIFIED


def _sec_premium(k: dict) -> str:
    out = []
    if "monthly_budget_bdt" in k:
        s = f"The visitor can pay about {_fmt(k['monthly_budget_bdt'])} BDT per month"
        s += f" ({_fmt(k['annual_budget_bdt'])} BDT per year)." if "annual_budget_bdt" in k else "."
        out.append(s)
    elif "annual_budget_bdt" in k:
        out.append(f"The visitor can pay about {_fmt(k['annual_budget_bdt'])} BDT per year.")
    if k.get("payment_mode_pref"):
        out.append(f"The preferred payment mode is {str(k['payment_mode_pref']).replace('_', ' ')}.")
    return " ".join(out) or NOT_SPECIFIED


def _sec_coverage(k: dict) -> str:
    need, deps = k.get("protection_need_bdt"), k.get("num_dependents")
    out = []
    if need:
        s = f"The visitor needs a death benefit of about {_fmt(need)} BDT"
        s += f" to support {_plural(deps, 'dependent')}." if deps else "."
        out.append(s)
    elif "protection" in (k.get("purposes") or []):
        out.append("The visitor wants basic life cover; no large income-replacement need was found.")
    if k.get("existing_cover_bdt"):
        out.append(f"The visitor already has life cover of {_fmt(k['existing_cover_bdt'])} BDT.")
    if k.get("loans_bdt"):
        out.append(f"The cover should also repay loans of {_fmt(k['loans_bdt'])} BDT.")
    return " ".join(out) or NOT_SPECIFIED


def _sec_savings(k: dict) -> str:
    ps = k.get("purposes") or []
    if not ({"savings", "retirement", "education"} & set(ps)):
        return NOT_SPECIFIED
    s = "The visitor wants the policy to build savings and pay a maturity benefit"
    s += f" after about {_fmt(k['suggested_term_yrs'])} years." if "suggested_term_yrs" in k else "."
    return s


def _sec_health(k: dict) -> str:
    if not k.get("wants_health"):
        return NOT_SPECIFIED
    out = ["The visitor wants health or critical illness cover with the policy."]
    if k.get("ongoing_condition"):
        out.append("The visitor reports an ongoing health condition, so waiting periods and pre-existing "
                   "condition rules matter.")
    return " ".join(out)


def _sec_child_retire(k: dict) -> str:
    ps, out = k.get("purposes") or [], []
    if "education" in ps:
        s = "The visitor wants to fund children's education"
        if k.get("children_ages"):
            s += f" for children aged {_join([_fmt(a) for a in k['children_ages']])}"
        if k.get("education_cost_bdt"):
            s += f", needing about {_fmt(k['education_cost_bdt'])} BDT"
        if k.get("years_to_education"):
            s += f" in {_fmt(k['years_to_education'])} years"
        out.append(s + ".")
    if "retirement" in ps:
        out.append(f"The visitor wants retirement income from about age {_fmt(k['retirement_age'])}."
                   if "retirement_age" in k else "The visitor wants retirement income.")
    return " ".join(out) or NOT_SPECIFIED


def _sec_riders(k: dict) -> str:
    out = []
    if k.get("wants_health"):
        out.append("A health or critical illness rider would suit the visitor.")
    if k.get("children_ages") and "education" in (k.get("purposes") or []):
        out.append("A premium waiver on the payor's death would protect the children's plan.")
    return " ".join(out) or NOT_SPECIFIED


def _sec_exclusions(k: dict) -> str:
    out = []
    if k.get("tobacco"):
        out.append("The visitor needs a policy that accepts tobacco users.")
    if k.get("ongoing_condition"):
        out.append("Exclusions for existing health conditions are important to this visitor.")
    return " ".join(out) or NOT_SPECIFIED


def _sec_conditions(k: dict) -> str:
    out = []
    if "suggested_term_yrs" in k:
        out.append(f"The visitor needs a policy term of about {_fmt(k['suggested_term_yrs'])} years.")
    if "preferred_term_yrs" in k:
        out.append(f"The visitor prefers a term of {_fmt(k['preferred_term_yrs'])} years.")
    pref = k.get("islamic_pref")
    if pref in ISLAMIC_REQUIRED:
        out.append("The visitor requires an Islamic (Shariah-compliant) policy.")
    elif pref in ISLAMIC_PREFERRED:
        out.append("The visitor prefers an Islamic (Shariah-compliant) policy.")
    return " ".join(out) or NOT_SPECIFIED


def _sec_ideal(k: dict) -> str:
    occ = k.get("occupation_type")
    who = OCCUPATIONS.get(str(occ), str(occ).replace("_", " ") + " worker") if occ else "person"
    s = f"The visitor is a {_fmt(k['age'])}-year-old {who}" if "age" in k else f"The visitor is a {who}"
    deps = k.get("num_dependents")
    s += (f" with {_plural(deps, 'dependent')}." if deps else " with no dependents.") if deps is not None else "."
    out = [s]
    if k.get("purposes"):
        g = f"The visitor's goals are {_join(k['purposes'])}"
        g += f" on a budget of about {_fmt(k['monthly_budget_bdt'])} BDT per month." \
            if "monthly_budget_bdt" in k else "."
        out.append(g)
    return " ".join(out)


SECTION_BUILDERS = (   # (keywords to find the heading, builder), in template order
    (("purpose",), _sec_purpose), (("eligib",), _sec_eligibility), (("premium", "payment"), _sec_premium),
    (("coverage", "death"), _sec_coverage), (("savings", "maturity"), _sec_savings),
    (("health", "critical"), _sec_health), (("education", "retirement"), _sec_child_retire),
    (("rider",), _sec_riders), (("exclusion",), _sec_exclusions), (("condition", "limitation"), _sec_conditions),
    (("ideal", "customer"), _sec_ideal),
)


_BUILDER_MAP: dict[tuple, list] = {}


def _builders_for(headings: list[str]) -> list:
    """Map each template heading to a builder: most keyword hits wins, ties go to the builder at the same
    position. Falls back to template order (with a note) if the result is not one-to-one."""
    key = tuple(headings)
    if key not in _BUILDER_MAP:
        picked = []
        for i, h in enumerate(headings):
            hl = h.lower()
            scored = [(sum(kw in hl for kw in keys), j == i, b) for j, (keys, b) in enumerate(SECTION_BUILDERS)]
            best = max(scored, key=lambda t: (t[0], t[1]))
            picked.append(best[2] if best[0] > 0 else None)
        if None in picked or len(set(picked)) != len(headings) or len(headings) != len(SECTION_BUILDERS):
            note_fallback(f"template headings did not map one-to-one by keyword ({headings}); using template order")
            picked = [b for _, b in SECTION_BUILDERS][:len(headings)]
        _BUILDER_MAP[key] = picked
    return _BUILDER_MAP[key]


def build_template_hyde(norm_profile: Any) -> str:
    """Deterministic rule-based HyDE document: header lines + all 11 sections. Always passes hyde_problems."""
    facts = hyde_facts(norm_profile)
    k = facts["known"]
    headings = P2.template_headings()
    sections = [(h, b(k)) for h, b in zip(headings, _builders_for(headings))]
    return compose(k["policy_type"], sections)


# ---------------------------------------------------------------------------- LLM path
PROMPT_RULES = """RULES:
- Output ONLY the 11 heading lines below, each written exactly as shown and in this order, each followed by
  its body text on the next line. No preamble, no header lines, no code fences, nothing after section 11.
- Each body is 1 to 4 plain English sentences. No bullet points, no numbering inside bodies, no markdown, no bold.
- Describe what this visitor NEEDS from a policy ("The visitor needs ...", "The policy should ...").
  Never claim the terms of any real policy. No bonus rates, claim ratios, premiums or sums assured that are not
  in the facts.
- Never name any insurance company, insurer brand or product.
- Numbers: use ONLY numbers that appear in VISITOR FACTS, written with digits exactly as given
  (for example 12,400,000 BDT). Never compute new numbers, percentages, ranges, lakh or crore amounts.
- Fields in not_specified are unknown: never guess them.
- If the facts give nothing for a section, or the visitor did not ask for that feature, write exactly:
  Not specified by the visitor.
- Section 11 describes the visitor in the third person ("The visitor is ...") as an ideal-customer profile."""


def hyde_prompt(facts: dict) -> str:
    heads = "\n".join(P2.template_headings())
    return ("You write a hypothetical document for a life-insurance search engine in Bangladesh. Describe the "
            f"IDEAL policy for the visitor below (policy type: {facts['known']['policy_type']}), in the same "
            f"11-section format our policy summaries use.\n\n{PROMPT_RULES}\n\nHEADINGS (copy exactly):\n{heads}"
            f"\n\nVISITOR FACTS (JSON):\n{facts_json(facts)}\n")


def _gemini_kwargs() -> dict:
    deadline = max(float(C.HYDE_TIMEOUT_S), float(GEMINI_MIN_DEADLINE_S))
    kw = {"model": C.GEMINI_MODEL_FAST, "temperature": HYDE_TEMPERATURE, "timeout": deadline}
    if deadline > C.HYDE_TIMEOUT_S:
        note_fallback(f"Gemini needs a request deadline >= {GEMINI_MIN_DEADLINE_S}s: requests use {deadline:g}s, the "
                      f"visitor waits at most HYDE_TIMEOUT_S={C.HYDE_TIMEOUT_S}s; a slower answer finishes in the "
                      f"background and is cached for the next identical profile")
    params = inspect.signature(llm.gemini_text).parameters
    if "max_output_tokens" in params:
        kw["max_output_tokens"] = HYDE_MAX_OUTPUT_TOKENS
    else:
        note_fallback("llm.gemini_text has no max_output_tokens parameter: output length is bounded by the "
                      "prompt and the 1-4 sentence validation only")
    return kw


def _disk_cache_path(key: str) -> Path:
    return HYDE_CACHE_DIR / key[:2] / f"{key}.json"


def _cache_get(key: str, facts: dict) -> str | None:
    if key in _MEM_CACHE:
        return _MEM_CACHE[key]
    p = _disk_cache_path(key)
    if not p.exists():
        return None
    try:
        text = json.loads(p.read_text(encoding="utf-8"))["text"]
    except (OSError, ValueError, KeyError, TypeError):
        return None   # half-synced or corrupt: treat as a miss
    if hyde_problems(split_header(text)[1], facts):
        return None   # stale entry (template or rules changed)
    _MEM_CACHE[key] = text
    return text


def _cache_put(key: str, text: str) -> None:
    _MEM_CACHE[key] = text
    try:
        C.atomic_write_json(_disk_cache_path(key), {"text": text, "model": C.GEMINI_MODEL_FAST,
                                                   "prompt_version": HYDE_PROMPT_VERSION, "created": C.now_iso()})
    except OSError as e:
        note_fallback(f"HyDE disk cache not writable ({_short(e, 80)}); memory cache only")


def hyde(norm_profile: Any, use_llm: bool = True) -> dict:
    """{'text', 'path', 'reason', 'problems', 'ms', 'key', 'policy_type'}. Never raises for LLM failures."""
    global _LLM_OFF
    t0 = time.perf_counter()
    facts = hyde_facts(norm_profile)
    key = cache_key(facts)
    ptype = facts["known"]["policy_type"]

    def done(text, path, reason="", problems=None):
        return {"text": text, "path": path, "reason": reason, "problems": problems or [], "key": key,
                "policy_type": ptype, "ms": round((time.perf_counter() - t0) * 1000, 1)}

    def template(reason, problems=None):
        return done(build_template_hyde(norm_profile), "template", reason, problems)

    if not use_llm:
        return template("forced template")
    cached = _cache_get(key, facts)
    if cached is not None:
        return done(cached, "cache")
    if _LLM_OFF:
        return template(f"LLM disabled for this process: {_LLM_OFF}")
    if not C.has_gemini_key():
        _LLM_OFF = "GEMINI_API_KEY not set"
        note_fallback("GEMINI_API_KEY not set: every HyDE uses the rule-based template")
        return template(_LLM_OFF)

    prompt, kw = hyde_prompt(facts), _gemini_kwargs()
    was_cached = _llm_cached(prompt, kw["model"])
    fut = _llm_executor().submit(llm.gemini_text, prompt, **kw)
    budget = max(0.05, C.HYDE_TIMEOUT_S - (time.perf_counter() - t0))
    try:
        raw = fut.result(timeout=budget)
    except FuturesTimeout:
        fut.add_done_callback(lambda f: _late_answer(f, key, facts, ptype))
        return template(f"no Gemini answer within {C.HYDE_TIMEOUT_S}s (the call finishes in the background and "
                        f"is cached for the next identical profile)")
    except llm.StopRun as e:            # quota / call cap: stop trying for the rest of this process
        _LLM_OFF = f"{type(e).__name__}: {_short(e, 120)}"
        note_fallback(f"HyDE LLM switched off ({_LLM_OFF}); template from now on")
        return template(_LLM_OFF)
    except llm.LLMTimeout as e:
        return template(f"Gemini timeout ({_short(e, 120)})")
    except Exception as e:  # noqa: BLE001 - LLMError, SDK import, network: the request must still be served
        code = _client_error_code(e)
        if code:                         # 400/401/403/404: every later call would fail the same way
            _LLM_OFF = f"Gemini rejected the request (HTTP {code}): {_short(e, 160)}"
            note_fallback(f"HyDE LLM switched off: {_LLM_OFF}")
            return template(_LLM_OFF)
        return template(f"{type(e).__name__}: {_short(e, 160)}")

    text, problems = _validated_text(raw, facts, ptype)
    if problems:
        return template("LLM output failed validation", problems)
    _cache_put(key, text)
    return done(text, "cache" if was_cached else "llm")


def _validated_text(raw: str, facts: dict, ptype: str) -> tuple[str, list[str]]:
    body = _clean_llm_output(raw)
    problems = hyde_problems(body, facts)
    if problems:
        return "", problems
    secs, _ = P2.parse_summary(body, P2.template_headings())
    return compose(ptype, secs), []


def _late_answer(fut: Future, key: str, facts: dict, ptype: str) -> None:
    """A Gemini answer that arrived after the visitor got the template: validate it and cache it."""
    try:
        text, problems = _validated_text(fut.result(), facts, ptype)
        if not problems:
            _cache_put(key, text)
    except Exception:  # noqa: BLE001 - background; the visitor was already served
        pass


def _llm_executor() -> ThreadPoolExecutor:
    global _LLM_EXEC
    with _LOCK:
        if _LLM_EXEC is None:
            _LLM_EXEC = ThreadPoolExecutor(max_workers=4, thread_name_prefix="hyde-llm")
    return _LLM_EXEC


def _llm_cached(prompt: str, model: str) -> bool:
    """True if llm.gemini_text would answer from its disk cache (no API call)."""
    try:
        return llm._cache_path(llm.cache_key("text", model, prompt, "", "")).exists()
    except Exception:  # noqa: BLE001
        return False


def _client_error_code(e: Exception) -> int | None:
    """HTTP 400/401/403/404 in an llm.LLMError message ('... code=400: ...'), else None. 429 is not here."""
    m = re.search(r"code=(40[0134])\b", str(e))
    return int(m.group(1)) if m else None


def hyde_text(norm_profile: Any) -> tuple[str, str]:
    """-> (text, path) with path in {'llm', 'cache', 'template'}."""
    r = hyde(norm_profile)
    if r["path"] == "template" and r["reason"]:
        print(f"[phase4] HyDE template fallback: {r['reason']}" + (f" {r['problems']}" if r["problems"] else ""))
    return r["text"], r["path"]


# ---------------------------------------------------------------------------- embedding
def _find_key(obj: Any, names: tuple[str, ...]) -> Any:
    """First value under any of `names` anywhere in a nested dict/list (manifest layout is not fixed)."""
    if isinstance(obj, dict):
        for n in names:
            if n in obj and not isinstance(obj[n], (dict, list)):
                return obj[n]
        for v in obj.values():
            r = _find_key(v, names)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_key(v, names)
            if r is not None:
                return r
    return None


def manifest() -> dict:
    """bundle/bundle_manifest.json (written by merge.build_bundle)."""
    global _MANIFEST
    if _MANIFEST is None:
        man_path = C.BUNDLE_DIR / "bundle_manifest.json"
        if not man_path.exists():
            raise FileNotFoundError(f"{_rel(man_path)} not found: WORKER {C.INTEGRATOR} must run "
                                    f"`python run.py bundle` first")
        _MANIFEST = json.loads(man_path.read_text(encoding="utf-8"))
    return _MANIFEST


def expected_embed() -> dict:
    """Embed model / revision / dim the bundle was built with: manifest['models'] {'embed', 'embed_revision',
    'dim'}; a key search and the worker npz files are fallbacks. Width is cross-checked with policy_vectors.npy."""
    global _EXPECTED_EMBED
    if _EXPECTED_EMBED is not None:
        return _EXPECTED_EMBED
    man = manifest()
    models = man.get("models") if isinstance(man.get("models"), dict) else {}
    model = models.get("embed") or _find_key(man, ("embed_model", "embedding_model"))
    rev = models.get("embed_revision") or _find_key(man, ("embed_revision", "embedding_revision"))
    dim = models.get("dim") if models.get("dim") is not None else _find_key(man, ("embed_dim", "embedding_dim"))
    if not (isinstance(model, str) and "/" in model):
        model = None
    if model is None or rev is None:   # worker npz files have a fixed layout: model, revision, dim
        for d in C.WORKER_DIRS.values():
            npz = d / "phase2" / "embeddings.npz"
            if npz.exists():
                z = P2.load_npz(npz)
                note_fallback(f"embed model/revision not in the manifest; read from {_rel(npz)}")
                model = model or str(z["model"])
                rev = rev or str(z["revision"])
                dim = dim if dim is not None else int(z["dim"])
                break
    vec_path = C.BUNDLE_DIR / "policy_vectors.npy"
    if vec_path.exists():
        npy_dim = int(np.load(vec_path, mmap_mode="r").shape[1])
        if dim is None:
            note_fallback(f"manifest has no embed dim; using policy_vectors.npy width {npy_dim}")
            dim = npy_dim
        elif int(dim) != npy_dim:
            raise RuntimeError(f"manifest dim {dim} != policy_vectors.npy width {npy_dim}")
    if model is None:
        raise RuntimeError("no embed model id in bundle_manifest.json or any worker embeddings.npz; "
                           "cannot check the query embedder")
    if rev is None or not re.fullmatch(r"[0-9a-f]{40}", str(rev)):
        note_fallback(f"manifest has no 40-hex embed revision ({rev!r}); revision not checked")
        rev = None
    _EXPECTED_EMBED = {"model": str(model), "revision": rev, "dim": int(dim) if dim is not None else None,
                       "packages": dict(man.get("packages") or {})}
    return _EXPECTED_EMBED


def package_mismatches() -> list[str]:
    """Installed versions that differ from manifest['packages'] (the bundle build). Warning only."""
    from importlib.metadata import PackageNotFoundError, version
    out = []
    for pkg, want in sorted(expected_embed()["packages"].items()):
        try:
            have = version(pkg)
        except PackageNotFoundError:
            have = "not installed"
        if have != want:
            out.append(f"{pkg} {have} here, bundle built with {want}")
    return out


def check_embedder() -> dict:
    """Assert the query embedder matches the bundle (model id, dim, revision). Loads the model once.
    If config.EMBED_REVISION is None, it is set to the bundle's revision BEFORE loading, so queries always use
    the same weights as the policy vectors."""
    global _EMBED_CHECKED
    if _EMBED_CHECKED is not None:
        return _EMBED_CHECKED
    exp = expected_embed()
    if exp["revision"] and not C.EMBED_REVISION and P2._EMBEDDER is None:
        C.EMBED_REVISION = exp["revision"]
        note_fallback(f"config.EMBED_REVISION is None: pinned to the bundle revision {exp['revision']} for "
                      f"this process (set it in config.py to make this permanent)")
    P2.load_embedder()
    got = {"model": C.EMBED_MODEL, "revision": P2.embed_revision(), "dim": C.EMBED_DIM}
    if got["model"] != exp["model"]:
        raise RuntimeError(f"query embedder {got['model']} != bundle embedder {exp['model']}")
    if exp["dim"] is not None and got["dim"] != exp["dim"]:
        raise RuntimeError(f"query dim {got['dim']} != bundle dim {exp['dim']}")
    if exp["revision"] and got["revision"] != exp["revision"]:
        raise RuntimeError(f"query embedder revision {got['revision']} != bundle revision {exp['revision']}. "
                           f"Set EMBED_REVISION = '{exp['revision']}' in config.py and restart the runtime.")
    got["package_mismatches"] = package_mismatches()
    _EMBED_CHECKED = got
    return got


def smoke_check(tol: float = 0.01) -> dict:
    """Re-embed the bundle's smoke queries and compare with manifest['smoke_test'] dot_top. Same top-1 and
    scores within `tol` = this process embeds queries exactly like the bundle did."""
    tests = manifest().get("smoke_test") or []
    vec_path, ids_path = C.BUNDLE_DIR / "policy_vectors.npy", C.BUNDLE_DIR / "policy_ids.json"
    if not tests or not vec_path.exists() or not ids_path.exists():
        return {"ran": False, "problems": [], "warnings": ["no smoke_test in the manifest or no policy vectors"],
                "rows": []}
    check_embedder()
    vectors = np.load(vec_path).astype(np.float32)
    ids = json.loads(ids_path.read_text(encoding="utf-8"))
    qv = P2.embed_texts([t["query"] for t in tests], batch_size=len(tests))
    rows, problems, warnings = [], [], []
    for t, v in zip(tests, qv):
        sims = vectors @ v
        got = [(ids[i], round(float(sims[i]), 4)) for i in np.argsort(-sims)[:3]]
        want = [(a, float(b)) for a, b in (t.get("dot_top") or t.get("chroma_top") or [])][:3]
        diff = max((abs(float(sims[ids.index(a)]) - b) for a, b in want if a in ids), default=0.0)
        rows.append({"query": t["query"], "got": got, "bundle": want, "max_abs_diff": round(diff, 4)})
        if want and got[0][0] != want[0][0]:
            problems.append(f"smoke '{t['query']}': top-1 {got[0][0]} != bundle {want[0][0]}")
        elif diff > tol:
            problems.append(f"smoke '{t['query']}': score differs by {diff:.4f} (> {tol})")
        elif [a for a, _ in got] != [a for a, _ in want]:
            warnings.append(f"smoke '{t['query']}': top-3 order {[a for a, _ in got]} vs bundle "
                            f"{[a for a, _ in want]}")
    return {"ran": True, "problems": problems, "warnings": warnings, "rows": rows}


def hyde_vector(text: str) -> np.ndarray:
    """float32 (EMBED_DIM,), unit norm: phase2_index.embed_texts (same model, revision, max_seq_length,
    normalize_embeddings=True as the policy vectors)."""
    check_embedder()
    k = sha256_text(text)
    with _LOCK:
        hit = _VEC_CACHE.get(k)
        if hit is not None:
            _VEC_CACHE.move_to_end(k)
            return hit.copy()
    v = P2.embed_texts([text], batch_size=1)
    P2.check_vectors(v, 1, "hyde_vector")
    with _LOCK:
        _VEC_CACHE[k] = v[0].copy()
        while len(_VEC_CACHE) > VEC_CACHE_MAX:
            _VEC_CACHE.popitem(last=False)
    return v[0]


def vector_cached(text: str) -> bool:
    return sha256_text(text) in _VEC_CACHE


# ---------------------------------------------------------------------------- user store (background)
def _chroma_settings():
    from chromadb.config import Settings
    return Settings(anonymized_telemetry=False, allow_reset=False)


def _assert_separate_dirs() -> None:
    users = CHROMA_USERS_DIR.resolve()
    for other in (C.CHROMA_BUILD_DIR, POLICY_AUDIT_DIR, C.BUNDLE_DIR, C.ROOT):
        o = Path(other).resolve()
        if users == o or o in users.parents or users in o.parents:
            raise RuntimeError(f"CHROMA_USERS_DIR {users} overlaps {o}: user vectors must live in their own folder")
    if USER_COLLECTION == C.CHROMA_COLLECTION:
        raise RuntimeError("USER_COLLECTION must differ from C.CHROMA_COLLECTION")


def _user_collection():
    """Local Chroma client in CHROMA_USERS_DIR; collection 'user_hyde_queries' (cosine)."""
    global _USER_CLIENT
    import chromadb
    if _USER_CLIENT is None:
        _assert_separate_dirs()
        CHROMA_USERS_DIR.mkdir(parents=True, exist_ok=True)
        _USER_CLIENT = chromadb.PersistentClient(path=str(CHROMA_USERS_DIR), settings=_chroma_settings())
    return _USER_CLIENT.get_or_create_collection(USER_COLLECTION, metadata={"hnsw:space": "cosine"},
                                                 embedding_function=None)


def session_dir(session_id: str) -> Path:
    if not _SESSION_ID_RX.match(session_id or ""):
        raise ValueError(f"bad session_id {session_id!r}: use 1-64 of [A-Za-z0-9_-]")
    return C.SESSIONS_DIR / session_id


def _store(session_id: str, text: str, vec: np.ndarray, path: str) -> str:
    sha = sha256_text(text)
    rec_id = f"{session_id}-{sha[:16]}"
    rev = P2._EMBED_REVISION or ""
    coll = _user_collection()
    coll.upsert(ids=[rec_id], embeddings=[np.asarray(vec, dtype=np.float32).tolist()], documents=[text],
                metadatas=[{"session_id": session_id, "path": path, "text_sha256": sha, "worker": C.WORKER,
                            "embed_model": C.EMBED_MODEL, "embed_revision": rev, "created_at": C.now_iso()}])
    d = session_dir(session_id)
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "hyde.txt", "a", encoding="utf-8") as f:
        f.write(f"=== {C.now_iso()} path={path} sha256={sha[:16]} embed={C.EMBED_MODEL}@{rev[:12]}\n{text}\n")
        f.flush()
        os.fsync(f.fileno())
    return rec_id


def store_hyde_async(session_id: str, text: str, vec: np.ndarray, path: str = "") -> Future:
    """Queue the write (one background thread, so writes never overlap). Returns a Future -> record id.
    Errors are kept in flush_stores()'s return value and printed; the request is never blocked."""
    global _EXECUTOR
    session_dir(session_id)                       # validate the id now, not in the thread
    vec = np.array(vec, dtype=np.float32, copy=True)
    with _LOCK:
        if _EXECUTOR is None:
            _EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hyde-store")
        fut = _EXECUTOR.submit(_store, session_id, text, vec, path)
        _PENDING.append(fut)

    def _on_done(f: Future) -> None:
        if f.exception() is not None:
            msg = f"store {session_id}: {type(f.exception()).__name__}: {_short(f.exception(), 200)}"
            print(f"[phase4] STORE ERROR {msg}")
            with _LOCK:
                _STORE_ERRORS.append(msg)
    fut.add_done_callback(_on_done)
    return fut


def flush_stores(timeout: float = 120.0) -> list[str]:
    """Wait for queued writes; returns all store errors so far (empty = all written)."""
    deadline = time.monotonic() + timeout
    with _LOCK:
        pending = list(_PENDING)
    for f in pending:
        try:
            f.result(timeout=max(0.0, deadline - time.monotonic()))
        except Exception:  # noqa: BLE001 - recorded by the callback
            pass
    not_done = sum(1 for f in pending if not f.done())
    with _LOCK:
        _PENDING[:] = [f for f in _PENDING if not f.done()]
        errs = list(_STORE_ERRORS)
    return errs + ([f"{not_done} store(s) still running after {timeout}s"] if not_done else [])


# ---------------------------------------------------------------------------- audit
def _policy_chroma_dir(refresh: bool = False) -> Path:
    """Local copy of bundle/chroma_policy.zip (the bundle zip itself is only read)."""
    z = C.BUNDLE_DIR / "chroma_policy.zip"
    if not z.exists():
        raise FileNotFoundError(f"{_rel(z)} not found")
    marker = POLICY_AUDIT_DIR / ".zip_sha256"
    zsha = llm.sha256_file(z)
    if refresh or not marker.exists() or marker.read_text().strip() != zsha:
        import shutil
        shutil.rmtree(POLICY_AUDIT_DIR, ignore_errors=True)
        POLICY_AUDIT_DIR.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(z) as zf:
            for m in zf.namelist():   # no path escape out of the audit folder
                if m.startswith("/") or ".." in Path(m).parts:
                    raise RuntimeError(f"{_rel(z)}: unsafe member {m!r}")
            zf.extractall(POLICY_AUDIT_DIR)
        marker.write_text(zsha)
    hits = sorted(POLICY_AUDIT_DIR.rglob("chroma.sqlite3"))
    if not hits:
        raise RuntimeError(f"{_rel(z)}: no chroma.sqlite3 inside")
    return hits[0].parent


def _names(client) -> list[str]:
    return sorted(getattr(c, "name", c) for c in client.list_collections())


def audit(policy_dir: Path | None = None) -> dict:
    """Policy collection: present, count == len(bundle/policy_ids.json), no user collection inside.
    User collection: own folder, no policy collection inside. Never writes to the policy store."""
    import chromadb
    flush_stores()
    problems: list[str] = []
    ids_path = C.BUNDLE_DIR / "policy_ids.json"
    policy_ids = json.loads(ids_path.read_text(encoding="utf-8")) if ids_path.exists() else None
    n_policies = len(policy_ids) if policy_ids is not None else None
    zip_path = C.BUNDLE_DIR / "chroma_policy.zip"
    zip_sha = llm.sha256_file(zip_path) if zip_path.exists() else None
    man = manifest()
    man_zip = (man.get("files_sha256") or {}).get("chroma_policy.zip")
    if man_zip and zip_sha != man_zip:
        problems.append("bundle/chroma_policy.zip sha256 differs from bundle_manifest.json (bundle edited or "
                        "half-synced: rebuild with `python run.py bundle` or wait for Drive to sync)")
    man_coll = (man.get("chroma") or {}).get("collection")
    if man_coll and man_coll != C.CHROMA_COLLECTION:
        problems.append(f"manifest collection {man_coll!r} != config.CHROMA_COLLECTION {C.CHROMA_COLLECTION!r}")
    if man.get("policy_ids") and policy_ids is not None and list(man["policy_ids"]) != list(policy_ids):
        problems.append("bundle/policy_ids.json differs from bundle_manifest.json policy_ids")
    man_count = (man.get("counts") or {}).get("chroma")
    pdir = Path(policy_dir) if policy_dir else _policy_chroma_dir()
    pclient = chromadb.PersistentClient(path=str(pdir), settings=_chroma_settings())
    pnames = _names(pclient)
    pcount, first_doc = None, ""
    if C.CHROMA_COLLECTION not in pnames:
        problems.append(f"policy store has no '{C.CHROMA_COLLECTION}' (has {pnames})")
    else:
        pc = pclient.get_collection(C.CHROMA_COLLECTION, embedding_function=None)
        pcount = pc.count()
        docs = pc.get(limit=1, include=["documents"]).get("documents") or []
        first_doc = (docs[0] or "") if docs else ""
        if n_policies is not None and pcount != n_policies:
            problems.append(f"policy collection count {pcount} != policy_ids.json {n_policies}")
        if man_count is not None and pcount != man_count:
            problems.append(f"policy collection count {pcount} != manifest counts.chroma {man_count}")
    if USER_COLLECTION in pnames:
        problems.append(f"'{USER_COLLECTION}' found inside the POLICY store")
    ucoll = _user_collection()
    unames = _names(_USER_CLIENT)
    if C.CHROMA_COLLECTION in unames:
        problems.append(f"'{C.CHROMA_COLLECTION}' found inside the USER store {CHROMA_USERS_DIR}")
    try:
        _assert_separate_dirs()
    except RuntimeError as e:
        problems.append(str(e))
    return {"policy_dir": str(pdir), "policy_collection": C.CHROMA_COLLECTION, "policy_count": pcount,
            "policy_ids_json": n_policies, "policy_store_collections": pnames,
            "policy_zip_sha256": zip_sha, "policy_zip_matches_manifest": bool(man_zip) and zip_sha == man_zip,
            "policy_doc_has_header_lines": first_doc.lstrip().startswith(HEADER_PREFIXES),
            "user_dir": str(CHROMA_USERS_DIR), "user_collection": USER_COLLECTION, "user_count": ucoll.count(),
            "user_store_collections": unames, "problems": problems, "ok": not problems}


# ---------------------------------------------------------------------------- test run (main)
def _find_input(name: str, explicit: str = "") -> Path:
    if explicit:
        p = Path(explicit)
        if not p.exists():
            raise FileNotFoundError(f"{p} not found")
        return p
    cands = [C.MY_WORKER_DIR / "phase3" / name, *(d / "phase3" / name for d in C.WORKER_DIRS.values()),
             C.ROOT / "phase3" / name, C.EVAL_DIR / name]
    for p in cands:
        if p.exists():
            return p
    raise FileNotFoundError(f"{name} not found in: {[_rel(p) for p in cands]}. Pass --examples PATH.")


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "session"


def _topk(vec: np.ndarray, vectors: np.ndarray | None, ids: list[str], allowed: list[str] | None, k: int):
    if vectors is None:
        return []
    sims = vectors @ vec
    order = [i for i in np.argsort(-sims) if allowed is None or ids[i] in allowed]
    return [(ids[i], round(float(sims[i]), 3)) for i in order[:k]]


def _parse(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="run.py phase4")
    ap.add_argument("--examples", default="", help="path to Phase 3 normalize_examples.json")
    ap.add_argument("--selftest", default="", help="path to Phase 3 selftest.json (eligible ids per session)")
    ap.add_argument("--no-store", action="store_true", help="skip Chroma + sessions writes")
    return ap.parse_args(argv if argv is not None else [])


def main(argv: list[str] | None = None) -> int:
    """6 Phase 3 sessions x {LLM, forced template}: text, vector, store; timings; audit; HANDOFF 4."""
    args = _parse(argv)
    W = C.WORKER
    C.ensure_dirs()
    out_dir = C.MY_WORKER_DIR / PHASE4
    (out_dir / "samples").mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    warnings: list[str] = []

    ex_path = _find_input("normalize_examples.json", args.examples)
    examples: dict = json.loads(ex_path.read_text(encoding="utf-8"))
    eligible: dict[str, list[str]] = {}
    try:
        st = json.loads(_find_input("selftest.json", args.selftest).read_text(encoding="utf-8"))
        eligible = {t["test"]: t.get("eligible") or [] for t in st.get("tests", [])}
    except FileNotFoundError as e:
        note_fallback(f"Phase 3 selftest.json not found ({_short(e, 80)}): top-3 over all policies")
    print(f"[phase4] WORKER {W}: {len(examples)} sessions from {_rel(ex_path)}")

    # embedder + bundle checks first (fail early, and keep model load out of the timings)
    t0 = time.perf_counter()
    emb = check_embedder()
    load_ms = round((time.perf_counter() - t0) * 1000)
    warnings += [f"package version: {m}" for m in emb["package_mismatches"]]
    smoke = smoke_check()
    problems += smoke["problems"]
    warnings += smoke["warnings"]
    for r in smoke["rows"]:
        print(f"[phase4] smoke '{r['query']}': top-3 {r['got']}  (bundle {r['bundle']}, max diff {r['max_abs_diff']})")
    vectors, vec_ids = None, []
    if (C.BUNDLE_DIR / "policy_vectors.npy").exists() and (C.BUNDLE_DIR / "policy_ids.json").exists():
        vectors = np.load(C.BUNDLE_DIR / "policy_vectors.npy").astype(np.float32)
        vec_ids = json.loads((C.BUNDLE_DIR / "policy_ids.json").read_text(encoding="utf-8"))
    else:
        warnings.append("bundle/policy_vectors.npy or policy_ids.json missing: no top-3 preview")

    audit_before = None if args.no_store else audit()
    if audit_before and not audit_before["ok"]:
        problems += [f"audit before: {p}" for p in audit_before["problems"]]

    rows: list[dict] = []
    for name, prof in examples.items():
        sid = f"p4test-{_slug(name)}"
        per = {"session": name, "session_id": sid}
        for mode in ("llm", "template"):
            r = hyde(prof, use_llm=(mode == "llm"))
            t1 = time.perf_counter()
            emb_cached = vector_cached(r["text"])
            vec = hyde_vector(r["text"])
            embed_ms = round((time.perf_counter() - t1) * 1000, 1)
            t2 = time.perf_counter()
            if not args.no_store:
                store_hyde_async(sid, r["text"], vec, path=r["path"])
            store_ms = round((time.perf_counter() - t2) * 1000, 2)
            body_problems = hyde_problems(split_header(r["text"])[1], hyde_facts(prof))
            if body_problems:
                problems.append(f"{name} [{mode}->{r['path']}]: {body_problems}")
            (out_dir / "samples" / f"{_slug(name)}.{mode}.txt").write_text(r["text"], encoding="utf-8")
            per[mode] = {"path": r["path"], "reason": r["reason"], "llm_problems": r["problems"],
                         "text_ms": r["ms"], "embed_ms": embed_ms, "embed_cached": emb_cached,
                         "store_enqueue_ms": store_ms,
                         "total_ms": round(r["ms"] + embed_ms + store_ms, 1), "valid": not body_problems,
                         "text_sha256": sha256_text(r["text"]), "policy_type": r["policy_type"],
                         "top3": _topk(vec, vectors, vec_ids,   # [] = 0 eligible -> empty top-3
                                       eligible.get(name) if name in eligible else None, 3)}
            per[f"_vec_{mode}"] = vec
        per["cos_llm_vs_template"] = round(float(per.pop("_vec_llm") @ per.pop("_vec_template")), 3)
        if build_template_hyde(prof) != build_template_hyde(prof):
            problems.append(f"{name}: template is not deterministic")
        rows.append(per)

    store_errors = [] if args.no_store else flush_stores()
    problems += [f"store: {e}" for e in store_errors]
    audit_after = None if args.no_store else audit()
    if audit_after:
        problems += [f"audit after: {p}" for p in audit_after["problems"]]
        if audit_after["policy_count"] != audit_before["policy_count"]:
            problems.append(f"policy count changed {audit_before['policy_count']} -> {audit_after['policy_count']}")
        if audit_after["policy_zip_sha256"] != audit_before["policy_zip_sha256"]:
            problems.append("bundle/chroma_policy.zip changed during the run")

    # timings table
    llm_paths = {p: sum(1 for r in rows if r["llm"]["path"] == p) for p in ("llm", "cache", "template")}
    print(f"\n{'session':<26}{'mode':<10}{'path':<10}{'text_ms':>9}{'embed_ms':>10}{'store_ms':>10}"
          f"{'total_ms':>10}  top-3 (Phase 3 eligible)")
    for r in rows:
        for mode in ("llm", "template"):
            m = r[mode]
            top = ", ".join(f"{i} {s}" for i, s in m["top3"]) or "-"
            print(f"{r['session'][:25]:<26}{mode:<10}{m['path']:<10}{m['text_ms']:>9}{m['embed_ms']:>10}"
                  f"{m['store_enqueue_ms']:>10}{m['total_ms']:>10}  {top}")
        if r["llm"]["path"] == "template":
            print(f"{'':<26}LLM fell back: {r['llm']['reason']} {r['llm']['llm_problems'] or ''}")

    def pct(vals, q):
        return round(float(np.percentile(vals, q)), 1) if vals else None
    live = [r["llm"]["text_ms"] for r in rows if r["llm"]["path"] == "llm"]
    tmpl = [r["template"]["text_ms"] for r in rows]
    embs = [r[m]["embed_ms"] for r in rows for m in ("llm", "template") if not r[m]["embed_cached"]]
    first = [r["llm"]["text_ms"] + r["llm"]["embed_ms"] for r in rows]     # what a new visitor waits
    timing = {"llm_text_ms": {"n": len(live), "p50": pct(live, 50), "max": max(live) if live else None},
              "template_text_ms": {"p50": pct(tmpl, 50), "max": max(tmpl)},
              "embed_ms (uncached)": {"n": len(embs), "p50": pct(embs, 50), "max": max(embs) if embs else None},
              "online_text_plus_embed_ms": {"p50": pct(first, 50), "max": round(max(first), 1)},
              "embedder_load_ms": load_ms, "hyde_timeout_s": C.HYDE_TIMEOUT_S,
              "gemini_deadline_s": max(C.HYDE_TIMEOUT_S, GEMINI_MIN_DEADLINE_S),
              "device": "cuda" if "cuda" in str(getattr(P2._EMBEDDER, "device", "")) else "cpu"}
    if timing["device"] == "cpu" and embs and pct(embs, 50) > 1000:
        warnings.append(f"embedding takes ~{pct(embs, 50) / 1000:.1f}s per text on CPU: use a GPU runtime for the "
                        f"live app (same vectors), or accept the delay")
    slow = [r["session"] for r in rows if r["llm"]["text_ms"] > (C.HYDE_TIMEOUT_S + 1) * 1000]
    if slow:
        warnings.append(f"LLM path exceeded HYDE_TIMEOUT_S+1s for {slow}")
    if llm_paths["template"]:
        warnings.append(f"LLM path fell back to the template for {llm_paths['template']}/{len(rows)} sessions")
    if audit_after and not audit_after["policy_doc_has_header_lines"]:
        warnings.append("policy documents in Chroma have no 'Policy name/Company/Policy type' lines but HyDE "
                        "text does: ablate with/without header lines in Phase 6")
    banned_regex()

    llm_never = C.has_gemini_key() and llm_paths["llm"] + llm_paths["cache"] == 0
    if llm_never:
        reasons = sorted({r["llm"]["reason"][:120] for r in rows})
        warnings.insert(0, f"Gemini never produced a usable HyDE text: {reasons}")
    status = "FAILED" if problems else "PARTIAL" if llm_never else "PASS"
    if status != "FAILED" and warnings:
        status = f"{status} ({len(warnings)} warnings)"
    log = {"worker": W, "profile": C.PROFILE, "status": status, "examples": _rel(ex_path), "sessions": rows,
           "llm_path_counts": llm_paths, "timing": timing, "embedder": emb, "expected_embed": expected_embed(),
           "smoke_check": smoke,
           "audit_before": audit_before, "audit_after": audit_after, "problems": problems, "warnings": warnings,
           "fallbacks": FALLBACKS, "banned": _BANNED_INFO, "prompt_version": HYDE_PROMPT_VERSION,
           "llm_stats": llm.stats(), "created_at": C.now_iso()}
    C.atomic_write_json(out_dir / "run_log.json", log)
    os.sync()

    written = [_rel(out_dir / "run_log.json"), _rel(out_dir / "samples") + "/<session>.{llm,template}.txt",
               _rel(HYDE_CACHE_DIR) + "/<ab>/<sha256>.json (validated LLM text)"]
    if not args.no_store:
        written += [f"{CHROMA_USERS_DIR} collection '{USER_COLLECTION}' (local, not Drive)",
                    _rel(C.SESSIONS_DIR) + "/p4test-*/hyde.txt"]
    C.print_handoff("PHASE 4", status,
                    counts={"sessions": len(rows), "LLM path": llm_paths, "invalid texts": len(problems),
                            "llm text p50/max ms": f"{timing['llm_text_ms']['p50']}/{timing['llm_text_ms']['max']}",
                            "embed p50/max ms (uncached)": f"{timing['embed_ms (uncached)']['p50']}/"
                                                           f"{timing['embed_ms (uncached)']['max']}",
                            "new visitor text+embed p50/max ms": f"{timing['online_text_plus_embed_ms']['p50']}/"
                                                                 f"{timing['online_text_plus_embed_ms']['max']}",
                            "user collection count": audit_after["user_count"] if audit_after else "n/a"},
                    notes=problems + warnings + FALLBACKS or None,
                    next_step=("fix the problems above, then rerun: python run.py phase4" if problems else
                               "fix the Gemini reason above, then rerun: python run.py phase4" if llm_never else ""))
    handoff.write_handoff(4, {
        "Status": f"{status} (profile {C.PROFILE})",
        "Schema version": f"HyDE {HYDE_PROMPT_VERSION}: 3 header lines + the {C.SUMMARY_N_HEADINGS} headings of "
                          f"{_rel(P2.template()['path'])}; unknowns = '{NOT_SPECIFIED}'",
        "Files written": written,
        "Functions exposed": [
            "phase4_hyde.hyde_text(norm_profile) -> (text, path in {'llm','cache','template'})",
            "phase4_hyde.hyde(norm_profile, use_llm=True) -> dict (text, path, reason, problems, ms, key)",
            "phase4_hyde.build_template_hyde(norm_profile) -> str (deterministic, always valid)",
            "phase4_hyde.hyde_vector(text) -> float32 (1024,), unit norm, checked vs bundle_manifest.json",
            "phase4_hyde.store_hyde_async(session_id, text, vec, path='') -> Future; flush_stores()",
            "phase4_hyde.audit() -> dict (policy count unchanged, user collection separate)"],
        "Counts": {"sessions": len(rows), "LLM path (llm/cache/template)": llm_paths,
                   "texts failing validation": len(problems), "timing": timing,
                   "cosine LLM vs template (per session)": {r["session"]: r["cos_llm_vs_template"] for r in rows},
                   "policy collection count before/after": f"{(audit_before or {}).get('policy_count')}/"
                                                           f"{(audit_after or {}).get('policy_count')}",
                   "user collection count": audit_after["user_count"] if audit_after else "n/a"},
        "Model IDs": {"hyde": C.GEMINI_MODEL_FAST, "temperature": HYDE_TEMPERATURE,
                      "visitor_budget_s": C.HYDE_TIMEOUT_S,
                      "gemini_request_deadline_s": max(C.HYDE_TIMEOUT_S, GEMINI_MIN_DEADLINE_S),
                      "embed": f"{emb['model']} @ {emb['revision']}, dim {emb['dim']}, normalize_embeddings=True"},
        "Tests": ["11 headings in order, 1-4 sentences, no markdown (phase2.validate_summary) on every text: "
                  + ("PASS" if not problems else "FAIL"),
                  "no insurer/product names; every number copied from the profile: checked per text",
                  "template deterministic (built twice, identical): checked per session",
                  f"embedder == bundle manifest (model, dim{', revision' if expected_embed()['revision'] else ''}): PASS",
                  "smoke queries re-embedded == manifest smoke_test (same top-1, scores within 0.01): "
                  + ("not run" if not smoke["ran"] else "PASS" if not smoke["problems"] else "FAIL"),
                  "audit: " + ("not run (--no-store)" if not audit_after else
                               f"policy count {audit_after['policy_count']} == policy_ids.json "
                               f"{audit_after['policy_ids_json']} == manifest, zip sha256 == manifest and "
                               f"unchanged, user store separate: "
                               + ("PASS" if audit_after["ok"] else "FAIL")),
                  "top-3 preview per session: HUMAN CHECK (see run_log.json)"],
        "Known unknowns": warnings + [f"fallback: {f}" for f in FALLBACKS]
                          + ["HyDE wording is LLM-generated: the template path is the reproducible baseline"],
        "Next phase must not assume": [
            "the HyDE text is ever a real policy: it states visitor needs only",
            "path == 'llm': quota, timeout or invalid output gives 'template' (check the path and reason fields)",
            "user_hyde_queries persists: it lives in /content and is lost when the runtime resets",
            "store_hyde_async has finished when the response is sent: call flush_stores() before reading it back"],
    }, worker=W)
    return 0 if status.startswith("PASS") else 1


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
