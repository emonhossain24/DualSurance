"""DualSurance - Phase 6 - phase6_eval.py

Offline evaluation of DualSurance v2 (S5) against six baselines on 30 frozen scenarios, labelled blind by experts.

  python run.py phase6 --mode draft [--refreeze] [--experts E1,E2,E3]   freeze scenarios, blind expert workbooks + packets
  python run.py phase6 --mode tune  [--allow-cpu]                       alpha/beta on the dev labels -> bundle/weights.json (D)
  python run.py phase6 --mode run   [--allow-cpu] [--fresh]             S1-S7 + S5 ablations -> runs/system_runs.csv
  python run.py phase6 --mode validate                                  check returned workbooks, agreement
  python run.py phase6 --mode final                                     labels -> metrics, statistics, report, HANDOFF 6

Rules kept here: the live engine is never patched (every ablation is rebuilt from the Engine's building blocks in
score_variant, and score_variant with default options must equal Engine.recommend); no expert data is ever made up;
every default taken because the design doc is silent is printed and logged as a fallback.
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import io
import json
import math
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import time
import traceback
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np

import config as C
import handoff
import llm
import phase2_index as P2
import phase3_filter as F
import phase4_hyde as P4
import phase5_rank as R

PHASE6 = "phase6"
MODES = ("draft", "tune", "run", "validate", "final", "import")
K = 3
SEED = 42
N_BOOT = 1000

# ---------------------------------------------------------------------------- paths (config.EVAL_SUBDIRS)
EV = C.EVAL_SUBDIRS
SCEN_DIR, LABELS_DIR, RUNS_DIR, REPORTS_DIR = EV["scenarios"], EV["labels"], EV["runs"], EV["reports"]
DEV_DIR = Path(getattr(C, "EVAL_DEV_DIR", C.EVAL_DIR / "dev"))
SCEN_CSV = SCEN_DIR / "scenarios.csv"
SCEN_SHA = SCEN_DIR / "scenarios.sha256"
FORMS_DIR, PACKETS_DIR, RETURNS_DIR = LABELS_DIR / "forms", LABELS_DIR / "packets", LABELS_DIR / "returns"
ADJ_CSV, TO_ADJ_CSV, VALIDATE_STATE = LABELS_DIR / "adjudication.csv", LABELS_DIR / "to_adjudicate.csv", \
    LABELS_DIR / "validate_state.json"
SYSTEM_RUNS, RUN_META, PARTIAL = RUNS_DIR / "system_runs.csv", RUNS_DIR / "run_meta.json", RUNS_DIR / "partial.jsonl"
WEIGHTS_LOCK = RUNS_DIR / "weights_lock.json"
WEIGHTS_JSON = Path(getattr(C, "WEIGHTS_JSON", C.BUNDLE_DIR / "weights.json"))
CACHE6 = C.CACHE_DIR / PHASE6 / C.WORKER

# ---------------------------------------------------------------------------- design-doc inputs (section 12)
# Expert validation section: EMPTY in the prompt -> defaults below, logged as fallbacks by doc_fallbacks().
DOC_EXPERTS: list[str] | None = None
DOC_SCALE: dict[int, str] | None = None
DOC_INSTRUCTIONS: str | None = None
DOC_DEV_LABEL_COLUMNS: list[str] | None = None
DOC_CLAIM_PENALTY_ABLATION: bool | None = None
DEFAULT_EXPERTS = ["E1", "E2", "E3"]
DEFAULT_SCALE = {0: "unsuitable", 1: "marginal", 2: "suitable", 3: "ideal"}
DEFAULT_DEV_LABEL_COLUMNS = ["profile_id", "policy_id", "rel"]
DEFAULT_INSTRUCTIONS = (
    "For each person (one sheet per scenario), rate EVERY policy in the catalogue for that person on the 0-3 scale. "
    "Judge only from the person's answers and the verified facts in the 'catalogue' sheet and the brochures in your "
    "packet. A policy the person cannot join (age, term or child-plan rules) is 0. If no policy in the catalogue is "
    "suitable for the person, type x in the 'no_suitable_policy' cell. Use the comment column for anything unclear. "
    "Work alone: do not discuss scenarios with the other experts until all workbooks are returned.")
# doc 7.5 purpose -> section weights (sections 1-11 as numbered in the summaries); filled in the prompt (v3).
DOC75_TABLE = {
    "protection": [1, 1, 1, 2, 1, 1, 1, 1, 1, 1, 2],
    "education":  [1, 1, 1, 1, 1, 1, 3, 1, 1, 1, 2],
    "savings":    [1, 1, 1, 1, 2, 1, 1, 1, 1, 1, 2],
    "retirement": [1, 1, 1, 1, 2, 1, 2, 1, 1, 1, 2],
    "health":     [1, 1, 1, 1, 1, 3, 1, 1, 1, 1, 2],
}

SCENARIO_COLUMNS = ["scenario_id", "scenario_version", "group", "age", "monthly_income_bdt", "monthly_family_cost_bdt",
                    "num_dependents", "children_ages", "monthly_budget_bdt", "purposes", "occupation_type", "tobacco",
                    "loans_bdt", "existing_cover_bdt", "education_cost_bdt", "years_to_education", "preferred_term_yrs",
                    "wants_health", "ongoing_condition", "islamic_pref", "payment_mode_pref", "consent",
                    "scenario_notes"]
META_COLUMNS = ("scenario_id", "profile_id", "scenario_version", "group", "scenario_notes")
INT_FIELDS = ("age", "num_dependents", "years_to_education", "preferred_term_yrs")
MONEY_FIELDS = ("monthly_income_bdt", "monthly_family_cost_bdt", "monthly_budget_bdt", "loans_bdt",
                "existing_cover_bdt", "education_cost_bdt")
BOOL_FIELDS = ("tobacco", "wants_health", "consent")
JSON_FIELDS = ("children_ages", "purposes")
GROUP_SIZES = {"young_single": 4, "newly_married": 4, "parents": 4, "mid_career_savers": 4, "near_age_limits": 4,
               "health": 4, "retirement": 3, "conflicting_or_missing": 3}
# v3 = the expert's own scenario set (2026-12-09): his group mix is kept as he designed it
GROUP_SIZES_BY_VERSION = {"v1": GROUP_SIZES, "v2": GROUP_SIZES,
                          "v3": {"young_single": 3, "newly_married": 1, "parents": 8, "mid_career_savers": 5,
                                 "near_age_limits": 4, "health": 5, "retirement": 1, "conflicting_or_missing": 3}}

# Phase 3 on the real bundle (checked 2026-12-06): candidates per scenario and relaxed rules. run refuses if the live
# filter differs. v1 = the AI-made file; v2 = the coverage revision. Add a version here before using a new file.
PHASE3_EXPECTED = {
    "v1": {"n": {"001": 6, "002": 5, "003": 11, "004": 6, "005": 5, "006": 9, "007": 12, "008": 4, "009": 9, "010": 5,
                 "011": 3, "012": 18, "013": 12, "014": 13, "015": 13, "016": 15, "017": 13, "018": 3, "019": 2,
                 "020": 0, "021": 13, "022": 8, "023": 13, "024": 9, "025": 20, "026": 7, "027": 3, "028": 9,
                 "029": 17, "030": 8},
           "relaxed": {"007": ["payment_mode", "term"], "011": ["payment_mode", "term"], "012": ["term"],
                       "015": ["payment_mode"], "017": ["term"], "025": ["term", "purpose"],
                       "029": ["term", "budget", "purpose"], "030": ["payment_mode"]}},
    "v2": {"n": {"001": 5, "002": 5, "003": 11, "004": 7, "005": 5, "006": 9, "007": 12, "008": 4, "009": 9, "010": 5,
                 "011": 3, "012": 18, "013": 12, "014": 13, "015": 13, "016": 15, "017": 13, "018": 3, "019": 2,
                 "020": 0, "021": 13, "022": 8, "023": 13, "024": 3, "025": 20, "026": 7, "027": 3, "028": 13,
                 "029": 17, "030": 8},
           "relaxed": {"007": ["payment_mode", "term"], "011": ["payment_mode", "term"], "012": ["term"],
                       "015": ["payment_mode"], "017": ["term"], "025": ["term", "purpose"], "028": ["term"],
                       "029": ["term", "budget", "purpose"], "030": ["payment_mode"]}},
    "v3": {"n": {"001": 5, "002": 5, "003": 7, "004": 8, "005": 5, "006": 5, "007": 6, "008": 6, "009": 12, "010": 4,
                 "011": 3, "012": 4, "013": 7, "014": 11, "015": 8, "016": 3, "017": 2, "018": 0, "019": 5,
                 "020": 3, "021": 6, "022": 6, "023": 11, "024": 5, "025": 4, "026": 4, "027": 4, "028": 5,
                 "029": 6, "030": 5},
           "relaxed": {"001": ["payment_mode"], "002": ["payment_mode"], "005": ["payment_mode"],
                       "017": ["term", "budget", "purpose"]}},
}

DEFAULT_OPTIONS = {"sections": True, "section_table": "engine", "drop_unknown": True, "hyde_header": False,
                   "use_struct": True, "claim_penalty": 0.0, "diversity": True, "lexical": "engine"}
CLAIM_PENALTY_BELOW_PCT = 40.0
S5_ABLATIONS = ("eqSec", "noSec", "noLex", "noStruct", "unknown", "otherMode", "header", "noDiv", "claim")
AI_DRAFTS_CSV = LABELS_DIR / "ai_drafts.csv"
LABEL_SOURCE = LABELS_DIR / "label_source.json"   # written by --mode import: where the expert scores came from
DRAFT_HEADERS = ("policy_id", "policy_name", "insurer", "AI draft (0-3)", "AI reason", "rel (0-3)", "comment")
PLAIN_HEADERS = ("policy_id", "policy_name", "insurer", "rel (0-3)", "comment")
BLIND_TEXT = "(no draft: score this one yourself)"
RETEST_N = 5
DRAFT_INSTRUCTIONS = (
    "AI-ASSISTED LABELLING. Each policy row shows a DRAFT score and a one-line reason written by an AI (Claude). The "
    "yellow 'rel (0-3)' column is pre-filled with the draft. Please check EVERY row against the person's answers and the "
    "facts: if you agree, leave it; if you disagree, overwrite it with your own score and, if you can, say why in "
    "'comment'. About 1 row in 10 has no draft ('" + BLIND_TEXT + "') and an empty 'rel' cell: score those yourself "
    "without help. Your final scores, not the drafts, are used in the evaluation, and the report states that the scores "
    "were AI-drafted and expert-checked.")


def min_experts() -> int:
    return int(getattr(C, "PHASE6_MIN_EXPERTS", 2))


def is_retest(p: Path) -> bool:
    return p.stem.endswith("_retest")


RUN_COLUMNS = ["system", "ablation", "scenario_id", "group", "rank", "policy_id", "variant_id", "score", "status",
               "mandatory_violation", "latency_ms", "hyde_path", "gemini_calls", "error"]
NOT_AVAILABLE_LEX = "not available (lexical off)"

FALLBACKS: list[str] = []


def note_fallback(msg: str) -> None:
    if msg not in FALLBACKS:
        FALLBACKS.append(msg)
        print(f"[phase6] FALLBACK: {msg}")


def say(msg: str) -> None:
    print(f"[phase6] {msg}", flush=True)


def _rel(p: Path | str) -> str:
    try:
        return str(Path(p).resolve().relative_to(C.ROOT.resolve()))
    except ValueError:
        return str(p)


def sha256_file(p: Path) -> str:
    return llm.sha256_file(Path(p))


def sha256_text(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


class Refuse(RuntimeError):
    """A precondition failed: the mode stops before doing any work (exit code 3)."""


def doc_fallbacks() -> dict:
    """Section 12 inputs: the doc value if pasted, else the stated default (logged, never silent)."""
    if DOC_EXPERTS is None:
        note_fallback(f"doc expert section empty: {len(DEFAULT_EXPERTS)} experts {DEFAULT_EXPERTS}")
    if DOC_SCALE is None:
        note_fallback(f"doc 0-3 scale wording empty: {DEFAULT_SCALE}")
    if DOC_INSTRUCTIONS is None:
        note_fallback("doc instructions to experts empty: Phase 6 default instructions used")
    if DOC_DEV_LABEL_COLUMNS is None:
        note_fallback(f"doc dev label format empty: {DEFAULT_DEV_LABEL_COLUMNS}")
    if DOC_CLAIM_PENALTY_ABLATION is None:
        note_fallback("doc claim-penalty answer empty: S5c runs as an extra ablation only (never the main S5)")
    return {"experts": DOC_EXPERTS or DEFAULT_EXPERTS, "scale": DOC_SCALE or DEFAULT_SCALE,
            "instructions": DOC_INSTRUCTIONS or DEFAULT_INSTRUCTIONS,
            "dev_label_columns": DOC_DEV_LABEL_COLUMNS or DEFAULT_DEV_LABEL_COLUMNS,
            "claim_ablation": True if DOC_CLAIM_PENALTY_ABLATION is None else bool(DOC_CLAIM_PENALTY_ABLATION)}


# ============================================================================ 1. scenarios
def _parse_bool(v: str, where: str) -> bool:
    s = v.strip().lower()
    if s not in ("true", "false"):
        raise ValueError(f"{where}: boolean must be true/false, got {v!r}")
    return s == "true"


def parse_row(row: dict, id_col: str, line: int) -> tuple[dict, dict]:
    """One CSV row -> (meta, UserProfile kwargs). Empty cell = field not given (dropped, so the default applies)."""
    meta = {k: (row.get(k) or "").strip() for k in META_COLUMNS if k in row}
    sid = meta.get(id_col, "")
    if not sid:
        raise ValueError(f"row {line}: {id_col} is empty")
    d: dict[str, Any] = {}
    for k, raw in row.items():
        if k in META_COLUMNS or k is None:
            continue
        v = (raw or "").strip()
        if v == "":
            continue
        where = f"row {line} ({id_col} {sid}) field {k}"
        try:
            if k in JSON_FIELDS:
                d[k] = json.loads(v)
                if not isinstance(d[k], list):
                    raise ValueError("not a JSON list")
            elif k in INT_FIELDS:
                f = float(v)
                if not f.is_integer():
                    raise ValueError(f"not a whole number: {v}")
                d[k] = int(f)
            elif k in MONEY_FIELDS:
                d[k] = float(v)
            elif k in BOOL_FIELDS:
                d[k] = _parse_bool(v, where)
            else:
                d[k] = v
        except (ValueError, TypeError) as e:
            raise ValueError(f"{where}: {e}") from None
    return meta, d


def load_profiles(path: Path, id_col: str = "scenario_id") -> list[dict]:
    """[{id, version, group, notes, profile(UserProfile), raw}] with row/field errors; ids stay strings."""
    import csv
    if not Path(path).exists():
        raise Refuse(f"{_rel(path)} not found")
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f, restval="")
        cols = reader.fieldnames or []
        rows = list(reader)
    want = [id_col if c == "scenario_id" else c for c in SCENARIO_COLUMNS]
    if cols != want:
        raise Refuse(f"{_rel(path)}: columns differ from the scenario format (missing "
                     f"{[c for c in want if c not in cols]}, extra {[c for c in cols if c not in want]}, or out of order)")
    out, errors = [], []
    for line, row in enumerate(rows, 2):
        try:
            meta, d = parse_row(row, id_col, line)
            prof = F.UserProfile(**d)
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if hasattr(e, "errors"):
                msg = "; ".join(f"field {'.'.join(map(str, x.get('loc') or ())) or '(cross-field)'}: {x.get('msg')}"
                                for x in e.errors())
            errors.append(f"row {line} ({id_col} {row.get(id_col)!r}): {msg}")
            continue
        out.append({"id": meta[id_col], "version": meta.get("scenario_version", ""), "group": meta.get("group", ""),
                    "notes": meta.get("scenario_notes", ""), "profile": prof, "raw": d})
    ids = [r["id"] for r in out]
    dup = sorted(k for k, n in Counter(ids).items() if n > 1)
    if dup:
        errors.append(f"duplicate {id_col}: {dup}")
    vers = sorted({r["version"] for r in out})
    if len(vers) > 1:
        errors.append(f"more than one scenario_version: {vers}")
    if errors:
        raise Refuse(f"{_rel(path)}: " + " | ".join(errors))
    return out


def check_groups(scen: list[dict]) -> list[str]:
    got = Counter(s["group"] for s in scen)
    sizes = GROUP_SIZES_BY_VERSION.get(scen[0]["version"] if scen else "", GROUP_SIZES)
    return [f"group {g}: {got.get(g, 0)} rows (expected {n})" for g, n in sizes.items() if got.get(g, 0) != n] + \
        [f"unknown group {g}" for g in got if g not in sizes]


def phase3_table(scen: list[dict]) -> dict:
    out = {}
    for s in scen:
        res = F.hard_filter(s["profile"])
        out[s["id"]] = {"n": len(res.eligible_ids) + len(res.unverified_ids), "eligible": list(res.eligible_ids),
                        "unverified": list(res.unverified_ids), "relaxed": list(res.relaxed_rules)}
    return out


def check_phase3(scen: list[dict], table: dict) -> list[str]:
    ver = scen[0]["version"]
    exp = PHASE3_EXPECTED.get(ver)
    if exp is None:
        return [f"scenario_version {ver!r} has no PHASE3_EXPECTED entry in phase6_eval.py: add its Phase 3 counts "
                f"(candidates per scenario and relaxed rules) after checking them"]
    probs = []
    for sid, t in table.items():
        if exp["n"].get(sid) != t["n"]:
            probs.append(f"{sid}: {t['n']} candidates, expected {exp['n'].get(sid)}")
        if exp["relaxed"].get(sid, []) != t["relaxed"]:
            probs.append(f"{sid}: relaxed {t['relaxed']}, expected {exp['relaxed'].get(sid, [])}")
    if set(exp["n"]) != set(table):
        probs.append(f"scenario ids differ from PHASE3_EXPECTED[{ver}]")
    return probs


def normalized_key(p) -> tuple:
    d = p.model_dump(mode="json")
    return tuple(sorted((k, json.dumps(v, sort_keys=True)) for k, v in d.items()))


def overlap_check(dev: list[dict], test: list[dict]) -> tuple[list[str], list[str]]:
    """(errors: dev profile equal to a test scenario, warnings: near duplicates)."""
    errs, warns = [], []
    tkeys = {normalized_key(t["profile"]): t["id"] for t in test}
    for d in dev:
        k = normalized_key(d["profile"])
        if k in tkeys:
            errs.append(f"dev {d['id']} equals test scenario {tkeys[k]}")
            continue
        for t in test:
            a, b = d["profile"], t["profile"]
            if a.age == b.age and a.purposes == b.purposes and a.children_ages == b.children_ages and \
                    abs(a.monthly_budget_bdt - b.monthly_budget_bdt) <= 0.10 * max(a.monthly_budget_bdt, b.monthly_budget_bdt):
                warns.append(f"dev {d['id']} is a near duplicate of test {t['id']} (age, purposes, children, budget ±10%)")
    return errs, warns


def scenario_sha() -> str:
    return sha256_file(SCEN_CSV)


def frozen_ok() -> tuple[bool, str]:
    if not SCEN_SHA.exists():
        return False, f"{_rel(SCEN_SHA)} missing: run --mode draft first"
    want = SCEN_SHA.read_text(encoding="utf-8").split()[0]
    got = scenario_sha()
    return want == got, f"scenarios.csv sha256 {got[:12]} vs frozen {want[:12]}"


# ============================================================================ 2. plain-words profile (S2, S3, workbooks)
OCC_WORDS = {"government": "government employee", "private_salaried": "private-sector salaried employee",
             "business": "business owner", "self_employed": "self-employed person", "professional": "professional",
             "daily_wage": "daily wage worker", "homemaker": "homemaker", "student": "student", "retired": "retired person",
             "other": "person in another occupation"}
PURPOSE_WORDS = {"protection": "protect the family if they die", "education": "save for children's education",
                 "savings": "build savings", "retirement": "retirement income (pension)",
                 "health": "health and hospital cover"}
MODE_WORDS = {"monthly": "monthly", "quarterly": "quarterly", "half_yearly": "half-yearly", "yearly": "yearly",
              "single": "a single one-time premium"}


def _bdt(x: float | None) -> str:
    return "not given" if x is None else f"{R.group_bdt(x)} BDT"


def profile_lines(p) -> list[tuple[str, str]]:
    """The profile in plain words, one (label, value) per answer. Never uses scenario_notes or computed values."""
    kids = ", ".join(map(str, p.children_ages)) if p.children_ages else "none"
    goals = PURPOSE_WORDS[p.purposes[0]] + (f"; second goal: {PURPOSE_WORDS[p.purposes[1]]}" if len(p.purposes) > 1 else "")
    tob = {True: "yes", False: "no", None: "not answered"}[p.tobacco]
    cond = {"yes": "yes", "no": "no", "prefer_not": "prefers not to say", None: "not answered"}[p.ongoing_condition]
    isl = {"yes": "Islamic (takaful) plan only", "no": "does not want an Islamic plan", "any": "no preference"}[p.islamic_pref]
    return [("Age", f"{p.age} years"),
            ("Work", OCC_WORDS.get(p.occupation_type or "", "not answered")),
            ("Tobacco use", tob),
            ("Monthly take-home income", _bdt(p.monthly_income_bdt)),
            ("Household spending per month", _bdt(p.monthly_family_cost_bdt)),
            ("People who depend on this income", str(p.num_dependents)),
            ("Children's ages", kids),
            ("Outstanding loans", _bdt(p.loans_bdt)),
            ("Life cover already held", _bdt(p.existing_cover_bdt)),
            ("Main goal", goals),
            ("Expected higher-education cost (today's money)", _bdt(p.education_cost_bdt)),
            ("Years until education money is needed", "not given" if p.years_to_education is None else str(p.years_to_education)),
            ("Can pay for insurance per month", _bdt(p.monthly_budget_bdt)),
            ("Policy term wanted", "not given" if p.preferred_term_yrs is None else f"{p.preferred_term_yrs} years"),
            ("Wants health / critical-illness / hospital cover", "yes" if p.wants_health else "no"),
            ("Ongoing medical condition", cond),
            ("Shariah-compliant plan", isl),
            ("Preferred way to pay", MODE_WORDS.get(p.payment_mode_pref or "", "no preference"))]


def profile_text(p) -> str:
    """S2/S3 query: one deterministic plain-English paragraph of the profile fields (not HyDE, not need_document)."""
    return " ".join(f"{label}: {value}." for label, value in profile_lines(p))


# ============================================================================ 3. lexical (section 2.3)
def sparse_from_token_weights(input_ids, weights, special_ids: set[int]) -> dict[str, float]:
    """BGEM3FlagModel._process_token_weights: max weight per token id, special tokens and weights <= 0 dropped."""
    out: dict[str, float] = {}
    for tid, w in zip(np.asarray(input_ids).tolist(), np.asarray(weights, dtype=np.float64).tolist()):
        if tid in special_ids or w <= 0:
            continue
        k = str(int(tid))
        if w > out.get(k, 0.0):
            out[k] = float(w)
    return out


def lexical_match(a: dict, b: dict) -> float:
    """BGEM3FlagModel.compute_lexical_matching_score: sum over shared tokens of a[t] * b[t]."""
    return float(sum(w * b[t] for t, w in a.items() if t in b))


class Lexical:
    """Phase 6's own BGE-M3 sparse signal (the live engine's _load_lexical is not changed).
    method: 'a' (sparse head without FlagEmbedding), 'b' (FlagEmbedding in a separate Python), or 'c' (off)."""

    def __init__(self) -> None:
        self.method, self.available, self.status, self.checks = "c", False, "not tried", {}
        self.policy: dict[str, dict] = {}
        self._enc = None

    def load(self, engine) -> "Lexical":
        errs = []
        try:
            self._enc = self._load_a(engine)
            self.method = "a"
        except Exception as e:  # noqa: BLE001
            errs.append(f"(a) {type(e).__name__}: {R._short(e, 160)}")
            flag_py = os.environ.get("PHASE6_FLAG_PYTHON", "").strip()
            if flag_py:
                try:
                    self._enc = self._load_b(engine, flag_py)
                    self.method = "b"
                except Exception as e2:  # noqa: BLE001
                    errs.append(f"(b) {type(e2).__name__}: {R._short(e2, 160)}")
            else:
                errs.append("(b) not tried: PHASE6_FLAG_PYTHON (a separate Python with FlagEmbedding) not set")
        if self._enc is None:
            self.method, self.available = "c", False
            self.status = "off: " + "; ".join(errs)
            note_fallback(f"Phase 6 lexical signal {NOT_AVAILABLE_LEX}: {self.status}")
            return self
        try:
            texts = {pid: engine.lexical_text(pid) for pid in engine.policy_ids}
            self.policy = self._policy_weights(engine, texts)
            self.checks = self._self_check(list(texts.values())[:5])
            bad = [k for k, v in self.checks.items() if v is False]
            if bad:
                raise RuntimeError(f"sparse weights failed checks {bad}")
            self.available = True
            self.status = f"on (method {self.method})"
        except Exception as e:  # noqa: BLE001
            self.method, self.available, self._enc = "c", False, None
            self.status = f"off: {self.method} loaded but failed: {type(e).__name__}: {R._short(e, 200)}"
            note_fallback(f"Phase 6 lexical signal {NOT_AVAILABLE_LEX}: {self.status}")
        say(f"lexical: {self.status}")
        return self

    # (a) the BGE-M3 sparse head on the already-loaded SentenceTransformer (same weights as the dense vectors)
    def _load_a(self, engine):
        import torch
        from huggingface_hub import snapshot_download
        st = P2.load_embedder()
        tm = st[0]
        tok = tm.tokenizer
        model = getattr(tm, "auto_model", None) or getattr(tm, "model")
        path = Path(snapshot_download(C.EMBED_MODEL, revision=engine.embed_revision, cache_dir=str(C.HF_MODELS_DIR),
                                      allow_patterns=["sparse_linear.pt"]))
        if path.name != engine.embed_revision:
            raise RuntimeError(f"snapshot {path.name} is not the pinned revision {engine.embed_revision}")
        dev = next(model.parameters()).device
        sd = torch.load(path / "sparse_linear.pt", map_location=dev)
        lin = torch.nn.Linear(model.config.hidden_size, 1).to(dev)
        lin.load_state_dict(sd)
        lin.eval()
        special = {i for i in (tok.cls_token_id, tok.eos_token_id, tok.pad_token_id, tok.unk_token_id) if i is not None}

        def enc(texts: list[str]) -> list[dict]:
            out = []
            with engine._embed_lock, torch.no_grad():
                for i in range(0, len(texts), 8):
                    batch = tok(texts[i:i + 8], padding=True, truncation=True, max_length=C.EMBED_MAX_LEN,
                                return_tensors="pt").to(dev)
                    h = model(**batch, return_dict=True).last_hidden_state
                    w = torch.relu(lin(h.float())).squeeze(-1)
                    ids, ww, mask = batch["input_ids"].cpu().numpy(), w.cpu().numpy(), batch["attention_mask"].cpu().numpy()
                    for b in range(ids.shape[0]):
                        m = mask[b].astype(bool)
                        out.append(sparse_from_token_weights(ids[b][m], ww[b][m], special))
            return out
        self.special = special
        return enc

    # (b) FlagEmbedding in a separate interpreter (never changes this process's packages)
    def _load_b(self, engine, python: str):
        script = ("import json,sys\nfrom FlagEmbedding import BGEM3FlagModel\nm=BGEM3FlagModel(sys.argv[1],use_fp16=False)\n"
                  "t=json.load(open(sys.argv[2]))\no=m.encode(t,return_dense=False,return_sparse=True,"
                  f"return_colbert_vecs=False,max_length={C.EMBED_MAX_LEN})\n"
                  "json.dump([{str(k):float(v) for k,v in w.items()} for w in o['lexical_weights']],open(sys.argv[3],'w'))\n")
        from huggingface_hub import snapshot_download
        path = snapshot_download(C.EMBED_MODEL, revision=engine.embed_revision, cache_dir=str(C.HF_MODELS_DIR))
        CACHE6.mkdir(parents=True, exist_ok=True)

        def enc(texts: list[str]) -> list[dict]:
            src, dst, prog = CACHE6 / "flag_in.json", CACHE6 / "flag_out.json", CACHE6 / "flag_run.py"
            src.write_text(json.dumps(texts), encoding="utf-8")
            prog.write_text(script, encoding="utf-8")
            subprocess.run([python, str(prog), str(path), str(src), str(dst)], check=True, timeout=1800)
            return json.loads(dst.read_text(encoding="utf-8"))
        enc(["warm-up"])
        return enc

    def _policy_weights(self, engine, texts: dict[str, str]) -> dict[str, dict]:
        path = CACHE6 / f"lexical_{self.method}_{str(engine.catalogue_version)[:12]}_{str(engine.embed_revision)[:12]}.json"
        old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        todo = [p for p in texts if (old.get(p) or {}).get("sha256") != sha256_text(texts[p])]
        if todo:
            for p, w in zip(todo, self._enc([texts[p] for p in todo])):
                old[p] = {"sha256": sha256_text(texts[p]), "weights": w}
            C.atomic_write_json(path, {p: old[p] for p in texts})
        return {p: old[p]["weights"] for p in texts}

    def _self_check(self, texts: list[str]) -> dict:
        a, b = self._enc(texts), self._enc(texts)
        nonneg = all(v >= 0 for w in a for v in w.values())
        special = getattr(self, "special", set())
        no_special = all(int(k) not in special for w in a for k in w)
        drift = max((abs(x.get(k, 0) - y.get(k, 0)) for x, y in zip(a, b) for k in set(x) | set(y)), default=0.0)
        return {"non_negative": nonneg, "no_special_tokens": no_special, "stable_max_diff": round(drift, 8),
                "stable": drift < 1e-4, "nonempty": all(len(w) > 0 for w in a),
                "verified_against_flagembedding": "not run (needs PHASE6_FLAG_PYTHON)" if self.method == "a" else "n/a"}

    def verify_with(self, engine, python: str, tol: float = 1e-3) -> dict:
        """Method (a) against FlagEmbedding (fp32) in a SEPARATE interpreter on 5 policy texts."""
        if not self.available or self.method != "a":
            return {"run": False, "reason": f"method {self.method}"}
        texts = [engine.lexical_text(p) for p in engine.policy_ids[:5]]
        ref = self._load_b(engine, python)(texts)
        mine = self._enc(texts)
        diff = max((abs(a.get(k, 0.0) - b.get(k, 0.0)) for a, b in zip(mine, ref) for k in set(a) | set(b)), default=0.0)
        same = all(set(a) == set(b) for a, b in zip(mine, ref))
        out = {"run": True, "texts": 5, "max_abs_weight_diff": round(diff, 6), "same_token_sets": same,
               "pass": diff < tol and same}
        self.checks["verified_against_flagembedding"] = out
        say(f"lexical (a) vs FlagEmbedding: {out}")
        return out

    def weights(self, text: str) -> dict:
        return self._enc([text])[0]


_LEX: Lexical | None = None


def get_lexical(engine, want: bool = True) -> Lexical:
    global _LEX
    if _LEX is None:
        _LEX = Lexical().load(engine) if want else Lexical()
    return _LEX


# ============================================================================ 4. score_variant (all ablations)
class Ctx:
    """Everything one profile needs, computed once and shared by S1-S7 and every ablation."""

    def __init__(self, engine, profile, sid: str = ""):
        self.engine, self.sid = engine, sid
        self.prof = R._as_profile(profile)
        self.res = F.hard_filter(self.prof)
        self.cands = list(self.res.eligible_ids) + list(self.res.unverified_ids)
        self.hyde: dict[str, dict] = {}
        self.q: dict[str, dict] = {}
        self.base: dict[str, list[dict]] = {}
        self.header_vec: dict[str, np.ndarray] = {}
        self.gemini_calls: dict[str, int] = {}
        self.hyde_ms: dict[str, float] = {}
        self.qlex: dict[str, dict] = {}

    def get_hyde(self, mode: str) -> dict:
        if mode not in self.hyde:
            c0 = llm.stats().get("calls", 0)
            t0 = time.perf_counter()
            self.hyde[mode] = P4.hyde(self.res.normalized, use_llm=(mode == "llm"))
            self.hyde_ms[mode] = round((time.perf_counter() - t0) * 1000, 1)
            self.gemini_calls[mode] = llm.stats().get("calls", 0) - c0
        return self.hyde[mode]

    def get_q(self, mode: str) -> dict:
        if mode not in self.q:
            self.q[mode] = self.engine._query(self.get_hyde(mode), list(self.prof.purposes))
        return self.q[mode]

    def get_base(self, mode: str) -> list[dict]:
        """Engine._score rows at the engine's own weights: S_struct, status, variant, fit and v1 come from here."""
        if mode not in self.base:
            self.base[mode] = self.engine._score(self.cands, self.res, self.get_q(mode),
                                                 self.engine.resolve_weights(None), self.prof) if self.cands else []
        return self.base[mode]

    def get_header_vec(self, mode: str) -> np.ndarray:
        if mode not in self.header_vec:
            self.header_vec[mode] = self.engine.embed([self.get_hyde(mode)["text"]])[0]
        return self.header_vec[mode]

    def get_qlex(self, mode: str, lex: Lexical) -> dict:
        if mode not in self.qlex:
            q = self.get_q(mode)
            known = [s["body"] for s in q["sections"] if s["known"]]
            self.qlex[mode] = lex.weights(" ".join(known) or q["body"])
        return self.qlex[mode]


def mix_section_weights(table: dict[str, list[float]] | None, purposes: list[str], n: int) -> list[float]:
    """Engine.section_weights for any table (None = equal): primary : secondary = 2 : 1."""
    if table is None:
        return [1.0] * n
    cs = [R.PRIMARY_PURPOSE_WEIGHT, 1.0][:len(purposes)]
    tot = sum(cs)
    return [sum(c * [float(x) for x in table.get(p, [1.0] * n)][i] for c, p in zip(cs, purposes)) / tot
            for i in range(n)]


_UNKNOWN_VEC: dict[str, np.ndarray] = {}


def unknown_vec(engine, text: str) -> np.ndarray:
    """Vector of an unknown section body ('Not stated...' / 'Not specified...'), cached in cache/phase6/."""
    text = text or C.SUMMARY_NOT_STATED
    k = sha256_text(text)
    if k in _UNKNOWN_VEC:
        return _UNKNOWN_VEC[k]
    path = CACHE6 / f"unknown_sections_{str(engine.embed_revision)[:12]}.npz"
    store: dict[str, np.ndarray] = {}
    if path.exists():
        try:
            z = P2.load_npz(path)
            store = {a: b for a, b in zip(z["keys"].tolist(), z["vectors"])}
        except Exception:  # noqa: BLE001
            store = {}
    if k not in store:
        store[k] = engine.embed([text])[0]
        buf = io.BytesIO()
        np.savez(buf, keys=np.array(list(store), dtype=str), vectors=np.stack(list(store.values())).astype(np.float32),
                 revision=np.array(str(engine.embed_revision)))
        C.atomic_write_bytes(path, buf.getvalue())
    _UNKNOWN_VEC.update(store)
    return np.asarray(store[k], dtype=np.float32)


def resolve_weights(engine, override: dict | None, lexical_on: bool, use_struct: bool = True) -> dict:
    """lexical 'engine' -> exactly Engine.resolve_weights (beta rescaled away while the engine has no lexical);
    Phase 6 lexical on -> the requested alpha/beta unchanged."""
    if lexical_on:
        w = {**engine.base_weights, **{k: float(v) for k, v in (override or {}).items() if k in ("alpha", "beta")}}
        R._check_weights(w)
        out = {"alpha": w["alpha"], "beta": w["beta"], "requested": dict(w), "lexical_available": True, "rescaled": False}
        out["struct"] = round(1.0 - out["alpha"] - out["beta"], 10)
    else:
        out = dict(engine.resolve_weights(override))
    if not use_struct:
        s = out["alpha"] + out["beta"]
        if s <= 0:
            raise ValueError("use_struct=False needs alpha + beta > 0")
        out = {**out, "alpha": out["alpha"] / s, "beta": out["beta"] / s, "struct": 0.0, "struct_dropped": True}
    return out


def components(ctx: Ctx, mode: str, section_table: Any, opts: dict, lex: Lexical | None) -> list[dict]:
    """Per candidate: cosine, S_sem, S_lex, S_struct, unverified (one profile, one HyDE mode, one option set)."""
    engine = ctx.engine
    if not ctx.cands:
        return []
    q, base = ctx.get_q(mode), {r["policy_id"]: r for r in ctx.get_base(mode)}
    purposes = list(ctx.prof.purposes)
    n = len(engine.headings)
    if section_table == "engine":
        sw = engine.section_weights(purposes)
    else:
        sw = mix_section_weights(section_table, purposes, n)
    qvec = ctx.get_header_vec(mode) if opts["hyde_header"] else q["qvec"]
    q_unknown = {i: s["body"] for i, s in enumerate(q["sections"]) if not s["known"]}
    rows = []
    for pid in ctx.cands:
        cos = float(engine.vectors[engine.row_of[pid]] @ qvec)
        sec_cos: dict[int, float] = {}
        if opts["sections"]:
            num = den = 0.0
            for i, s in enumerate(engine.sections[pid]):
                if s["known"] and i in q["sec_vecs"]:
                    c = float(engine.section_vecs[f"{pid}|{i}"] @ q["sec_vecs"][i])
                elif not opts["drop_unknown"]:
                    pv = engine.section_vecs[f"{pid}|{i}"] if s["known"] else unknown_vec(engine, s["body"])
                    qv = q["sec_vecs"][i] if i in q["sec_vecs"] else unknown_vec(engine, q_unknown.get(i, ""))
                    c = float(pv @ qv)
                else:
                    continue
                num += sw[i] * c
                den += sw[i]
                sec_cos[i] = c
            s_sem = num / den if den > 0 else cos
        else:
            s_sem = cos
        b = base[pid]
        rows.append({"policy_id": pid, "variant_id": b["variant_id"], "company": b["company"], "status": b["status"],
                     "cosine": round(cos, 6), "S_sem": round(s_sem, 6), "S_struct": b["S_struct"],
                     "fit_score": b["fit_score"], "soft_passed": b["soft_passed"], "v1": b["v1"],
                     "lex_raw": None, "S_lex": None, "_sec_cos": sec_cos})
    if opts["lexical"] == "phase6" and lex is not None and lex.available:
        qw = ctx.get_qlex(mode, lex)
        for r in rows:
            r["lex_raw"] = lexical_match(qw, lex.policy[r["policy_id"]])
        raws = [r["lex_raw"] for r in rows]
        lo, hi = min(raws), max(raws)
        for r in rows:
            r["S_lex"] = round((r["lex_raw"] - lo) / (hi - lo), 6) if hi > lo else 1.0
    elif engine.lexical is not None and opts["lexical"] == "engine":
        for r in rows:
            r["lex_raw"] = base[r["policy_id"]]["lex_raw"]
            r["S_lex"] = base[r["policy_id"]]["S_lex"]
    return rows


def combine(rows: list[dict], w: dict, claim_penalty: float, claim_pct: dict[str, float | None]) -> None:
    for r in rows:
        lex = r["S_lex"] if r["S_lex"] is not None else 0.0
        f = w["alpha"] * r["S_sem"] + w["beta"] * lex + w["struct"] * r["S_struct"] \
            - R.UNVERIFIED_PENALTY * (r["status"] == "unverified")
        pen = 0.0
        if claim_penalty:
            pct = claim_pct.get(r["company"])
            if pct is not None and pct < CLAIM_PENALTY_BELOW_PCT:
                pen = claim_penalty
        r["claim_penalty"] = pen
        r["final"] = round(f - pen, 6)


def pick_top(rows: list[dict], diversity: bool) -> tuple[list[dict], list[dict]]:
    """Engine._recommend's ordering and diversity rule, unchanged."""
    order = sorted(rows, key=lambda s: (-s["final"], s["policy_id"]))
    top = order[:min(R.MAX_PICKS, len(order))]
    swaps = []
    if diversity and len(top) == R.MAX_PICKS and len({s["company"] for s in top}) == 1:
        other = next((s for s in order[R.MAX_PICKS:] if s["company"] != top[0]["company"]), None)
        if other is not None and other["final"] >= top[-1]["final"] - R.DIVERSITY_MARGIN:
            swaps.append({"out": top[-1]["policy_id"], "in": other["policy_id"]})
            top = top[:-1] + [other]
    return top, swaps


def claim_pcts(engine) -> dict[str, float | None]:
    out = {}
    for code in engine.companies:
        cb = engine.claim_badge(code)
        out[code] = float(cb["pct"]) if cb.get("available") else None
    return out


def score_variant(engine, profile, *, hyde_mode: str | None = None, weights: dict | None = None,
                  section_table: Any = "engine", options: dict | None = None, ctx: Ctx | None = None,
                  lexical: Lexical | None = None) -> dict:
    """S5 and every S5 ablation from the Engine's building blocks. Default options == Engine.recommend(session=False).
    section_table: 'engine' (the live table), None (equal weights) or {purpose: [11 weights]}."""
    opts = {**DEFAULT_OPTIONS, **(options or {})}
    unknown = set(opts) - set(DEFAULT_OPTIONS)
    if unknown:
        raise ValueError(f"unknown score_variant options {sorted(unknown)}")
    if "section_table" in (options or {}):
        section_table = opts["section_table"]
    mode = hyde_mode or engine.hyde_mode
    ctx = ctx or Ctx(engine, profile)
    t0 = time.perf_counter()
    if not ctx.cands:
        return {"status": "no_result", "picks": [], "candidates": [], "swaps": [], "hyde_path": None, "weights": None,
                "ms": round((time.perf_counter() - t0) * 1000, 2), "mode": mode}
    lex_on = opts["lexical"] == "phase6" and lexical is not None and lexical.available
    w = resolve_weights(engine, weights, lex_on, opts["use_struct"])
    rows = components(ctx, mode, section_table, opts, lexical)
    combine(rows, w, float(opts["claim_penalty"] or 0.0), claim_pcts(engine) if opts["claim_penalty"] else {})
    top, swaps = pick_top(rows, opts["diversity"])
    return {"status": "ok", "picks": top, "candidates": rows, "swaps": swaps, "weights": w, "mode": mode,
            "hyde_path": ctx.get_hyde(mode)["path"], "ms": round((time.perf_counter() - t0) * 1000, 2)}


def equality_check(engine, profiles: list[tuple[str, Any]], mode: str = "template") -> list[str]:
    """score_variant(defaults) must reproduce Engine.recommend(session=False): candidates, final within 1e-9, pick
    order (diversity swaps included), and S_sem / cosine per candidate."""
    probs = []
    for name, prof in profiles:
        live = engine.recommend(prof, hyde_mode=mode, session=False)
        mine = score_variant(engine, prof, hyde_mode=mode)
        lc = {c["policy_id"]: c for c in live.get("candidates", [])}
        mc = {c["policy_id"]: c for c in mine["candidates"]}
        if set(lc) != set(mc):
            probs.append(f"{name}: candidate sets differ {sorted(set(lc) ^ set(mc))}")
            continue
        for pid in lc:
            for k in ("final", "S_sem", "cosine", "S_struct"):
                if abs(lc[pid][k] - mc[pid][k]) > 1e-9:
                    probs.append(f"{name} {pid}: {k} live {lc[pid][k]} vs score_variant {mc[pid][k]}")
        lp, mp = [p["policy_id"] for p in live["picks"]], [p["policy_id"] for p in mine["picks"]]
        if lp != mp:
            probs.append(f"{name}: picks live {lp} vs score_variant {mp}")
    return probs


# ============================================================================ 5. systems S1-S7
def mandatory_pass(res) -> set[str]:
    """Policies with at least one variant that fails no mandatory rule (unknown counts as not failed)."""
    fails: dict[str, set] = defaultdict(set)
    seen: dict[str, set] = defaultdict(set)
    for r in res.decision_log:
        if r["rule"] in F.MANDATORY_RULES:
            seen[r["policy_id"]].add(r["variant_id"])
            if r["result"] == "fail":
                fails[r["policy_id"]].add(r["variant_id"])
    return {p for p, vs in seen.items() if vs - fails[p]}


def _status(ctx: Ctx, pid: str) -> str:
    if pid in ctx.res.eligible_ids:
        return "eligible"
    return "unverified" if pid in ctx.res.unverified_ids else "ineligible"


def _best_variant(ctx: Ctx, pid: str) -> str:
    return ctx.res.best_variant.get(pid) or (ctx.engine.by_policy.get(pid) or [""])[0]


def as_list(ctx: Ctx, ranked: list[tuple[str, float]], k: int = K) -> list[dict]:
    mp = mandatory_pass(ctx.res)
    return [{"rank": i, "policy_id": pid, "variant_id": _best_variant(ctx, pid), "score": round(float(s), 6),
             "status": _status(ctx, pid), "mandatory_violation": pid not in mp}
            for i, (pid, s) in enumerate(ranked[:k], 1)]


def soft_passed(ctx: Ctx, pid: str) -> int:
    vid = ctx.res.best_variant[pid]
    return sum(1 for rule in F.SOFT_RULE_ORDER if R._soft_result(ctx.res, pid, vid, rule) == "pass")


def run_s1(ctx: Ctx) -> list[dict]:
    rows = sorted(ctx.cands, key=lambda p: (-soft_passed(ctx, p), -(ctx.res.fit_scores.get(p) or 0.0), p))
    return as_list(ctx, [(p, soft_passed(ctx, p) + (ctx.res.fit_scores.get(p) or 0.0)) for p in rows])


_BM25: dict | None = None


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def bm25_index(engine) -> dict:
    global _BM25
    if _BM25 is None:
        from rank_bm25 import BM25Okapi
        ids = list(engine.policy_ids)
        docs = [_tokens(" ".join(s["body"] for s in engine.sections[p] if s["known"])) for p in ids]
        _BM25 = {"ids": ids, "bm25": BM25Okapi(docs)}
    return _BM25


def run_s2(ctx: Ctx) -> list[dict]:
    if not ctx.cands:
        return []
    idx = bm25_index(ctx.engine)
    scores = dict(zip(idx["ids"], idx["bm25"].get_scores(_tokens(profile_text(ctx.prof)))))
    return as_list(ctx, sorted(((p, float(scores[p])) for p in ctx.cands), key=lambda x: (-x[1], x[0])))


def run_s3(ctx: Ctx) -> list[dict]:
    if not ctx.cands:
        return []
    v = ctx.engine.embed([profile_text(ctx.prof)])[0]
    e = ctx.engine
    return as_list(ctx, sorted(((p, float(e.vectors[e.row_of[p]] @ v)) for p in ctx.cands), key=lambda x: (-x[1], x[0])))


def run_s4(ctx: Ctx, mode: str, header: bool = False) -> list[dict]:
    """HyDE without SQL: all 20 policies (analysis only). A pick that fails a mandatory rule is a violation."""
    e = ctx.engine
    v = ctx.get_header_vec(mode) if header else ctx.get_q(mode)["qvec"]
    return as_list(ctx, sorted(((p, float(e.vectors[e.row_of[p]] @ v)) for p in e.policy_ids), key=lambda x: (-x[1], x[0])))


S6_FACT_COLS = ("policy_name", "company_code", "policy_type", "is_islamic", "min_entry_age", "max_entry_age",
                "max_maturity_age", "min_term_yrs", "max_term_yrs", "allowed_terms", "payment_modes", "premium_source",
                "min_annual_premium_bdt", "min_sum_assured_bdt", "max_sum_assured_bdt", "death_benefit",
                "maturity_benefit", "survival_benefit_schedule", "has_health_cover", "has_critical_illness",
                "has_hospitalization", "has_child_education", "has_pension", "key_exclusions", "waiting_period_months")


def s6_model() -> str:
    m = (getattr(C, "PHASE6_S6_MODEL", "") or "").strip()
    return m or C.GEMINI_MODEL_FAST


def s6_prompt(ctx: Ctx) -> tuple[str, dict, list[str]]:
    V = F.db_cache()["variants"]
    vids = [ctx.res.best_variant[p] for p in ctx.cands]
    facts = [{"variant_id": v, **{c: V[v].get(c) for c in S6_FACT_COLS if V[v].get(c) is not None}} for v in vids]
    prof = "\n".join(f"- {a}: {b}" for a, b in profile_lines(ctx.prof))
    prompt = ("You are an independent life-insurance adviser in Bangladesh. Rank the candidate policies below for this "
              "person, best fit first. Use ONLY the verified facts given; a missing field means not stated.\n\n"
              f"PERSON:\n{prof}\n\nCANDIDATES (verified facts, JSON):\n{json.dumps(facts, ensure_ascii=False, indent=1)}\n\n"
              "Return JSON {\"ranking\": [variant_id, ...]} with every candidate variant_id exactly once, best first.")
    schema = {"type": "object", "properties": {"ranking": {"type": "array", "items": {"type": "string", "enum": vids}}},
              "required": ["ranking"]}
    return prompt, schema, vids


def run_s6(ctx: Ctx) -> tuple[list[dict], dict]:
    if not ctx.cands:
        return [], {"calls": 0}
    prompt, schema, vids = s6_prompt(ctx)
    c0 = llm.stats().get("calls", 0)
    out = llm.gemini_json(prompt, schema=schema, model=s6_model(), temperature=0.0)
    calls = llm.stats().get("calls", 0) - c0
    got = [str(x) for x in (out.get("ranking") or [])] if isinstance(out, dict) else []
    vid_to_pid = {ctx.res.best_variant[p]: p for p in ctx.cands}
    kept, dropped, seen = [], [], set()
    for v in got:
        if v in vid_to_pid and vid_to_pid[v] not in seen:
            kept.append(vid_to_pid[v])
            seen.add(vid_to_pid[v])
        else:
            dropped.append(v)
    missing = [vid_to_pid[v] for v in vids if vid_to_pid[v] not in seen]
    n = len(kept)
    return as_list(ctx, [(p, float(n - i)) for i, p in enumerate(kept)]), \
        {"calls": calls, "dropped_invented_or_repeated": dropped, "missing": missing, "model": s6_model()}


_RERANKER: Any = None
_RERANKER_STATUS = "not tried"


def get_reranker():
    global _RERANKER, _RERANKER_STATUS
    if _RERANKER is None and _RERANKER_STATUS == "not tried":
        try:
            import torch
            from sentence_transformers import CrossEncoder
            dev = "cuda" if torch.cuda.is_available() else "cpu"
            _RERANKER = CrossEncoder("BAAI/bge-reranker-v2-m3", device=dev, max_length=1024,
                                     cache_folder=str(C.HF_MODELS_DIR)) if "cache_folder" in \
                inspect.signature(CrossEncoder.__init__).parameters else \
                CrossEncoder("BAAI/bge-reranker-v2-m3", device=dev, max_length=1024)
            _RERANKER_STATUS = f"on ({dev})"
        except Exception as e:  # noqa: BLE001
            _RERANKER_STATUS = f"skipped: {type(e).__name__}: {R._short(e, 160)}"
            note_fallback(f"S7 reranker {_RERANKER_STATUS}")
    return _RERANKER


def run_s7(ctx: Ctx, s5: dict) -> list[dict] | None:
    rr = get_reranker()
    if rr is None:
        return None
    if not s5["candidates"]:
        return []
    body = ctx.get_q(s5["mode"])["body"]
    pids = [c["policy_id"] for c in s5["candidates"]]
    scores = rr.predict([(body, ctx.engine.lexical_text(p)) for p in pids])
    return as_list(ctx, sorted(zip(pids, map(float, scores)), key=lambda x: (-x[1], x[0])))


def s5_list(ctx: Ctx, out: dict) -> list[dict]:
    mp = mandatory_pass(ctx.res)
    return [{"rank": i, "policy_id": p["policy_id"], "variant_id": p["variant_id"], "score": p["final"],
             "status": p["status"], "mandatory_violation": p["policy_id"] not in mp} for i, p in enumerate(out["picks"], 1)]


# ============================================================================ 6. metrics
def dcg(gains: list[float]) -> float:
    return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(gains))


def ndcg_at_k(ranked: list[str], labels: dict[str, int], k: int = K) -> float:
    """Graded NDCG@k, gain 2^rel - 1; ideal from all labelled policies. NaN when no policy has rel > 0."""
    ideal = dcg(sorted(labels.values(), reverse=True)[:k])
    if ideal <= 0:
        return float("nan")
    return dcg([labels.get(p, 0) for p in ranked[:k]]) / ideal


def mrr(ranked: list[str], labels: dict[str, int], thr: int = 2) -> float:
    if not any(v >= thr for v in labels.values()):
        return float("nan")
    for i, p in enumerate(ranked[:K], 1):
        if labels.get(p, 0) >= thr:
            return 1.0 / i
    return 0.0


def hit(ranked: list[str], labels: dict[str, int], thr: int) -> float:
    if not any(v >= thr for v in labels.values()):
        return float("nan")
    return float(any(labels.get(p, 0) >= thr for p in ranked[:K]))


def recall(ranked: list[str], labels: dict[str, int], thr: int = 2) -> float:
    rel = [p for p, v in labels.items() if v >= thr]
    if not rel:
        return float("nan")
    return sum(1 for p in ranked[:K] if labels.get(p, 0) >= thr) / len(rel)


def precision(ranked: list[str], labels: dict[str, int], thr: int = 2) -> float:
    """Share of the SHOWN picks (never padded, so 1-3) that are relevant; NaN for an empty list."""
    shown = ranked[:K]
    if not shown:
        return float("nan")
    return sum(1 for p in shown if labels.get(p, 0) >= thr) / len(shown)


def round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


def bootstrap_ci(values: list[float], n: int = N_BOOT, seed: int = SEED) -> tuple[float, float, float]:
    v = np.array([x for x in values if not (isinstance(x, float) and math.isnan(x))], dtype=float)
    if len(v) == 0:
        return float("nan"), float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    means = rng.choice(v, size=(n, len(v)), replace=True).mean(axis=1)
    return float(v.mean()), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def holm(pvals: dict[str, float]) -> dict[str, float]:
    items = sorted(pvals.items(), key=lambda kv: kv[1])
    m, out, running = len(items), {}, 0.0
    for i, (k, p) in enumerate(items):
        adj = min(1.0, (m - i) * p)
        running = max(running, adj)
        out[k] = running
    return out


def krippendorff_alpha_ordinal(units: list[list[float | None]]) -> float:
    """Krippendorff's alpha, ordinal metric. units = one list of ratings per item (None = missing)."""
    vals = sorted({v for u in units for v in u if v is not None})
    if len(vals) < 2:
        return float("nan")
    idx = {v: i for i, v in enumerate(vals)}
    o = np.zeros((len(vals), len(vals)))
    for u in units:
        r = [v for v in u if v is not None]
        m = len(r)
        if m < 2:
            continue
        for a in range(m):
            for b in range(m):
                if a != b:
                    o[idx[r[a]], idx[r[b]]] += 1.0 / (m - 1)
    n_c = o.sum(axis=1)
    n = n_c.sum()
    if n <= 1:
        return float("nan")
    d = np.zeros_like(o)
    for c in range(len(vals)):
        for k in range(len(vals)):
            lo, hi = min(c, k), max(c, k)
            s = n_c[lo:hi + 1].sum() - (n_c[c] + n_c[k]) / 2.0
            d[c, k] = s ** 2
    do = (o * d).sum()
    de = (np.outer(n_c, n_c) * d).sum() / (n - 1)
    return float(1.0 - do / de) if de > 0 else float("nan")


def quadratic_kappa(a: list[int], b: list[int]) -> float:
    from sklearn.metrics import cohen_kappa_score
    if len(a) < 2:
        return float("nan")
    return float(cohen_kappa_score(a, b, labels=[0, 1, 2, 3], weights="quadratic"))


# ============================================================================ 7. catalogue facts (workbooks, packets)
def engine_lite():
    """Policies + links + claims from the bundle WITHOUT loading the embedder (draft needs no GPU): the same code the
    engine runs (Engine._load_policies, _load_links, claim_badge), on a light object."""
    from types import SimpleNamespace
    ns = SimpleNamespace()
    ns.policy_ids = json.loads((C.BUNDLE_DIR / "policy_ids.json").read_text(encoding="utf-8"))
    R.Engine._load_policies(ns)
    R.Engine._load_links(ns)
    con = F.load_db()
    ns.claims = [dict(r) for r in con.execute("SELECT * FROM claim_metrics")]
    ns.claims_source = "bundle/dualsurance.db claim_metrics"
    master = C.MASTER_DIR / "claim_metrics.csv"
    if not ns.claims and master.exists():
        ns.claims, ns.claims_source = C.read_csv(master), _rel(master)
    ns.claim_badge = lambda code: R.Engine.claim_badge(ns, code)
    return ns


def _pages(v: dict, *fields: str) -> str:
    pg = sorted({e["page"] for e in v["_ev"] if e["field"] in fields and e["page"]})
    return ", ".join(map(str, pg))


def catalogue_rows(lite, include_claims: bool) -> list[dict]:
    out = []
    for pid in lite.policy_ids:
        for vid in lite.by_policy[pid]:
            v = lite.variants[vid]
            row = R.Engine.compare_row(lite, v)
            lo, hi = v.get("min_entry_age"), v.get("max_entry_age")
            r = {"policy_id": pid, "variant_id": vid, "policy name": v.get("policy_name") or pid,
                 "insurer": R.company_name(v["company_code"]), "type": R.readable_type(v.get("policy_type")),
                 "entry ages": row["entry_age"]["text"] or "not stated",
                 "max maturity age": R._int_str(v.get("max_maturity_age")) or "not stated",
                 "terms": row["term"]["text"] or "not stated",
                 "payment modes": row["payment_modes"]["text"] or "not stated",
                 "death benefit": row["death_benefit"]["text"] or "not stated",
                 "maturity benefit": row["maturity_benefit"]["text"] or "not stated",
                 "health cover": row["health_cover"]["text"] or "not stated",
                 "exclusions": "; ".join(str(x) for x in (v["_lists"].get("key_exclusions") or [])) or
                               (v.get("pre_existing_rule") or "not stated"),
                 "premium source": v.get("premium_source") or "none",
                 "min annual premium (BDT)": R._int_str(v.get("min_annual_premium_bdt")),
                 "Islamic": {1: "yes", 0: "no"}.get(v.get("is_islamic"), "not stated"),
                 "brochure pages": "; ".join(f"{lbl} p.{pg}" for lbl, pg in (
                     ("entry ages", _pages(v, "min_entry_age", "max_entry_age")),
                     ("terms", _pages(v, "min_term_yrs", "max_term_yrs", "allowed_terms")),
                     ("payment modes", _pages(v, "payment_modes")), ("death benefit", _pages(v, "death_benefit")),
                     ("maturity benefit", _pages(v, "maturity_benefit")),
                     ("health", _pages(v, "has_health_cover", "has_critical_illness", "has_hospitalization")),
                     ("exclusions", _pages(v, "key_exclusions", "pre_existing_rule"))) if pg),
                 "official link": lite.product_url.get(pid) or lite.brochure_web.get(pid) or ""}
            if include_claims:
                cb = lite.claim_badge(v["company_code"])
                r["claims paid (share of claim money)"] = (f"{cb['pct']:.1f}% in {cb['year']} ({cb['source']}, as of "
                                                           f"{cb['as_of']})") if cb.get("available") else "not available"
            out.append(r)
    return out


# ============================================================================ 8. draft
def build_workbook(path: Path, expert: str, scen: list[dict], cat: list[dict], doc: dict, lite,
                   drafts: dict | None = None, blind: set | None = None, retest: bool = False) -> None:
    """drafts {(sid, pid): (rel, reason)}: adds the AI draft + reason columns and pre-fills 'rel' (blind items empty).
    retest=True: a re-rating sheet (no drafts, empty 'rel')."""
    blind = blind or set()
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill, Protection
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ins = wb.active
    ins.title = "instructions"
    ins["A1"], ins["B1"] = "DualSurance expert labelling", ""
    ins["A1"].font = Font(bold=True, size=14)
    ins["A2"], ins["B2"] = "expert_id", expert
    ins["A3"], ins["B3"] = "scenario_version", scen[0]["version"]
    ins["A4"], ins["B4"] = "scenarios_sha256", scenario_sha()
    ins["A6"] = "Scale (rel)"
    for i, (k, v) in enumerate(sorted(doc["scale"].items()), 7):
        ins[f"A{i}"], ins[f"B{i}"] = k, v
    ins["A12"], ins["B12"] = "Instructions", doc["instructions"]
    ins["B12"].alignment = Alignment(wrap_text=True, vertical="top")
    if drafts:
        ins["A14"], ins["B14"] = "AI drafts", DRAFT_INSTRUCTIONS
        ins["B14"].alignment = Alignment(wrap_text=True, vertical="top")
    if retest:
        ins["A14"], ins["B14"] = "Re-rating", (
            "These people appeared in your main form. Please score them again from scratch, WITHOUT looking at your "
            "earlier answers. This measures how consistent the scores are; it is normal for a few to differ.")
        ins["B14"].alignment = Alignment(wrap_text=True, vertical="top")
    ins["A5"], ins["B5"] = "form", "re-rating" if retest else ("AI-drafted, expert-checked" if drafts else "blind")
    ins.column_dimensions["A"].width, ins.column_dimensions["B"].width = 22, 110
    ins.protection.sheet = True
    yellow = PatternFill("solid", fgColor="FFF4CC")
    pol_ids = list(lite.policy_ids)
    for s in scen:
        ws = wb.create_sheet(f"S{s['id']}")
        ws["A1"] = f"Scenario {s['id']}"
        ws["A1"].font = Font(bold=True, size=13)
        r = 3
        for label, value in profile_lines(s["profile"]):
            ws.cell(r, 1, label)
            ws.cell(r, 2, value)
            r += 1
        r += 1
        ws.cell(r, 1, "no_suitable_policy")
        ws.cell(r, 2, "type x here if NO policy in the catalogue suits this person")
        c = ws.cell(r, 3)
        c.protection, c.fill = Protection(locked=False), yellow
        dv_x = DataValidation(type="list", formula1='"x"', allow_blank=True)
        ws.add_data_validation(dv_x)
        dv_x.add(c.coordinate)
        r += 2
        heads = DRAFT_HEADERS if drafts else PLAIN_HEADERS
        rel_col, com_col = heads.index("rel (0-3)") + 1, heads.index("comment") + 1
        for j, h in enumerate(heads, 1):
            ws.cell(r, j, h).font = Font(bold=True)
        dv = DataValidation(type="whole", operator="between", formula1="0", formula2="3", allow_blank=True,
                            showErrorMessage=True, errorTitle="rel", error="Enter a whole number 0, 1, 2 or 3")
        ws.add_data_validation(dv)
        for pid in pol_ids:
            r += 1
            v = lite.variants[lite.by_policy[pid][0]]
            ws.cell(r, 1, pid)
            ws.cell(r, 2, v.get("policy_name") or pid)
            ws.cell(r, 3, R.company_name(v["company_code"]))
            if drafts:
                key = (s["id"], pid)
                if key in blind:
                    ws.cell(r, 4, BLIND_TEXT)
                    ws.cell(r, 5, "")
                else:
                    d_rel, d_why = drafts[key]
                    ws.cell(r, 4, d_rel)
                    ws.cell(r, 5, d_why).alignment = Alignment(wrap_text=True, vertical="top")
                    ws.cell(r, rel_col, d_rel)
            for col in (rel_col, com_col):
                cell = ws.cell(r, col)
                cell.protection, cell.fill = Protection(locked=False), yellow
            dv.add(ws.cell(r, rel_col).coordinate)
        widths = {"policy_id": 44, "policy_name": 40, "insurer": 34, "AI draft (0-3)": 10, "AI reason": 60,
                  "rel (0-3)": 10, "comment": 45}
        for j, h in enumerate(heads, 1):
            ws.column_dimensions[ws.cell(r, j).column_letter].width = widths[h]
        ws.protection.sheet = True
    cs = wb.create_sheet("catalogue")
    cols = list(cat[0].keys())
    for j, h in enumerate(cols, 1):
        cs.cell(1, j, h).font = Font(bold=True)
    for i, row in enumerate(cat, 2):
        for j, h in enumerate(cols, 1):
            cs.cell(i, j, row[h]).alignment = Alignment(wrap_text=True, vertical="top")
    for j in range(1, len(cols) + 1):
        cs.column_dimensions[cs.cell(1, j).column_letter].width = 28
    cs.protection.sheet = True
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    wb.save(buf)
    C.atomic_write_bytes(path, buf.getvalue())


def build_packet(expert: str, lite, cat: list[dict]) -> dict:
    d = PACKETS_DIR / expert
    d.mkdir(parents=True, exist_ok=True)
    copied, missing = [], []
    done: set[str] = set()
    for pid in lite.policy_ids:
        v = lite.variants[lite.by_policy[pid][0]]
        rel, want = (v.get("source_file") or "").strip(), (v.get("source_sha256") or "").strip().lower()
        src = C.ROOT / rel if rel else None
        if rel in done:
            continue
        if not src or not src.exists():
            missing.append(f"{pid}: {rel or 'no source_file'} not found")
        elif not want or sha256_file(src) != want:
            missing.append(f"{pid}: {rel} sha256 differs from source_sha256 (not copied)")
        else:
            dst = d / f"{pid}_{src.name}"
            if not dst.exists() or sha256_file(dst) != want:
                shutil.copyfile(src, dst)
            copied.append(dst.name)
            done.add(rel)
    import csv
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(cat[0].keys()), lineterminator="\n")
    w.writeheader()
    w.writerows(cat)
    C.atomic_write_text(d / "catalogue_facts.csv", buf.getvalue())
    C.atomic_write_text(d / "MISSING.txt", ("\n".join(missing) + "\n") if missing else "none: all 20 brochures copied\n")
    return {"expert": expert, "copied": len(copied), "missing": missing}


def drafts_status(version: str) -> tuple[bool, str]:
    """AI drafts are tied to one scenario set (column scenario_version). A file for another set, or without the
    column, is ignored: same scenario ids can mean different people in v2 and v3."""
    if not AI_DRAFTS_CSV.exists():
        return False, "no AI drafts file"
    rows = C.read_csv(AI_DRAFTS_CSV)
    vers = {(r.get("scenario_version") or "").strip() for r in rows}
    if vers == {version}:
        return True, f"AI drafts for {version}"
    return False, (f"{_rel(AI_DRAFTS_CSV)} is for scenario_version {sorted(vers) if vers != {''} else 'unknown (no column)'}, "
                   f"not {version}: ignored (no preview, no AI-vs-expert comparison)")


def scen_version() -> str:
    return load_profiles(SCEN_CSV)[0]["version"]


def load_ai_drafts(scen: list[dict], pol_ids: list[str]) -> tuple[dict | None, set, str | None]:
    """labels/ai_drafts.csv (scenario_id, policy_id, draft_rel, draft_reason, scenario_version) -> {(sid, pid): (rel, reason)}."""
    ok, why = drafts_status(scen[0]["version"])
    if not ok:
        if AI_DRAFTS_CSV.exists():
            say(why)
        return None, set(), None
    rows = C.read_csv(AI_DRAFTS_CSV)
    out = {}
    for i, r in enumerate(rows, 2):
        k = ((r.get("scenario_id") or "").strip(), (r.get("policy_id") or "").strip())
        rv = (r.get("draft_rel") or "").strip()
        if rv not in ("0", "1", "2", "3"):
            raise Refuse(f"{_rel(AI_DRAFTS_CSV)} row {i}: draft_rel {rv!r} is not 0-3")
        out[k] = (int(rv), (r.get("draft_reason") or "").strip())
    want = {(s["id"], p) for s in scen for p in pol_ids}
    if set(out) != want:
        raise Refuse(f"{_rel(AI_DRAFTS_CSV)}: needs exactly one row per scenario x policy ({len(want)}), has {len(out)}; "
                     f"missing e.g. {sorted(want - set(out))[:3]}")
    return out, set(), sha256_file(AI_DRAFTS_CSV)


def choose_blind(scen: list[dict], drafts: dict) -> set:
    """Blind items: a seeded random share of the JOINABLE (scenario, policy) items; no draft is shown for them."""
    frac = float(getattr(C, "PHASE6_BLIND_FRACTION", 0.1))
    pool = []
    for s in scen:
        mp = mandatory_pass(F.hard_filter(s["profile"]))
        pool += [(s["id"], p) for p in sorted(mp)]
    rng = random.Random(SEED)
    k = max(1, round(frac * len(drafts))) if pool else 0
    return set(rng.sample(pool, min(k, len(pool))))


def choose_retest(scen: list[dict]) -> list[str]:
    """RETEST_N scenarios (seeded) with at least 3 joinable policies, for the expert's re-rating sheet."""
    ok = [s["id"] for s in scen if len(mandatory_pass(F.hard_filter(s["profile"]))) >= 3]
    return sorted(random.Random(SEED + 1).sample(ok, min(RETEST_N, len(ok))))


def cmd_draft(a) -> int:
    doc = doc_fallbacks()
    experts = [e.strip() for e in (a.experts.split(",") if a.experts else doc["experts"]) if e.strip()]
    scen = load_profiles(SCEN_CSV)
    probs = check_groups(scen)
    if probs:
        raise Refuse("scenario groups: " + "; ".join(probs))
    sha = scenario_sha()
    if SCEN_SHA.exists() and SCEN_SHA.read_text(encoding="utf-8").split()[0] != sha and not a.refreeze:
        raise Refuse(f"{_rel(SCEN_CSV)} changed after the last draft (frozen {SCEN_SHA.read_text().split()[0][:12]}, "
                     f"now {sha[:12]}). Use --refreeze only if no expert has started labelling.")
    table = phase3_table(scen)
    p3 = check_phase3(scen, table)
    if p3:
        raise Refuse("Phase 3 on the real filter differs from PHASE3_EXPECTED: " + "; ".join(p3[:8]))
    C.atomic_write_text(SCEN_SHA, f"{sha}  scenarios.csv\n")
    include = bool(getattr(C, "INCLUDE_CLAIMS_IN_PACKET", True))
    say(f"claim-rate column in the expert catalogue: {'INCLUDED' if include else 'left out'} "
        f"(config.INCLUDE_CLAIMS_IN_PACKET={include}; public IDRA figures with year and source)")
    lite = engine_lite()
    cat = catalogue_rows(lite, include)
    all_drafts, blind, dsha = load_ai_drafts(scen, list(lite.policy_ids))
    drafts = all_drafts if getattr(a, "ai_drafts_in_form", False) else None
    if all_drafts and not drafts:
        say(f"BLIND form: the expert does NOT see the AI drafts ({_rel(AI_DRAFTS_CSV)} is kept only for the preview and "
            f"for AI-vs-expert agreement after he is done)")
    if drafts:
        blind = choose_blind(scen, drafts)
        say(f"AI-drafted form: {len(drafts)} drafts from {_rel(AI_DRAFTS_CSV)} (sha256 {dsha[:12]}); "
            f"{len(blind)} blind items ({float(getattr(C, 'PHASE6_BLIND_FRACTION', 0.1)):.0%} of joinable items, seed {SEED})")
    retest_ids = choose_retest(scen) if len(experts) == 1 else []
    stale = [p for p in FORMS_DIR.glob("*.xlsx") if p.stem not in experts and p.stem.removesuffix("_retest") not in experts]
    for p in stale:
        (FORMS_DIR / "old").mkdir(parents=True, exist_ok=True)
        p.replace(FORMS_DIR / "old" / p.name)
        say(f"moved an old form out of the way: {p.name} -> forms/old/ (do not send it)")
    packets = []
    for e in experts:
        build_workbook(FORMS_DIR / f"{e}.xlsx", e, scen, cat, doc, lite, drafts=drafts, blind=blind)
        packets.append(build_packet(e, lite, cat))
        say(f"{e}: {_rel(FORMS_DIR / (e + '.xlsx'))}, packet {packets[-1]['copied']} PDFs, "
            f"{len(packets[-1]['missing'])} missing")
        if retest_ids:
            build_workbook(FORMS_DIR / f"{e}_retest.xlsx", e, [s for s in scen if s["id"] in retest_ids], cat, doc,
                           lite, retest=True)
            say(f"{e}: re-rating sheet {_rel(FORMS_DIR / (e + '_retest.xlsx'))} (scenarios {retest_ids}); send it "
                f"a few days AFTER the main form comes back")
    C.atomic_write_json(SCEN_DIR / "draft_meta.json", {
        "scenarios_sha256": sha, "scenario_version": scen[0]["version"], "experts": experts,
        "include_claims": include, "claims_source": lite.claims_source, "phase3": table, "packets": packets,
        "ai_drafts": {"used": bool(drafts), "file_present": bool(all_drafts), "sha256": dsha, "n": len(all_drafts or {}),
                      "blind_items": sorted(f"{a}|{b}" for a, b in blind)},
        "retest_scenarios": retest_ids, "fallbacks": FALLBACKS, "created_at": C.now_iso()})
    missing = sorted({m for p in packets for m in p["missing"]})
    if missing:
        say(f"WARNING: packets are incomplete ({len(missing)}): see labels/packets/<expert>/MISSING.txt")
    say(f"DRAFT done: {len(scen)} scenarios frozen ({sha[:12]}), {len(experts)} workbooks")
    return 0


# ============================================================================ 9. tune
def load_dev(doc: dict) -> tuple[list[dict], dict[str, dict[str, int]], str]:
    devp = DEV_DIR / "dev_profiles.csv"
    devl = DEV_DIR / "dev_labels.csv"
    if not devp.exists() or not devl.exists():
        raise Refuse(f"tune needs {_rel(devp)} and {_rel(devl)} (labelled by one expert). Phase 6 never makes up "
                     f"labels: add the files and rerun.")
    dev = load_profiles(devp, id_col="profile_id")
    labels: dict[str, dict[str, int]] = defaultdict(dict)
    cols = doc["dev_label_columns"]
    rows = C.read_csv(devl)
    if not rows or list(rows[0].keys())[:3] != cols:
        raise Refuse(f"{_rel(devl)}: columns must start with {cols}")
    pids = set(json.loads((C.BUNDLE_DIR / "policy_ids.json").read_text(encoding="utf-8")))
    devids = {d["id"] for d in dev}
    for i, r in enumerate(rows, 2):
        pr, po, rv = r[cols[0]].strip(), r[cols[1]].strip(), r[cols[2]].strip()
        if pr not in devids or po not in pids or rv not in ("0", "1", "2", "3"):
            raise Refuse(f"{_rel(devl)} row {i}: unknown profile/policy or rel not 0-3 ({pr}, {po}, {rv})")
        labels[pr][po] = int(rv)
    return dev, dict(labels), sha256_file(devl)


def precompute(ctx: Ctx, mode: str, table: Any, lex: Lexical | None) -> list[dict]:
    opts = {**DEFAULT_OPTIONS, "lexical": "phase6" if lex is not None and lex.available else "engine"}
    return components(ctx, mode, table, opts, lex)


def recombine(rows: list[dict], engine, alpha: float, beta: float, lex_on: bool, diversity: bool = True) -> list[str]:
    w = resolve_weights(engine, {"alpha": alpha, "beta": beta}, lex_on)
    rr = [dict(r) for r in rows]
    combine(rr, w, 0.0, {})
    return [p["policy_id"] for p in pick_top(rr, diversity)[0]]


def grid_points(lex_on: bool) -> list[tuple[float, float]]:
    pts = []
    for a in np.round(np.arange(0.2, 0.8 + 1e-9, 0.1), 1):
        for b in (np.round(np.arange(0.0, 0.3 + 1e-9, 0.1), 1) if lex_on else [0.0]):
            if a + b <= 1 + 1e-9:
                pts.append((float(a), float(b)))
    return pts


def cmd_tune_defaults(a) -> int:
    """No dev labels (one busy expert): lock the design-doc defaults instead of searching. Says so everywhere."""
    C.require_integrator("phase6 --mode tune (writes bundle/weights.json)")
    engine = load_engine(a)
    lex = get_lexical(engine)
    p3 = [(n, p) for n, p, _, _ in F.scenario_tests()]
    before = {n: [x["policy_id"] for x in engine.recommend(p, hyde_mode="template", session=False)["picks"]] for n, p in p3}
    old_w = engine.resolve_weights()
    old_src = f"source {engine.weights_source}, section table " + ("equal" if engine.section_table is None else "from weights.json")
    data = {"alpha": R.DEFAULT_WEIGHTS["alpha"], "beta": R.DEFAULT_WEIGHTS["beta"], "section_weights": DOC75_TABLE,
            "tuned_on": {"method": "design-doc defaults (no dev labels: one expert, no time for a dev set)",
                         "dev_profiles": 0, "hyde_mode": engine.hyde_mode},
            "dev_labels_sha256": None, "lexical": {"status": lex.status, "method": lex.method}, "created_at": C.now_iso()}
    C.atomic_write_json(WEIGHTS_JSON, data)
    wsha = sha256_file(WEIGHTS_JSON)
    C.atomic_write_json(WEIGHTS_LOCK, {"weights_json_sha256": wsha, "weights": data, "method": "defaults",
                                       "created_at": C.now_iso()})
    C.atomic_write_json(REPORTS_DIR / "f1_proposal.json", {
        "proposal": None, "F1_DECISION": None,
        "why": "no dev labels: F1 must be decided on dev NDCG@3, so it stays pending. HYDE_MODE keeps its current value "
               f"({engine.hyde_mode}); the other mode is reported as the S5 ablation only.", "created_at": C.now_iso()})
    global _ENGINE, _LEX
    _ENGINE = engine = R.get_engine(reload=True)
    _LEX = lex
    chk = []
    if not str(engine.weights_source).endswith("weights.json"):
        chk.append(f"reloaded engine weights source is {engine.weights_source!r}, not weights.json")
    if engine.section_table != {k: [float(x) for x in v] for k, v in DOC75_TABLE.items()}:
        chk.append("reloaded engine section table differs from doc 7.5")
    after = {n: [x["policy_id"] for x in engine.recommend(p, hyde_mode="template", session=False)["picks"]] for n, p in p3}
    changed = [n for n in before if before[n] != after[n]]
    new_w = engine.resolve_weights()
    L = ["# Phase 6 weights (design-doc defaults, NOT tuned)", "",
         "> **This changes the live site's ranking.** "
         f"Before: alpha={old_w['alpha']:.3f}, beta={old_w['beta']:.3f} ({old_src}). "
         f"After: alpha={new_w['alpha']:.3f}, beta={new_w['beta']:.3f} on the site (lexical "
         f"{'on' if engine.lexical else 'off: beta rescaled away by the live engine'}), doc 7.5 section weights. "
         f"{len(changed)} of {len(p3)} Phase 3 profiles change their top 3 (template HyDE): {changed or 'none'}.", "",
         "- Why no tuning: only one expert, with no time for a dev set; tuning on the test scenarios would be leakage.",
         f"- weights.json: alpha={data['alpha']}, beta={data['beta']} (Phase 5 DEFAULT_WEIGHTS), section weights = doc 7.5.",
         f"- Phase 6 lexical: {lex.status}. With it on, S5 in Phase 6 uses beta={data['beta']} as written.",
         f"- F1 (llm vs template HyDE): **pending** (needs dev NDCG@3). HYDE_MODE stays '{engine.hyde_mode}'; the other "
         f"mode is reported as an S5 ablation, not used to choose.",
         f"- weights.json sha256 {wsha[:12]} locked in runs/weights_lock.json",
         f"- engine reloaded: source {engine.weights_source}; checks: " + ("PASS" if not chk else "FAIL " + "; ".join(chk)),
         "", "## Fallbacks", ""] + [f"- {f}" for f in FALLBACKS + R.FALLBACKS] + [""]
    C.atomic_write_text(REPORTS_DIR / "tuning_report.md", "\n".join(L))
    say(f"TUNE (defaults) done: alpha={data['alpha']} beta={data['beta']}, doc 7.5 section weights; "
        f"{len(changed)}/{len(p3)} Phase 3 top-3 lists changed. THIS CHANGES THE LIVE SITE'S RANKING.")
    if chk:
        raise Refuse("; ".join(chk))
    return 0


def cmd_tune(a) -> int:
    if getattr(a, "defaults", False):
        return cmd_tune_defaults(a)
    C.require_integrator("phase6 --mode tune (writes bundle/weights.json)")
    doc = doc_fallbacks()
    dev, labels, labels_sha = load_dev(doc)
    test = load_profiles(SCEN_CSV)
    errs, warns = overlap_check(dev, test)
    if errs:
        raise Refuse("dev/test overlap: " + "; ".join(errs))
    for w in warns:
        say(f"WARNING: {w}")
    labelled = [d for d in dev if d["id"] in labels]
    if len(labelled) < 40:
        say(f"WARNING: only {len(labelled)} labelled dev profiles (the prompt asks for at least 40)")
    if not labelled:
        raise Refuse("no labelled dev profile")
    engine = load_engine(a)
    lex = get_lexical(engine)
    lex_on = lex.available
    mode = engine.hyde_mode
    say(f"tuning on {len(labelled)} labelled dev profiles, HyDE mode {mode}, lexical {lex.status}, device {engine.device}")
    ctxs = {d["id"]: Ctx(engine, d["profile"], d["id"]) for d in labelled}
    pre = {pid: precompute(c, mode, DOC75_TABLE, lex) for pid, c in ctxs.items()}
    pts = grid_points(lex_on)
    per_point: dict[tuple, list[float]] = {}
    for (al, be) in pts:
        per_point[(al, be)] = [ndcg_at_k(recombine(pre[pid], engine, al, be, lex_on), labels[pid]) if pre[pid]
                               else float("nan") for pid in ctxs]
    default = (0.5, 0.1) if lex_on else (0.5, 0.0)
    means = {pt: float(np.nanmean(v)) if np.isfinite(v).any() else float("nan") for pt, v in per_point.items()}
    best = max(pts, key=lambda pt: (round(means[pt], 12), -abs(pt[0] - default[0]) - abs(pt[1] - default[1])))
    top5 = sorted(pts, key=lambda pt: (-means[pt], abs(pt[0] - default[0]) + abs(pt[1] - default[1])))[:5]
    cis = {pt: bootstrap_ci(per_point[pt]) for pt in top5 + [default] if pt in per_point}
    if default in per_point:
        diff = [x - y for x, y in zip(per_point[best], per_point[default]) if not (math.isnan(x) or math.isnan(y))]
        dmean, dlo, dhi = bootstrap_ci(diff)
    else:
        dmean = dlo = dhi = float("nan")
    beats_clearly = not math.isnan(dlo) and dlo > 0
    # ablations at the chosen point
    eq = {pid: precompute(c, mode, None, lex) for pid, c in ctxs.items()}
    eq_ndcg = [ndcg_at_k(recombine(eq[pid], engine, *best, lex_on), labels[pid]) if eq[pid] else float("nan")
               for pid in ctxs]
    modes = {}
    for m in R.HYDE_MODES:
        vals, fails, ms = [], 0, []
        for pid, c in ctxs.items():
            if not c.cands:
                vals.append(float("nan"))
                continue
            rows = precompute(c, m, DOC75_TABLE, lex)
            vals.append(ndcg_at_k(recombine(rows, engine, *best, lex_on), labels[pid]))
            if m == "llm" and c.get_hyde(m)["path"] == "template":
                fails += 1
            ms.append(c.hyde_ms.get(m, 0.0))
        n_c = sum(1 for c in ctxs.values() if c.cands)
        modes[m] = {"ndcg": bootstrap_ci(vals), "per_profile": vals,
                    "gemini_failure_rate": (fails / n_c) if (m == "llm" and n_c) else None,
                    "hyde_ms_p50": round(float(np.percentile(ms, 50)), 1) if ms else None,
                    "hyde_ms_p95": round(float(np.percentile(ms, 95)), 1) if ms else None}
    dd = [x - y for x, y in zip(modes["llm"]["per_profile"], modes["template"]["per_profile"])
          if not (math.isnan(x) or math.isnan(y))]
    d_m, d_lo, d_hi = bootstrap_ci(dd)
    if not math.isnan(d_lo) and d_lo > 0:
        proposal = "llm"
        why = f"Gemini HyDE beat the template on dev NDCG@3 by {d_m:+.3f} (95% CI {d_lo:+.3f} to {d_hi:+.3f})"
    else:
        proposal = "template"
        why = (f"Gemini HyDE did not beat the template on dev NDCG@3 (difference {d_m:+.3f}, 95% CI {d_lo:+.3f} to "
               f"{d_hi:+.3f}); the template is reproducible, sends no profile data to Gemini and is faster")
    f1_text = (f"{proposal}: {why}, on {len(labelled)} dev profiles at alpha={best[0]}, beta={best[1]} with the doc 7.5 "
               f"section weights (Phase 6 tune, {C.now_iso()[:10]}; decided on NDCG@3, not on LLM-template cosine)")
    # before/after on the 8 Phase 3 profiles (template: no Gemini call)
    p3 = [(n, p) for n, p, _, _ in F.scenario_tests()]
    before = {n: [x["policy_id"] for x in engine.recommend(p, hyde_mode="template", session=False)["picks"]] for n, p in p3}
    old_w, old_w_src = engine.resolve_weights(), f"source {engine.weights_source}, section table " + \
        ("equal" if engine.section_table is None else "from weights.json")
    data = {"alpha": best[0], "beta": best[1], "section_weights": DOC75_TABLE,
            "tuned_on": {"dev_profiles": len(labelled), "hyde_mode": mode, "grid": "alpha 0.2-0.8, beta 0-0.3 step 0.1"
                         if lex_on else "alpha 0.2-0.8 step 0.1, beta=0 (lexical off)", "metric": "mean NDCG@3"},
            "dev_labels_sha256": labels_sha, "lexical": {"status": lex.status, "method": lex.method},
            "created_at": C.now_iso()}
    C.atomic_write_json(WEIGHTS_JSON, data)
    wsha = sha256_file(WEIGHTS_JSON)
    C.atomic_write_json(WEIGHTS_LOCK, {"weights_json_sha256": wsha, "weights": data, "best": list(best),
                                       "mean_ndcg": means[best], "default": list(default),
                                       "default_mean_ndcg": means.get(default), "created_at": C.now_iso()})
    C.atomic_write_json(REPORTS_DIR / "f1_proposal.json", {"proposal": proposal, "F1_DECISION": f1_text,
                                                           "created_at": C.now_iso()})
    engine = R.get_engine(reload=True)
    global _ENGINE
    _ENGINE = engine
    chk = []
    if not str(engine.weights_source).endswith("weights.json"):
        chk.append(f"reloaded engine weights source is {engine.weights_source!r}, not weights.json")
    if engine.section_table != {p: [float(x) for x in v] for p, v in DOC75_TABLE.items()}:
        chk.append("reloaded engine section table differs from doc 7.5")
    after = {n: [x["policy_id"] for x in engine.recommend(p, hyde_mode="template", session=False)["picks"]] for n, p in p3}
    changed = [n for n in before if before[n] != after[n]]
    lines = ["# Phase 6 tuning report", "",
             f"> **This changes the live site's ranking.** Until now the site used equal section weights and "
             f"alpha={old_w['alpha']:.3f}, beta={old_w['beta']:.3f} ({old_w_src}). "
             f"{len(changed)} of {len(p3)} Phase 3 profiles change their top 3 (template HyDE): {changed or 'none'}.",
             "", f"- dev profiles labelled: {len(labelled)} (labels sha256 {labels_sha[:12]})",
             f"- device: {engine.device}; HyDE mode for the grid: {mode}; lexical: {lex.status}",
             f"- section weights: doc 7.5 table (fixed); grid: {data['tuned_on']['grid']}", "",
             "## Top 5 grid points (mean NDCG@3, bootstrap 95% CI, 1000 samples, seed 42)", "",
             "| alpha | beta | mean NDCG@3 | 95% CI |", "|---|---|---|---|"]
    for pt in top5:
        m_, lo, hi = cis[pt]
        lines.append(f"| {pt[0]} | {pt[1]} | {m_:.4f} | {lo:.4f} to {hi:.4f} |")
    lines += ["", f"**Chosen:** alpha={best[0]}, beta={best[1]} (ties go to the default {default}).",
              f"Difference to the default: {dmean:+.4f} (95% CI {dlo:+.4f} to {dhi:+.4f}). " +
              ("The winner beats the default clearly." if beats_clearly else
               "**The winner does NOT beat the default by more than its CI: the gain may be noise.**"), "",
              "## Ablations at the chosen point", "",
              f"- doc 7.5 section weights: {bootstrap_ci(per_point[best])[0]:.4f}; equal section weights (S5-eqSec): "
              f"{bootstrap_ci(eq_ndcg)[0]:.4f}"]
    for m in R.HYDE_MODES:
        mm = modes[m]
        lines.append(f"- HyDE {m}: NDCG@3 {mm['ndcg'][0]:.4f} (CI {mm['ndcg'][1]:.4f} to {mm['ndcg'][2]:.4f}); "
                     f"Gemini failure rate {mm['gemini_failure_rate'] if mm['gemini_failure_rate'] is not None else 'n/a'}; "
                     f"HyDE ms p50/p95 {mm['hyde_ms_p50']}/{mm['hyde_ms_p95']}")
    lines += ["", "## Proposed F1 decision (NOT applied: confirm it in the notebook's F1 cell)", "", f"> {f1_text}", "",
              "## Checks", "", f"- weights.json sha256 {wsha[:12]} locked in runs/weights_lock.json",
              f"- engine reloaded: source {engine.weights_source}, section table doc 7.5: " +
              ("PASS" if not chk else "FAIL " + "; ".join(chk)), "", "## Fallbacks", ""] + \
        [f"- {f}" for f in FALLBACKS + R.FALLBACKS] + [""]
    C.atomic_write_text(REPORTS_DIR / "tuning_report.md", "\n".join(lines))
    say(f"TUNE done: alpha={best[0]} beta={best[1]} mean NDCG@3 {means[best]:.4f}; "
        f"{len(changed)}/{len(p3)} Phase 3 top-3 lists changed. THIS CHANGES THE LIVE SITE'S RANKING.")
    say(f"proposed F1: {f1_text}")
    if chk:
        raise Refuse("; ".join(chk))
    return 0


# ============================================================================ 10. run
_ENGINE = None


def load_engine(a) -> Any:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = R.get_engine()
    e = _ENGINE
    say(f"engine device: {e.device}" + (f" ({_gpu_name()})" if e.device == "cuda" else ""))
    if e.device != "cuda" and not getattr(a, "allow_cpu", False):
        raise Refuse(f"engine is on {e.device}: {a.mode} needs a T4 GPU runtime (or --allow-cpu, ~5.8 s per text)")
    if not (e.smoke or {}).get("ran") or (e.smoke or {}).get("problems"):
        raise Refuse(f"engine smoke check did not pass: {(e.smoke or {}).get('problems')}")
    return e


def _gpu_name() -> str | None:
    try:
        import torch
        return torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    except Exception:  # noqa: BLE001
        return None


def packages() -> dict:
    from importlib.metadata import PackageNotFoundError, version
    out = {}
    for p in ("torch", "transformers", "sentence-transformers", "numpy", "rank_bm25", "openpyxl", "scipy", "krippendorff",
              "scikit-learn", "pandas", "google-genai", "FlagEmbedding"):
        try:
            out[p] = version(p)
        except PackageNotFoundError:
            out[p] = "not installed"
    return out


def run_preconditions(engine, a) -> tuple[list[dict], dict]:
    if not WEIGHTS_LOCK.exists():
        raise Refuse(f"{_rel(WEIGHTS_LOCK)} missing: run --mode tune first (WORKER D)")
    lock = json.loads(WEIGHTS_LOCK.read_text(encoding="utf-8"))
    if not WEIGHTS_JSON.exists() or sha256_file(WEIGHTS_JSON) != lock.get("weights_json_sha256"):
        raise Refuse("bundle/weights.json differs from runs/weights_lock.json (edited after tune?): rerun tune")
    ok, msg = frozen_ok()
    if not ok:
        raise Refuse(f"scenarios not frozen or changed: {msg}")
    scen = load_profiles(SCEN_CSV)
    table = phase3_table(scen)
    p3 = check_phase3(scen, table)
    if p3:
        raise Refuse("Phase 3 counts differ from PHASE3_EXPECTED: " + "; ".join(p3[:8]))
    if not str(engine.weights_source).endswith("weights.json"):
        raise Refuse(f"engine weights come from {engine.weights_source!r}, not weights.json: restart the runtime")
    return scen, table


def _flatten(system: str, ablation: str, s: dict, items: list[dict] | None, latency: float | None,
             hyde_path: str | None, calls: int, error: str = "") -> list[dict]:
    base = {"system": system, "ablation": ablation, "scenario_id": s["id"], "group": s["group"],
            "latency_ms": latency, "hyde_path": hyde_path or "", "gemini_calls": calls, "error": error}
    if items:
        return [{**base, **{k: it[k] for k in ("rank", "policy_id", "variant_id", "score", "status")},
                 "mandatory_violation": it["mandatory_violation"]} for it in items]
    return [{**base, "rank": "", "policy_id": "", "variant_id": "", "score": "", "status": "",
             "mandatory_violation": ""}]


def plan_items(engine, lex: Lexical, claim_ablation: bool) -> list[tuple[str, str]]:
    items = [("S1", ""), ("S2", ""), ("S3", ""), ("S4", ""), ("S4", "header"), ("S5", ""), ("S6", ""), ("S7", "")]
    other = "template" if engine.hyde_mode == "llm" else "llm"
    for ab in ("eqSec", "noSec", "noLex", "noStruct", "unknown", other, "header", "noDiv"):
        items.append(("S5", ab))
    if claim_ablation:
        items.append(("S5", "claim"))
    return items


def s5_options(ablation: str, lex: Lexical) -> tuple[dict, dict | None, str | None]:
    """(options, weights override, hyde mode override) for one S5 ablation; S5 itself uses Phase 6 lexical if on."""
    base = {"lexical": "phase6" if lex.available else "engine"}
    o = {"eqSec": {"section_table": None}, "noSec": {"sections": False}, "noStruct": {"use_struct": False},
         "unknown": {"drop_unknown": False}, "header": {"hyde_header": True}, "noDiv": {"diversity": False},
         "claim": {"claim_penalty": 0.1}}.get(ablation, {})
    weights = {"beta": 0.0} if ablation == "noLex" else None
    mode = ablation if ablation in R.HYDE_MODES else None
    return {**base, **o}, weights, mode


def cmd_run(a) -> int:
    doc = doc_fallbacks()
    engine = load_engine(a)
    scen, table = run_preconditions(engine, a)
    lex = get_lexical(engine)
    lock = json.loads(WEIGHTS_LOCK.read_text(encoding="utf-8"))
    meta_key = {"weights_sha256": lock["weights_json_sha256"], "scenarios_sha256": scenario_sha(),
                "hyde_mode": engine.hyde_mode, "lexical": lex.method}
    done: dict[tuple, list[dict]] = {}
    fresh = bool(a.fresh)
    if PARTIAL.exists() and not fresh:
        lines = PARTIAL.read_text(encoding="utf-8").splitlines()
        head = json.loads(lines[0]) if lines else {}
        if head.get("meta") != meta_key:
            # results of another scenario set / weights / mode can never be reused: keep them aside, start over
            say(f"{_rel(PARTIAL)} belongs to other weights/scenarios/mode: archived, starting a fresh run")
            fresh = True
    if PARTIAL.exists() and not fresh:
        for ln in lines[1:]:
            try:
                rec = json.loads(ln)
            except ValueError:
                continue                                    # a half-written last line: redo that item
            done[tuple(rec["key"])] = rec["rows"]
        say(f"resuming: {len(done)} finished items in {_rel(PARTIAL)}")
    else:
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        if PARTIAL.exists():
            PARTIAL.replace(PARTIAL.with_suffix(f".jsonl.old-{int(time.time())}"))
        C.atomic_write_text(PARTIAL, json.dumps({"meta": meta_key}) + "\n")
    items = plan_items(engine, lex, doc["claim_ablation"])
    equality_problems: list[str] = []
    s7_status = "not run"
    for s in scen:
        ctx = Ctx(engine, s["profile"], s["id"])
        s5_cache: dict[str, dict] = {}
        for system, ab in items:
            key = (system, ab, s["id"])
            if key in done:
                continue
            if system == "S5" and ab == "noLex" and not lex.available:
                rows = _flatten(system, ab, s, None, None, None, 0, NOT_AVAILABLE_LEX)
            else:
                rows = run_one(engine, ctx, s, system, ab, lex, s5_cache, equality_problems)
            with open(PARTIAL, "a", encoding="utf-8") as f:
                f.write(json.dumps({"key": list(key), "rows": rows}, ensure_ascii=False, default=str) + "\n")
                f.flush()
                os.fsync(f.fileno())
            done[key] = rows
        say(f"scenario {s['id']} done ({table[s['id']]['n']} candidates)")
    s7_status = _RERANKER_STATUS
    all_rows = [r for k in sorted(done) for r in done[k]]
    C.atomic_write_csv(SYSTEM_RUNS, all_rows, RUN_COLUMNS)
    meta = {"catalogue_version": engine.catalogue_version, "embed_model": C.EMBED_MODEL,
            "embed_revision": engine.embed_revision, "weights": json.loads(WEIGHTS_JSON.read_text(encoding="utf-8")),
            "weights_sha256": lock["weights_json_sha256"], "section_table": engine.section_table,
            "hyde_mode": engine.hyde_mode, "lexical": {"status": lex.status, "method": lex.method, "checks": lex.checks,
                                                       "live_engine": engine.lexical_info},
            "models": {"hyde": C.GEMINI_MODEL_FAST, "s6": s6_model(), "s7": "BAAI/bge-reranker-v2-m3",
                       "s7_status": s7_status, "extract": C.GEMINI_MODEL_EXTRACT},
            "packages": packages(), "device": engine.device, "gpu": _gpu_name(),
            "profile_text_source": inspect.getsource(profile_lines) + "\n" + inspect.getsource(profile_text),
            "phase3": table, "scenarios_sha256": scenario_sha(), "scenario_version": scen[0]["version"],
            "equality_problems": equality_problems, "llm_stats": llm.stats(),
            "unverified_share": _unverified_share(all_rows), "fallbacks": FALLBACKS,
            "engine_fallbacks": R.FALLBACKS, "phase5_latency_baseline_ms": {"warm_p50": 27.3, "warm_p95": 488.4,
                                                                           "source": "HANDOFF 5 (T4)"},
            "created_at": C.now_iso()}
    C.atomic_write_json(RUN_META, meta)
    if equality_problems:
        say(f"WARNING: S5 differs from Engine.recommend in {len(equality_problems)} places (see run_meta.json)")
    say(f"RUN done: {len(all_rows)} rows -> {_rel(SYSTEM_RUNS)}")
    return 0 if not equality_problems else 1


def _unverified_share(rows: list[dict]) -> str:
    picks = [r for r in rows if r["system"] == "S5" and r["ablation"] == "" and r["policy_id"]]
    n = sum(1 for r in picks if r["status"] == "unverified")
    return f"{n}/{len(picks)} S5 picks are unverified" if picks else "no S5 picks"


def run_one(engine, ctx: Ctx, s: dict, system: str, ab: str, lex: Lexical, s5_cache: dict,
            eq_probs: list[str]) -> list[dict]:
    t0 = time.perf_counter()
    calls0 = llm.stats().get("calls", 0)
    mode = engine.hyde_mode
    try:
        if system == "S1":
            items, hp = run_s1(ctx), None
        elif system == "S2":
            items, hp = run_s2(ctx), None
        elif system == "S3":
            items, hp = run_s3(ctx), None
        elif system == "S4":
            items, hp = run_s4(ctx, mode, header=(ab == "header")), ctx.get_hyde(mode)["path"]
        elif system == "S5":
            opts, w, m = s5_options(ab, lex)
            out = score_variant(engine, ctx.prof, hyde_mode=m, weights=w, options=opts, ctx=ctx, lexical=lex)
            s5_cache[ab] = out
            items, hp = s5_list(ctx, out), out["hyde_path"]
            if ab == "":
                live = engine.recommend(ctx.prof, session=False)      # latency (warm) + hard checks, same mode
                lat = live["timing_ms"]["total"]
                eq_probs += [f"{s['id']}: {p}" for p in R.check_result(engine, ctx.prof, ctx.res, live)]
                if not lex.available:
                    lp = [p["policy_id"] for p in live["picks"]]
                    if lp != [i["policy_id"] for i in items]:
                        eq_probs.append(f"{s['id']}: S5 picks {[i['policy_id'] for i in items]} != recommend {lp}")
                return _flatten(system, ab, s, items, lat if engine.device == "cuda" or ALLOW_CPU_LATENCY else None,
                                hp, llm.stats().get("calls", 0) - calls0)
        elif system == "S6":
            items, info = run_s6(ctx)
            hp = None
            if info.get("dropped_invented_or_repeated") or info.get("missing"):
                say(f"S6 {s['id']}: dropped {info.get('dropped_invented_or_repeated')} missing {info.get('missing')}")
                err = f"logged: dropped={info.get('dropped_invented_or_repeated')}; missing={info.get('missing')}"
                return _flatten(system, ab, s, items, _lat(t0, engine), hp, llm.stats().get("calls", 0) - calls0, err)
        elif system == "S7":
            if "" not in s5_cache:
                opts, w, m = s5_options("", lex)
                s5_cache[""] = score_variant(engine, ctx.prof, options=opts, ctx=ctx, lexical=lex)
            items = run_s7(ctx, s5_cache[""])
            hp = s5_cache[""]["hyde_path"]
            if items is None:
                return _flatten(system, ab, s, None, None, hp, 0, f"S7 {_RERANKER_STATUS}")
        else:
            raise ValueError(system)
    except llm.StopRun:
        raise
    except Exception as e:  # noqa: BLE001 - recorded, the run continues
        traceback.print_exc()
        return _flatten(system, ab, s, None, None, None, llm.stats().get("calls", 0) - calls0,
                        f"{type(e).__name__}: {R._short(e, 300)}")
    return _flatten(system, ab, s, items, _lat(t0, engine), hp, llm.stats().get("calls", 0) - calls0)


ALLOW_CPU_LATENCY = False


def _lat(t0: float, engine) -> float | None:
    if engine.device != "cuda" and not ALLOW_CPU_LATENCY:
        return None
    return round((time.perf_counter() - t0) * 1000, 2)


# ============================================================================ 11. validate
X_TICKS = ("x", "yes", "y", "1", "true", "✓", "✔")


REL_COLUMNS = ("rel", "expert_rel", "draft_rel", "score")
REASON_COLUMNS = ("reason", "comment", "draft_reason", "expert_reason")


def cmd_import(a) -> int:
    """The expert's own scores file (CSV: scenario_id, policy_id, rel|draft_rel, optional reason) -> labels/returns/
    <expert>.xlsx, filled into the blank form made by draft. Values are copied unchanged; any gap or bad value
    refuses (nothing is filled in for the expert). Status draft|final goes into labels/label_source.json and the report."""
    import hashlib
    from openpyxl import load_workbook
    src = Path(a.scores or "")
    if not src.is_file():
        raise Refuse(f"--scores file not found: {src}")
    status = (a.label_status or "").strip().lower()
    if status not in ("draft", "final"):
        raise Refuse("--label-status must be draft or final (the expert's own word for the file)")
    expert = (a.experts or "E1").split(",")[0].strip()
    if not SCEN_SHA.exists():
        raise Refuse("run --mode draft first (it freezes the scenarios and makes the blank form)")
    ok, why = frozen_ok()
    if not ok:
        raise Refuse(why)
    scen = load_profiles(SCEN_CSV)
    form = FORMS_DIR / f"{expert}.xlsx"
    if not form.exists():
        raise Refuse(f"{_rel(form)} not found: run --mode draft with --experts {expert}")
    sids = [x["id"] for x in scen]
    wb = load_workbook(form)
    pol_ids = None
    rows = C.read_csv(src)
    if not rows:
        raise Refuse(f"{src.name} is empty")
    cols = set(rows[0])
    relc = next((c for c in REL_COLUMNS if c in cols), None)
    resc = next((c for c in REASON_COLUMNS if c in cols), None)
    if not {"scenario_id", "policy_id"} <= cols or relc is None:
        raise Refuse(f"{src.name}: needs columns scenario_id, policy_id and one of {REL_COLUMNS}; has {sorted(cols)}")
    got, errs = {}, []
    for i, r in enumerate(rows, 2):
        sid = (r["scenario_id"] or "").strip()
        sid = f"{int(sid):03d}" if sid.isdigit() else sid
        pid, v = (r["policy_id"] or "").strip(), (r[relc] or "").strip()
        if (sid, pid) in got:
            errs.append(f"row {i}: duplicate {sid} {pid}")
        if v not in ("0", "1", "2", "3"):
            errs.append(f"row {i}: {sid} {pid} score {v!r} is not 0-3")
            continue
        got[(sid, pid)] = (int(v), (r.get(resc) or "").strip() if resc else "")
    filled = 0
    for sid in sids:
        name = f"S{sid}"
        if name not in wb.sheetnames:
            errs.append(f"form has no sheet {name}")
            continue
        ws = wb[name]
        head = next((row[0].row for row in ws.iter_rows() if str(row[0].value or "").strip() == "policy_id"), None)
        heads = {str(ws.cell(head, j).value or "").strip(): j for j in range(1, 12)} if head else {}
        if "rel (0-3)" not in heads:
            errs.append(f"{name}: no rel column in the form")
            continue
        sheet_pids = []
        for rr in range(head + 1, ws.max_row + 1):
            pid = str(ws.cell(rr, 1).value or "").strip()
            if not pid:
                continue
            sheet_pids.append(pid)
            if (sid, pid) not in got:
                errs.append(f"{sid} {pid}: no score in {src.name}")
                continue
            rel, reason = got[(sid, pid)]
            ws.cell(rr, heads["rel (0-3)"], rel)
            if "comment" in heads and reason:
                ws.cell(rr, heads["comment"], reason[:1000])
            filled += 1
        pol_ids = pol_ids or sheet_pids
    extra = sorted({k for k in got if k[0] not in sids or (pol_ids and k[1] not in pol_ids)})
    if extra:
        errs.append(f"{len(extra)} scores for scenarios/policies not in the frozen set, e.g. {extra[:3]}")
    if errs:
        raise Refuse(f"{src.name}: {len(errs)} problem(s), nothing written: " + " | ".join(errs[:12]))
    RETURNS_DIR.mkdir(parents=True, exist_ok=True)
    dst = RETURNS_DIR / f"{expert}.xlsx"
    if dst.exists():
        old = RETURNS_DIR / "old"
        old.mkdir(exist_ok=True)
        shutil.move(str(dst), str(old / f"{expert}_{time.strftime('%Y%m%d-%H%M%S')}.xlsx"))
    wb.save(dst)
    meta = {"expert": expert, "file": src.name, "sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
            "status": status, "rows": filled, "scenarios_sha256": SCEN_SHA.read_text(encoding="utf-8").split()[0],
            "imported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "how": "the expert's own scores file, copied unchanged into the form (no value added or changed)"}
    C.atomic_write_text(LABEL_SOURCE, json.dumps(meta, indent=2))
    say(f"IMPORT done: {filled} scores from {src.name} ({status.upper()}) -> {_rel(dst)}; next: validate, final")
    return 0


def label_source() -> dict:
    try:
        d = json.loads(LABEL_SOURCE.read_text(encoding="utf-8"))
        return d if d.get("scenarios_sha256") == SCEN_SHA.read_text(encoding="utf-8").split()[0] else {}
    except (OSError, ValueError):
        return {}


DRAFT_LABELS_BANNER = ("> # ⚠ PRELIMINARY — EXPERT'S DRAFT LABELS\n> These numbers use the expert's **draft** scores "
                       "(file `{file}`). The expert's final scores are still to come; re-run import (--label-status final), "
                       "validate and final when they arrive. Do not present these as final results.\n")


def read_workbook(path: Path, scen_ids: list[str], pol_ids: list[str]) -> dict:
    """{'expert', 'labels': {(sid, pid): rel|None}, 'no_suitable': {sid: bool}, 'errors', 'warnings', 'missing'}."""
    from openpyxl import load_workbook
    out = {"file": path.name, "expert": path.stem, "labels": {}, "no_suitable": {}, "errors": [], "warnings": [],
           "missing": []}
    try:
        wb = load_workbook(path, data_only=True)
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"cannot open: {type(e).__name__}: {e}")
        return out
    if "instructions" in wb.sheetnames:
        eid = str(wb["instructions"]["B2"].value or "").strip()
        if eid and eid != path.stem.removesuffix("_retest"):
            out["errors"].append(f"expert_id in the workbook is {eid!r} but the file is named {path.name}")
        out["expert"] = eid or path.stem
    want = {f"S{s}" for s in scen_ids}
    got = set(wb.sheetnames) - {"instructions", "catalogue"}
    if want - got:
        out["errors"].append(f"missing scenario sheets {sorted(want - got)}")
    if got - want:
        out["errors"].append(f"unexpected sheets {sorted(got - want)}")
    for sid in scen_ids:
        name = f"S{sid}"
        if name not in wb.sheetnames:
            continue
        ws = wb[name]
        head_row, ns_cell = None, None
        for row in ws.iter_rows(min_row=1, max_row=ws.max_row):
            a = str(row[0].value or "").strip()
            if a == "no_suitable_policy":
                ns_cell = ws.cell(row[0].row, 3)
            if a == "policy_id":
                head_row = row[0].row
                break
        if head_row is None:
            out["errors"].append(f"{name}: no 'policy_id' header row")
            continue
        heads = {str(ws.cell(head_row, j).value or "").strip(): j for j in range(1, 12)}
        rel_col = heads.get("rel (0-3)")
        draft_col = heads.get("AI draft (0-3)")
        if rel_col is None:
            out["errors"].append(f"{name}: no 'rel (0-3)' column")
            continue
        ns = str(ns_cell.value or "").strip().lower() if ns_cell is not None else ""
        out["no_suitable"][sid] = ns in X_TICKS
        if ns and ns not in X_TICKS:
            out["warnings"].append(f"{name}!{ns_cell.coordinate}: no_suitable_policy {ns!r} read as not ticked")
        seen = set()
        for r in range(head_row + 1, head_row + 1 + len(pol_ids) + 5):
            pid = str(ws.cell(r, 1).value or "").strip()
            if not pid:
                continue
            if pid not in pol_ids:
                out["errors"].append(f"{name}!A{r}: unknown policy_id {pid!r}")
                continue
            seen.add(pid)
            v = ws.cell(r, rel_col).value
            if draft_col:
                out.setdefault("shown_draft", {})[(sid, pid)] = ws.cell(r, draft_col).value
            if v is None or str(v).strip() == "":
                out["labels"][(sid, pid)] = None
                out["missing"].append(f"{name}!{ws.cell(r, rel_col).coordinate} ({pid})")
                continue
            try:
                f = float(v)
            except (TypeError, ValueError):
                out["errors"].append(f"{name}!{ws.cell(r, rel_col).coordinate} ({pid}): rel {v!r} is not a number")
                continue
            if not f.is_integer() or not 0 <= f <= 3:
                out["errors"].append(f"{name}!{ws.cell(r, rel_col).coordinate} ({pid}): rel {v!r} is not an integer 0-3")
                continue
            out["labels"][(sid, pid)] = int(f)
        if set(pol_ids) - seen:
            out["errors"].append(f"{name}: policies missing from the sheet {sorted(set(pol_ids) - seen)}")
        rels = [out["labels"].get((sid, p)) for p in pol_ids]
        if out["no_suitable"].get(sid) and any(x is not None and x >= 2 for x in rels):
            out["warnings"].append(f"{name}: no_suitable_policy ticked but a policy has rel >= 2 (contradiction)")
    return out


def cmd_validate(a) -> int:
    doc = doc_fallbacks()
    ok, msg = frozen_ok()
    if not ok:
        raise Refuse(f"scenarios not frozen or changed: {msg}")
    scen = load_profiles(SCEN_CSV)
    sids = [s["id"] for s in scen]
    pol_ids = json.loads((C.BUNDLE_DIR / "policy_ids.json").read_text(encoding="utf-8"))
    all_files = sorted(RETURNS_DIR.glob("*.xlsx")) if RETURNS_DIR.exists() else []
    files = [p for p in all_files if not is_retest(p)]
    if not files:
        raise Refuse(f"no returned workbooks in {_rel(RETURNS_DIR)}")
    wbs = [read_workbook(p, sids, pol_ids) for p in files]
    errors, warnings = [], []
    ids = Counter(w["expert"] for w in wbs)
    errors += [f"expert id {e!r} appears in {n} workbooks" for e, n in ids.items() if n > 1]
    sig = defaultdict(list)
    for w in wbs:
        sig[json.dumps(sorted((f"{k[0]}|{k[1]}", v) for k, v in w["labels"].items()))].append(w["file"])
    errors += [f"identical labels in {fs} (copied workbook?)" for fs in sig.values() if len(fs) > 1]
    for w in wbs:
        errors += [f"{w['file']}: {e}" for e in w["errors"]]
        warnings += [f"{w['file']}: {x}" for x in w["warnings"]]
        if w["missing"]:
            warnings.append(f"{w['file']}: {len(w['missing'])} empty rel cells: {w['missing'][:20]}"
                            + (" ..." if len(w["missing"]) > 20 else ""))
    valid = [w for w in wbs if not w["errors"]]
    experts = [w["expert"] for w in valid]
    items = [(s, p) for s in sids for p in pol_ids]
    units = [[w["labels"].get(it) for w in valid] for it in items]
    alpha = krippendorff_alpha_ordinal(units) if len(valid) >= 2 else float("nan")
    alpha_pkg = None
    try:
        import krippendorff as KP
        mat = np.array([[np.nan if x is None else x for x in u] for u in units], dtype=float).T
        alpha_pkg = float(KP.alpha(reliability_data=mat, level_of_measurement="ordinal")) if len(valid) >= 2 else None
    except Exception as e:  # noqa: BLE001
        alpha_pkg = f"krippendorff package unavailable ({type(e).__name__})"
    kappas = {}
    for i in range(len(valid)):
        for j in range(i + 1, len(valid)):
            pairs = [(valid[i]["labels"].get(it), valid[j]["labels"].get(it)) for it in items]
            pairs = [(x, y) for x, y in pairs if x is not None and y is not None]
            kappas[f"{valid[i]['expert']}-{valid[j]['expert']}"] = {
                "kappa_quadratic": quadratic_kappa([x for x, _ in pairs], [y for _, y in pairs]), "n_items": len(pairs)}
    flag = []
    for it, u in zip(items, units):
        r = [x for x in u if x is not None]
        if len(r) >= 2 and max(r) - min(r) >= 2:
            flag.append({"scenario_id": it[0], "policy_id": it[1], **{e: x for e, x in zip(experts, u)},
                         "range": max(r) - min(r)})
    for w in valid:
        for sid in sids:
            if w["no_suitable"].get(sid) and any((w["labels"].get((sid, p)) or 0) >= 2 for p in pol_ids):
                flag.append({"scenario_id": sid, "policy_id": "*", w["expert"]: "no_suitable ticked with rel>=2",
                             "range": ""})
    C.atomic_write_csv(TO_ADJ_CSV, flag, ["scenario_id", "policy_id", *experts, "range"])
    agree = {"krippendorff_alpha_ordinal": alpha, "krippendorff_package_check": alpha_pkg, "pairwise": kappas,
             "experts": experts, "n_items": len(items), "items_flagged_range_ge_2": len(flag),
             "files": {w["file"]: sha256_file(RETURNS_DIR / w["file"]) for w in wbs}, "created_at": C.now_iso()}
    agree["ai_drafts"] = ai_draft_stats(valid, sids, pol_ids)
    agree["retest"] = retest_stats(valid, all_files, pol_ids, warnings)
    agree["files"] = {p.name: sha256_file(p) for p in all_files}
    agree["min_experts"] = min_experts()
    if agree["ai_drafts"].get("mode", "").startswith("reference"):
        d = agree["ai_drafts"]
        say(f"blind expert labels vs the AI drafts (never shown to him): exact agreement {d['blind_exact_share']}, "
            f"quadratic kappa {d['blind_kappa']} on {d['blind_n']} items")
    if agree["ai_drafts"].get("used"):
        d = agree["ai_drafts"]
        say(f"AI drafts: expert changed {d['changed']}/{d['shown']} shown drafts ({d['changed_share']:.1%}); blind items "
            f"exact agreement {d['blind_exact_share']} and quadratic kappa {d['blind_kappa']} (n={d['blind_n']})")
        if d["shown"] and d["changed"] == 0:
            warnings.append("the expert changed NONE of the AI drafts: check that every row was really reviewed")
        if d["blind_missing"]:
            warnings.append(f"{d['blind_missing']} blind items (no draft) are still empty: the expert must score them")
    if agree["retest"].get("found") and "kappa" in agree["retest"]:
        r = agree["retest"]
        say(f"re-rating ({r['file']}): exact agreement {r['exact_share']:.1%}, quadratic kappa {r['kappa']:.3f} "
            f"on {r['n']} items")
    C.atomic_write_json(REPORTS_DIR / "agreement.json", agree)
    passed = not errors and len(valid) >= min_experts()
    C.atomic_write_json(VALIDATE_STATE, {"passed": passed, "files": agree["files"], "errors": errors,
                                         "min_experts": min_experts(),
                                         "warnings": warnings, "scenarios_sha256": scenario_sha(),
                                         "created_at": C.now_iso()})
    if len(valid) >= 2:
        say(f"VALIDATE: {len(wbs)} workbooks, {len(valid)} valid; Krippendorff alpha (ordinal) "
            f"{alpha:.3f}" + (f" (package {alpha_pkg:.3f})" if isinstance(alpha_pkg, float) else "") +
            f"; pairwise quadratic kappa " + ", ".join(f"{k} {v['kappa_quadratic']:.3f}" for k, v in kappas.items()))
    else:
        say(f"VALIDATE: {len(wbs)} workbook(s), {len(valid)} valid; agreement between experts needs 2+ experts "
            f"(not computable with {len(valid)})")
    say(f"{len(flag)} items flagged for adjudication -> {_rel(TO_ADJ_CSV)}")
    for e in errors:
        say(f"ERROR: {e}")
    for w in warnings:
        say(f"warning: {w}")
    if len(valid) < min_experts():
        say(f"FAIL: fewer than {min_experts()} valid expert workbook(s) (config.PHASE6_MIN_EXPERTS)")
    return 0 if passed else 1


def ai_draft_stats(valid: list[dict], sids: list[str], pol_ids: list[str]) -> dict:
    """AI draft vs the expert's final score. Shown drafts: share changed. Blind items: real agreement."""
    ok, why = drafts_status(scen_version())
    if not ok:
        return {"used": False, "mode": "none", "why": why}
    meta = json.loads((SCEN_DIR / "draft_meta.json").read_text(encoding="utf-8")) if (SCEN_DIR / "draft_meta.json").exists() else {}
    drafts = {(r["scenario_id"], r["policy_id"]): int(r["draft_rel"]) for r in C.read_csv(AI_DRAFTS_CSV)}
    shown_in_form = bool((meta.get("ai_drafts") or {}).get("used"))
    if shown_in_form:
        blind = {tuple(x.split("|")) for x in (meta.get("ai_drafts") or {}).get("blind_items", [])}
    else:                                   # blind form: every item is "blind"; the drafts are only a comparison
        blind = set(drafts)
    out = {"used": shown_in_form, "mode": "drafts shown" if shown_in_form else "reference only (not shown)",
           "drafts_sha256": sha256_file(AI_DRAFTS_CSV), "per_expert": {}}
    for w in valid:
        shown = [(k, drafts[k], v) for k, v in w["labels"].items() if k in drafts and k not in blind and v is not None]
        bl = [(k, drafts[k], v) for k, v in w["labels"].items() if k in blind and v is not None]
        changed = [x for x in shown if x[1] != x[2]]
        out["per_expert"][w["expert"]] = {
            "shown": len(shown), "changed": len(changed),
            "changed_share": (len(changed) / len(shown)) if shown else float("nan"),
            "changed_by_2_or_more": sum(1 for x in changed if abs(x[1] - x[2]) >= 2),
            "blind_n": len(bl), "blind_missing": sum(1 for k in blind if w["labels"].get(k) is None),
            "blind_exact_share": round(sum(1 for x in bl if x[1] == x[2]) / len(bl), 4) if bl else None,
            "blind_kappa": round(quadratic_kappa([x[1] for x in bl], [x[2] for x in bl]), 4) if len(bl) >= 2 else None,
            "changes": [{"scenario_id": k[0], "policy_id": k[1], "draft": d, "expert": v} for k, d, v in changed]}
    first = next(iter(out["per_expert"].values()), {})
    out.update({k: first.get(k) for k in ("shown", "changed", "changed_share", "changed_by_2_or_more", "blind_n",
                                          "blind_missing", "blind_exact_share", "blind_kappa")})
    return out


def retest_stats(valid: list[dict], files: list[Path], pol_ids: list[str], warnings: list[str]) -> dict:
    """The expert's re-rating sheet (<expert>_retest.xlsx) against the main form: intra-rater consistency."""
    rt = [p for p in files if is_retest(p)]
    if not rt:
        return {"found": False}
    meta = json.loads((SCEN_DIR / "draft_meta.json").read_text(encoding="utf-8")) if (SCEN_DIR / "draft_meta.json").exists() else {}
    rids = meta.get("retest_scenarios") or []
    p = rt[0]
    w = read_workbook(p, rids, pol_ids)
    if w["errors"]:
        warnings += [f"{p.name}: {e}" for e in w["errors"]]
        return {"found": True, "file": p.name, "errors": w["errors"]}
    main = next((m for m in valid if m["expert"] == w["expert"]), valid[0] if valid else None)
    if main is None:
        return {"found": True, "file": p.name, "errors": ["no main workbook to compare with"]}
    pairs = [(main["labels"].get(k), v) for k, v in w["labels"].items()]
    pairs = [(x, y) for x, y in pairs if x is not None and y is not None]
    return {"found": True, "file": p.name, "scenarios": rids, "n": len(pairs),
            "exact_share": (sum(1 for x, y in pairs if x == y) / len(pairs)) if pairs else float("nan"),
            "kappa": quadratic_kappa([x for x, _ in pairs], [y for _, y in pairs]) if len(pairs) >= 2 else float("nan")}


# ============================================================================ 12. final
def final_labels(valid: list[dict], sids: list[str], pol_ids: list[str]) -> tuple[dict, dict, list[dict]]:
    labels: dict[str, dict[str, int]] = {s: {} for s in sids}
    unlabelled = []
    for s in sids:
        for p in pol_ids:
            r = [w["labels"].get((s, p)) for w in valid]
            r = [x for x in r if x is not None]
            if r:
                labels[s][p] = round_half_up(float(np.median(r)))
    adj = []
    if ADJ_CSV.exists():
        for i, row in enumerate(C.read_csv(ADJ_CSV), 2):
            s, p, rv = (row.get("scenario_id") or "").strip(), (row.get("policy_id") or "").strip(), \
                (row.get("rel") or "").strip()
            if s not in labels or p not in pol_ids or rv not in ("0", "1", "2", "3"):
                raise Refuse(f"{_rel(ADJ_CSV)} row {i}: bad scenario/policy/rel ({s}, {p}, {rv})")
            labels[s][p] = int(rv)
            adj.append({"scenario_id": s, "policy_id": p, "rel": int(rv), "adjudicator": row.get("adjudicator", ""),
                        "note": row.get("note", "")})
    expected_none = {}
    for s in sids:
        ticks = sum(1 for w in valid if w["no_suitable"].get(s))
        expected_none[s] = ticks > len(valid) / 2 or (labels[s] and all(v == 0 for v in labels[s].values()))
    return labels, expected_none, adj


PREVIEW_BANNER = ("> # ⚠ PREVIEW — NOT EXPERT RESULTS\n> The labels behind these numbers are **AI drafts (Claude)**, not "
                  "expert scores. Use this only to look at the pipeline. The real results come from `--mode final` after "
                  "the expert's form is in `labels/returns/`, and are written to `reports/report.md`.\n")


def cmd_final(a) -> int:
    """final with the expert's labels; --preview-ai: the same metrics with the AI drafts as stand-in labels, written to
    reports/preview_ai/ with a banner (never to reports/report.md, never in HANDOFF 6)."""
    global REPORTS_DIR
    preview = bool(getattr(a, "preview_ai", False))
    saved = REPORTS_DIR
    if preview:
        REPORTS_DIR = saved / "preview_ai"
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        return _cmd_final(a, preview)
    finally:
        REPORTS_DIR = saved


def _ai_pseudo_expert(sids: list[str], pol_ids: list[str]) -> dict:
    ok, why = drafts_status(scen_version())
    if not ok:
        raise Refuse(f"--preview-ai needs AI drafts for this scenario set: {why}")
    drafts = {(r["scenario_id"], r["policy_id"]): int(r["draft_rel"]) for r in C.read_csv(AI_DRAFTS_CSV)}
    if set(drafts) != {(s, p) for s in sids for p in pol_ids}:
        raise Refuse(f"{_rel(AI_DRAFTS_CSV)} does not cover every scenario x policy")
    return {"file": "ai_drafts.csv", "expert": "AI-draft (Claude) — PREVIEW", "labels": drafts,
            "no_suitable": {s: all(drafts[(s, p)] == 0 for p in pol_ids) for s in sids}, "errors": [], "warnings": [],
            "missing": []}


def _cmd_final(a, preview: bool) -> int:
    ok, msg = frozen_ok()
    if not ok:
        raise Refuse(f"scenarios not frozen or changed: {msg}")
    all_files = sorted(RETURNS_DIR.glob("*.xlsx")) if RETURNS_DIR.exists() else []
    files = [p for p in all_files if not is_retest(p)]
    if preview:
        pass
    elif not VALIDATE_STATE.exists():
        raise Refuse("validate has not run: run --mode validate first")
    st = json.loads(VALIDATE_STATE.read_text(encoding="utf-8")) if not preview else {}
    cur = {p.name: sha256_file(p) for p in all_files}
    if not preview and (not st.get("passed") or st.get("files") != cur):
        raise Refuse("validate has not passed on the CURRENT returned workbooks (files changed or validate failed): "
                     "rerun --mode validate")
    if not SYSTEM_RUNS.exists() or not RUN_META.exists():
        raise Refuse("runs/system_runs.csv missing: run --mode run first")
    meta = json.loads(RUN_META.read_text(encoding="utf-8"))
    lock = json.loads(WEIGHTS_LOCK.read_text(encoding="utf-8")) if WEIGHTS_LOCK.exists() else {}
    if meta.get("weights_sha256") != lock.get("weights_json_sha256") or \
            sha256_file(WEIGHTS_JSON) != lock.get("weights_json_sha256"):
        raise Refuse("system_runs.csv was made with other weights than runs/weights_lock.json: rerun --mode run")
    scen = load_profiles(SCEN_CSV)
    sids = [s["id"] for s in scen]
    group = {s["id"]: s["group"] for s in scen}
    notes = {s["id"]: s["notes"] for s in scen}
    pol_ids = json.loads((C.BUNDLE_DIR / "policy_ids.json").read_text(encoding="utf-8"))
    if preview:
        valid = [_ai_pseudo_expert(sids, pol_ids)]
        C.atomic_write_json(REPORTS_DIR / "agreement.json", {
            "experts": [], "n_items": len(sids) * len(pol_ids), "pairwise": {}, "krippendorff_alpha_ordinal": float("nan"),
            "items_flagged_range_ge_2": 0, "ai_drafts": {"used": False, "mode": "preview"}, "retest": {"found": None},
            "preview": True, "created_at": C.now_iso()})
    else:
        wbs = [read_workbook(p, sids, pol_ids) for p in files]
        valid = [w for w in wbs if not w["errors"]]
    if len(valid) < min_experts():
        raise Refuse(f"final needs at least {min_experts()} valid expert workbook(s) (found {len(valid)}; "
                     f"config.PHASE6_MIN_EXPERTS)")
    labels, expected_none, adj = final_labels(valid, sids, pol_ids)
    runs = C.read_csv(SYSTEM_RUNS)
    lists: dict[tuple, dict] = defaultdict(lambda: {"ranked": [], "lat": None, "viol": 0, "n": 0, "error": ""})
    for r in runs:
        k = (r["system"], r["ablation"], r["scenario_id"])
        L = lists[k]
        L["error"] = L["error"] or r["error"]
        if r["latency_ms"]:
            L["lat"] = float(r["latency_ms"])
        if r["policy_id"]:
            L["ranked"].append((int(r["rank"]), r["policy_id"]))
            L["n"] += 1
            L["viol"] += r["mandatory_violation"] in ("True", "true", "1")
    for L in lists.values():
        L["ranked"] = [p for _, p in sorted(L["ranked"])]
    n_cand = {s: meta["phase3"][s]["n"] for s in sids}
    big = [s for s in sids if n_cand[s] > 3]
    per_rows, unlabelled_picks = [], []
    systems = sorted({(k[0], k[1]) for k in lists})
    for sys_, ab in systems:
        for s in sids:
            L = lists.get((sys_, ab, s))
            if L is None:
                continue
            na = L["error"].startswith(NOT_AVAILABLE_LEX) or L["error"].startswith("S7 skipped")
            lab = labels[s]
            for p in L["ranked"]:
                if p not in lab:
                    unlabelled_picks.append({"system": sys_, "ablation": ab, "scenario_id": s, "policy_id": p})
            rk = L["ranked"]
            per_rows.append({"system": sys_, "ablation": ab, "scenario_id": s, "group": group[s], "n_candidates": n_cand[s],
                             "not_available": na, "error": L["error"],
                             "ndcg3": ndcg_at_k(rk, lab), "mrr": mrr(rk, lab), "hit1": hit(rk, lab, 1),
                             "hit2": hit(rk, lab, 2), "recall3": recall(rk, lab), "precision3": precision(rk, lab),
                             "n_picks": L["n"], "violations": L["viol"], "returned_empty": L["n"] == 0,
                             "expected_no_result": bool(expected_none[s]), "latency_ms": L["lat"],
                             "picks": " ".join(rk)})
    metric_keys = ("ndcg3", "mrr", "hit1", "hit2", "recall3", "precision3")
    out_rows = []

    def summarize(rows: list[dict], subset: str) -> dict:
        d = {"subset": subset, "n_scenarios": len(rows)}
        for m in metric_keys:
            mean, lo, hi = bootstrap_ci([r[m] for r in rows])
            d[m], d[f"{m}_lo"], d[f"{m}_hi"] = mean, lo, hi
            d[f"{m}_n"] = sum(1 for r in rows if not math.isnan(r[m]))
        picks = sum(r["n_picks"] for r in rows)
        d["violation_rate"] = (sum(r["violations"] for r in rows) / picks) if picks else float("nan")
        exp = [r for r in rows if r["expected_no_result"]]
        nexp = [r for r in rows if not r["expected_no_result"]]
        d["no_result_expected"] = f"{sum(r['returned_empty'] for r in exp)}/{len(exp)} expected"
        d["no_result_not_expected"] = f"{sum(not r['returned_empty'] for r in nexp)}/{len(nexp)} not expected"
        lats = [r["latency_ms"] for r in rows if r["latency_ms"] is not None]
        d["latency_p50"] = float(np.percentile(lats, 50)) if lats else None
        d["latency_p95"] = float(np.percentile(lats, 95)) if lats else None
        return d

    for sys_, ab in systems:
        rows = [r for r in per_rows if r["system"] == sys_ and r["ablation"] == ab]
        if rows and all(r["not_available"] for r in rows):
            out_rows.append({"system": sys_, "ablation": ab, "subset": "all", "note": rows[0]["error"]})
            continue
        for subset, sel in [("all", rows), ("candidates>3", [r for r in rows if r["n_candidates"] > 3])] + \
                [(f"group:{g}", [r for r in rows if r["group"] == g]) for g in sorted({r["group"] for r in rows})]:
            if sel:
                out_rows.append({"system": sys_, "ablation": ab, **summarize(sel, subset), "note": ""})
    # statistics: S5 vs each other main system, paired Wilcoxon on NDCG@3, Holm
    from scipy.stats import wilcoxon
    s5 = {r["scenario_id"]: r["ndcg3"] for r in per_rows if r["system"] == "S5" and r["ablation"] == ""}
    pvals, tests = {}, {}
    for sys_ in sorted({k[0] for k in systems} - {"S5"}):
        o = {r["scenario_id"]: r["ndcg3"] for r in per_rows if r["system"] == sys_ and r["ablation"] == ""
             and not r["not_available"]}
        pairs = [(s5[s], o[s]) for s in sids if s in o and s in s5 and not math.isnan(s5[s]) and not math.isnan(o[s])]
        if len(pairs) < 2:
            continue
        diffs = [x - y for x, y in pairs]
        if all(abs(d) < 1e-12 for d in diffs):
            p = 1.0
        else:
            p = float(wilcoxon([x for x, _ in pairs], [y for _, y in pairs], zero_method="wilcox").pvalue)
        pvals[sys_] = p
        tests[sys_] = {"n_pairs": len(pairs), "mean_diff": float(np.mean(diffs)), "p": p}
    for k, v in holm(pvals).items():
        tests[k]["p_holm"] = v
    fails = []
    s1 = {r["scenario_id"]: r for r in per_rows if r["system"] == "S1" and r["ablation"] == ""}
    for r in per_rows:
        if r["system"] == "S5" and r["ablation"] == "" and not math.isnan(r["ndcg3"]):
            s1n = s1.get(r["scenario_id"], {}).get("ndcg3", float("nan"))
            if r["ndcg3"] < 0.5 or (not math.isnan(s1n) and r["ndcg3"] < s1n):
                fails.append({"scenario_id": r["scenario_id"], "group": r["group"], "s5_ndcg3": round(r["ndcg3"], 4),
                              "s1_ndcg3": round(s1n, 4) if not math.isnan(s1n) else "", "s5_picks": r["picks"],
                              "s1_picks": s1.get(r["scenario_id"], {}).get("picks", ""),
                              "labels": json.dumps({p: v for p, v in labels[r["scenario_id"]].items() if v > 0}),
                              "scenario_notes": notes[r["scenario_id"]]})
    mcols = sorted({k for r in out_rows for k in r}, key=lambda k: (k not in ("system", "ablation", "subset"), k))
    C.atomic_write_csv(REPORTS_DIR / "metrics.csv", out_rows, mcols)
    C.atomic_write_csv(REPORTS_DIR / "per_scenario.csv", per_rows, list(per_rows[0].keys()))
    C.atomic_write_csv(REPORTS_DIR / "failures.csv", fails,
                       ["scenario_id", "group", "s5_ndcg3", "s1_ndcg3", "s5_picks", "s1_picks", "labels", "scenario_notes"])
    agree = json.loads((REPORTS_DIR / "agreement.json").read_text(encoding="utf-8"))
    write_report(out_rows, tests, agree, meta, unlabelled_picks, fails, adj, valid, expected_none, big)
    if preview:
        rp = REPORTS_DIR / "report.md"
        C.atomic_write_text(rp, PREVIEW_BANNER + "\n" + rp.read_text(encoding="utf-8"))
        say(f"PREVIEW done (AI drafts as stand-in labels, NOT expert results): {_rel(rp)}")
        return 0
    ls = label_source()
    if ls.get("status") == "draft":
        rp = REPORTS_DIR / "report.md"
        C.atomic_write_text(rp, DRAFT_LABELS_BANNER.format(file=ls["file"]) + "\n" + rp.read_text(encoding="utf-8"))
        say(f"FINAL done on the expert's DRAFT labels (PRELIMINARY, banner added; HANDOFF 6 not written): {_rel(rp)}")
        return 0
    write_handoff6(out_rows, tests, agree, meta, valid, unlabelled_picks)
    say(f"FINAL done: {_rel(REPORTS_DIR / 'report.md')}")
    return 0


def _f(x, nd=3) -> str:
    return "–" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{nd}f}"


def annotation_lines(agree: dict, valid: list[dict], meta: dict) -> list[str]:
    d = agree.get("ai_drafts") or {}
    tuned = (meta.get("weights") or {}).get("tuned_on") or {}
    L = []
    if d.get("mode") == "preview":
        L += ["**PREVIEW: the labels are AI drafts (Claude), not expert scores.** No expert result is shown here."]
    elif d.get("mode", "").startswith("reference"):
        L += [f"Scores were given **blind by {len(valid)} domain expert{'s' if len(valid) > 1 else ''}** "
              f"({', '.join(w['expert'] for w in valid)}), who did not see any AI scores.",
              f"- For comparison only, an AI (Claude) drafted scores for the same items beforehand; they were never "
              f"shown to the expert and are not used in the metrics. AI vs expert: exact agreement "
              f"{d.get('blind_exact_share')}, quadratic kappa {d.get('blind_kappa')} on {d.get('blind_n')} items."]
    elif d.get("used"):
        L += [f"Scores were **drafted by an AI (Claude)** with a one-line reason each and **checked item by item by "
              f"{len(valid)} domain expert{'s' if len(valid) > 1 else ''}** ({', '.join(w['expert'] for w in valid)}), "
              f"who overwrote any draft they disagreed with. Only the expert's final scores are used.",
              f"- Drafts shown: {d.get('shown')}; changed by the expert: {d.get('changed')} ({_f(d.get('changed_share'), 3)}); "
              f"changed by 2 or more points: {d.get('changed_by_2_or_more')}.",
              f"- Blind items (about 10%, no draft shown, scored from scratch): {d.get('blind_n')}; exact agreement with "
              f"the hidden draft {d.get('blind_exact_share')}; quadratic kappa {d.get('blind_kappa')}.",
              "- Risk: the expert may lean towards the drafts (anchoring). The blind items measure how close an "
              "unaided judgement is to the draft."]
    else:
        ls = label_source()
        if ls:
            L.append(f"Scores come from expert {ls['expert']}'s own scores file `{ls['file']}` "
                     f"(sha256 {ls['sha256'][:12]}, {ls['rows']} scores, status **{ls['status'].upper()}**), copied "
                     f"unchanged into the form. The expert also wrote the scenarios (v3). How the expert produced the "
                     f"scores (by hand or tool-assisted) is as stated in the expert's signed note.")
        else:
            L.append(f"Scores were given blind by {len(valid)} expert(s) ({', '.join(w['expert'] for w in valid)}).")
    if tuned.get("method", "").startswith("design-doc defaults"):
        L.append("- Weights were NOT tuned: alpha/beta and the section weights are the design-doc defaults "
                 "(no dev labels).")
    return L


def agreement_line(agree: dict, adj: list) -> str:
    rt = agree.get("retest") or {}
    if agree.get("preview"):
        return "PREVIEW: no expert labels yet, so no agreement or consistency can be measured."
    if len(agree.get("experts") or []) >= 2:
        s = (f"Krippendorff's alpha (ordinal) over {agree['n_items']} items: {_f(agree['krippendorff_alpha_ordinal'])}. "
             f"Pairwise quadratic-weighted kappa: " + ", ".join(f"{k} {_f(v['kappa_quadratic'])}" for k, v in
                                                               agree["pairwise"].items()) +
             f". Items with an expert range ≥ 2: {agree['items_flagged_range_ge_2']}; adjudicated: {len(adj)}.")
    else:
        s = "Only one expert: agreement between experts cannot be computed."
    if rt.get("found") and "kappa" in rt:
        s += (f" Re-rating of {len(rt['scenarios'])} scenarios by the same expert: exact agreement "
              f"{_f(rt['exact_share'])}, quadratic kappa {_f(rt['kappa'])} on {rt['n']} items (intra-rater consistency).")
    elif not rt.get("found"):
        s += " No re-rating sheet was returned, so consistency was not measured."
    return s


def write_report(out_rows, tests, agree, meta, unlabelled, fails, adj, valid, expected_none, big) -> None:
    def row(r):
        if r.get("note"):
            return f"| {r['system']}{'-' + r['ablation'] if r['ablation'] else ''} | {r['note']} |" + " |" * 8
        return (f"| {r['system']}{'-' + r['ablation'] if r['ablation'] else ''} | {_f(r['ndcg3'])} "
                f"({_f(r['ndcg3_lo'], 2)}–{_f(r['ndcg3_hi'], 2)}) | {_f(r['mrr'])} | {_f(r['hit1'])} | {_f(r['hit2'])} | "
                f"{_f(r['recall3'])} | {_f(r['precision3'])} | {_f(r['violation_rate'])} | "
                f"{r['no_result_expected']}; {r['no_result_not_expected']} | "
                f"{_f(r['latency_p50'], 0)}/{_f(r['latency_p95'], 0)} |")
    head = ("| System | NDCG@3 (95% CI) | MRR | Hit≥1 | Hit≥2 | Recall@3 | P@3 | Violation rate | No-result | "
            "Latency P50/P95 ms |\n|---|---|---|---|---|---|---|---|---|---|")
    main = [r for r in out_rows if r.get("subset", "all") == "all" and r["system"] != "S5" and r["ablation"] == ""] + \
        [r for r in out_rows if r.get("subset", "all") == "all" and r["system"] == "S5" and r["ablation"] == ""]
    abl = [r for r in out_rows if r.get("subset", "all") == "all" and r["ablation"] != ""]
    sub = [r for r in out_rows if r.get("subset") == "candidates>3" and r["ablation"] == ""]
    lex = meta["lexical"]
    unv = [r for r in out_rows if r["system"] == "S5" and r["ablation"] == "" and r.get("subset") == "all"]
    L = ["# DualSurance Phase 6 evaluation report", "",
         f"Scenarios: {len(expected_none)} ({meta['scenario_version']}, sha256 {meta['scenarios_sha256'][:12]}); "
         f"experts: {', '.join(w['expert'] for w in valid)}; device {meta['device']} {meta.get('gpu') or ''}; "
         f"HyDE mode {meta['hyde_mode']}; weights alpha={meta['weights']['alpha']}, beta={meta['weights']['beta']} "
         f"(sha256 {meta['weights_sha256'][:12]}); lexical {lex['status']}.", "",
         "Relevance is judged per policy_id. Relevant = rel ≥ 2 for MRR, Recall and P@3. P@3 = relevant share of the "
         "picks actually shown (lists are never padded). NDCG@3 uses gains 2^rel − 1 against the ideal top 3 of all 20 "
         "labelled policies; it is undefined (left out) when every label is 0. CIs: 1000 bootstrap samples over "
         "scenarios, seed 42.", "", "## Main results (all scenarios)", "", head] + [row(r) for r in main] + \
        ["", f"Phase 5 latency baseline (T4, from submit): warm P50 27 ms / P95 488 ms. S5 latency here is "
             f"Engine.recommend(session=False) after the HyDE cache is warm.", "",
         f"## Scenarios with more than 3 candidates ({len(big)})", "",
         "With 3 or fewer candidates every SQL-based system returns the same set, so only the order can differ.", "",
         head] + [row(r) for r in sub] + ["", "## S5 ablations (all scenarios)", "", head] + [row(r) for r in abl] + \
        ["", "## S5 vs each system (paired Wilcoxon signed-rank on NDCG@3, Holm-corrected)", "",
         "| System | pairs | mean S5 − system | p | p (Holm) |", "|---|---|---|---|---|"] + \
        [f"| {k} | {v['n_pairs']} | {v['mean_diff']:+.3f} | {v['p']:.4f} | {v.get('p_holm', float('nan')):.4f} |"
         for k, v in tests.items()] + \
        ["", "## How the labels were made", ""] + annotation_lines(agree, valid, meta) + \
        ["", "## Agreement", "", agreement_line(agree, adj), "",
         "## Per group", "", "See metrics.csv (subset = group:<name>).", "",
         f"## Failures ({len(fails)})", "", "Scenarios where S5's NDCG@3 is below S1's or below 0.5: failures.csv.", "",
         "## Unlabelled picks (counted as rel 0, never imputed)", ""] + \
        ([f"- {u['system']}{'-' + u['ablation'] if u['ablation'] else ''} {u['scenario_id']}: {u['policy_id']}"
          for u in unlabelled[:60]] or ["- none"]) + \
        ["", "## Limitations", "",
         f"- Lexical signal: {lex['status']}. Live site: {lex['live_engine'].get('reason') or lex['live_engine']}" +
         (" — the site still runs without lexical until Phase 5 adopts the Phase 6 fix." if lex["method"] in ("a", "b")
          else " — every lexical row is 'not available', not a zero."),
         f"- n = {len(expected_none)} scenarios: CIs are wide; per-group numbers rest on 3–4 scenarios each.",
         ("- PREVIEW: the labels are AI drafts (Claude), no expert has labelled anything yet; an AI label favours "
          "AI rankers (S6), so S6's lead here says nothing about expert judgement." if agree.get("preview") else
          f"- {len(valid)} expert{'s' if len(valid) > 1 else ''} labelled the scenarios" +
          ("; with one expert there is no agreement between experts, only re-rating consistency."
           if len(valid) == 1 else ".")),
         ("- PREVIEW: no expert labels are used." if agree.get("preview") else
          "- Labels were AI-drafted and expert-checked (see 'How the labels were made')."
          if (agree.get("ai_drafts") or {}).get("used") else "- Labels were given blind by the expert (no AI drafts shown)."),
         f"- No-result accuracy rests on {sum(expected_none.values())} expected no-result scenario(s) (single positive).",
         "- S_struct uses the Phase 5 defaults (pass 1, relaxed fail 0, unknown and n/a left out): the doc has no table.",
         f"- Unverified share: {meta.get('unverified_share', 'see per_scenario.csv')}; unverified policies carry −0.05.",
         "- S4 ignores the SQL filter on purpose (analysis only); its violation rate shows what the filter prevents.",
         "- Claim settlement rates are shown on cards but never used in ranking (S5c is an ablation only).", "",
         "## Fallbacks", ""] + [f"- {f}" for f in dict.fromkeys(meta.get("fallbacks", []) + FALLBACKS)] + [""]
    C.atomic_write_text(REPORTS_DIR / "report.md", "\n".join(L))


def write_handoff6(out_rows, tests, agree, meta, valid, unlabelled) -> None:
    s5 = next((r for r in out_rows if r["system"] == "S5" and r["ablation"] == "" and r.get("subset") == "all"), {})
    handoff.write_handoff(6, {
        "Status": f"DONE (profile {C.PROFILE}; {len(valid)} experts; lexical {meta['lexical']['status']})",
        "Schema version": f"scenarios {meta['scenario_version']} sha256 {meta['scenarios_sha256'][:12]}; "
                          f"catalogue {str(meta['catalogue_version'])[:12]}; weights sha256 {meta['weights_sha256'][:12]}",
        "Files written": [_rel(p) for p in (SCEN_SHA, FORMS_DIR, PACKETS_DIR, WEIGHTS_JSON, WEIGHTS_LOCK, SYSTEM_RUNS,
                                            RUN_META, REPORTS_DIR / "tuning_report.md", REPORTS_DIR / "agreement.json",
                                            REPORTS_DIR / "metrics.csv", REPORTS_DIR / "per_scenario.csv",
                                            REPORTS_DIR / "failures.csv", REPORTS_DIR / "report.md")],
        "Functions exposed": ["phase6_eval.score_variant(engine, profile, *, hyde_mode, weights, section_table, options)",
                              "phase6_eval.load_profiles(path, id_col) -> validated scenarios",
                              "phase6_eval.ndcg_at_k / mrr / hit / recall / precision / krippendorff_alpha_ordinal",
                              "python run.py phase6 --mode draft|tune|run|validate|final"],
        "Counts": {"S5 NDCG@3": _f(s5.get("ndcg3")), "S5 vs others (Holm p)": {k: round(v.get("p_holm", float("nan")), 4)
                                                                               for k, v in tests.items()},
                   "Krippendorff alpha (ordinal)": _f(agree["krippendorff_alpha_ordinal"]),
                   "AI drafts changed by expert": (agree.get("ai_drafts") or {}).get("changed"),
                   "re-rating kappa": _f((agree.get("retest") or {}).get("kappa")),
                   "unlabelled picks": len(unlabelled), "gemini calls (run)": meta["llm_stats"].get("calls")},
        "Model IDs": meta["models"] | {"embed": f"{C.EMBED_MODEL} @ {meta['embed_revision']}"},
        "Tests": ["score_variant == Engine.recommend on 30 + 8 profiles (template): see notebook preflight",
                  f"S5 hard checks during run: {'PASS' if not meta['equality_problems'] else 'FAIL'}",
                  "metric unit tests, workbook round trip: notebook test cell"],
        "Known unknowns": [f"lexical: {meta['lexical']['status']}", "S_struct table: Phase 5 defaults",
                           f"F1: HYDE_MODE={meta['hyde_mode']}"] + meta.get("fallbacks", [])[:10],
        "Next phase must not assume": ["the scores generalise beyond 30 synthetic scenarios",
                                       "the live site uses the Phase 6 lexical signal (it does not until Phase 5 adopts it)",
                                       "expert labels are ground truth for real customers"],
    }, worker=C.WORKER)


# ============================================================================ 13. main
def _parse(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="run.py phase6")
    ap.add_argument("--mode", required=True, choices=MODES)
    ap.add_argument("--refreeze", action="store_true", help="draft: accept a changed scenarios.csv")
    ap.add_argument("--experts", default="", help="draft: comma-separated expert ids (default from the doc)")
    ap.add_argument("--allow-cpu", action="store_true", help="tune/run on CPU (slow; latency not comparable)")
    ap.add_argument("--fresh", action="store_true", help="run: ignore runs/partial.jsonl and start over")
    ap.add_argument("--ai-drafts-in-form", action="store_true",
                    help="draft: show the AI drafts in the expert's form (default: blind form, the expert scores alone)")
    ap.add_argument("--preview-ai", action="store_true",
                    help="final: preview the metrics with the AI drafts as stand-in labels (reports/preview_ai/, banner)")
    ap.add_argument("--scores", default="", help="import: the expert's scores CSV")
    ap.add_argument("--label-status", default="", help="import: draft or final")
    ap.add_argument("--defaults", action="store_true",
                    help="tune: no dev labels; lock the design-doc default weights (reported as NOT tuned)")
    return ap.parse_args(argv if argv is not None else [])


def main(argv: list[str] | None = None) -> int:
    global ALLOW_CPU_LATENCY
    a = _parse(argv)
    ALLOW_CPU_LATENCY = bool(a.allow_cpu)
    if C.IS_INTEGRATOR:
        C.ensure_dirs()
    for d in (SCEN_DIR, LABELS_DIR, RUNS_DIR, REPORTS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    if a.mode in ("tune", "run"):           # Phase 6's own call cap, for Phase 6 runs only
        cap = int(getattr(C, "PHASE6_MAX_CALLS", 400))
        os.environ["DUALSURANCE_MAX_CALLS"] = str(cap)
        C.MAX_CALLS_PER_RUN = cap
        llm.reset_stats()
        say(f"Gemini call cap for this {a.mode}: {cap} (PHASE6_MAX_CALLS)")
    fn = {"draft": cmd_draft, "tune": cmd_tune, "run": cmd_run, "validate": cmd_validate, "final": cmd_final,
          "import": cmd_import}[a.mode]
    try:
        return fn(a)
    except Refuse as e:
        say(f"REFUSED ({a.mode}): {e}")
        return 3


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
