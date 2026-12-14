"""DualSurance - Phase 5 - phase5_rank.py

Ranking engine: Phase 3 filter -> Phase 4 HyDE -> scoring v2 -> top 0-3 picks with verified, page-cited reasons.

  python run.py phase5              8 Phase 3 scenarios x {llm, template}: hard checks, scores, latency, HANDOFF 5
  python run.py phase5 --runs 10    warm runs per profile for the latency median / P95 (default 10)

Online API (Phase 5 app, Phase 6 evaluation)
  get_engine()                         -> Engine (loaded once per process; the app and the CLI share it)
  Engine.recommend(profile, *, hyde_mode=None, weights=None, diversity=True, session=True) -> dict (Result)
  Engine.start_speculative(partial_profile, visitor=None, delay=0.0)                         -> job_id
  Engine.get_result(profile, job_id=None)                                                    -> dict (Result)
  Engine.preview(profile)              -> {'eligible', 'unverified', 'no_result'}   (SQL filter only, ~5 ms)

Scoring v2 (per candidate policy = Phase 3 eligible_ids + unverified_ids)
  final = alpha*S_sem + beta*S_lex + (1-alpha-beta)*S_struct - 0.05*[unverified]
  S_sem    purpose-weighted mean cosine over the template sections known on BOTH sides (else whole-document cosine)
  S_lex    BGE-M3 sparse (lexical) matching score, min-max scaled within the candidates (1.0 if all equal / one)
  S_struct mean of the computable Phase 3 soft-rule results of the policy's best variant (pass 1, relaxed fail 0)
  v1 (logged only, for the Phase 6 ablation): cos + 0.02*soft_passed - 0.05*[unverified]

Writes: sessions/<W>/<sid>/{profile.json, filter_log.csv, filter_result.json (Phase 3), recommendation.json,
latency.json (one JSON line per request), hyde.txt (Phase 4 store)}; workers/member_<W>/phase5/{run_log.json,
samples/, app_log.jsonl}; cache/phase5/<W>/ (section vectors, lexical weights). Reads bundle/ only.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import io
import json
import os
import re
import statistics
import threading
import time
import traceback
import uuid
from collections import Counter, OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import numpy as np

import config as C
import handoff
import llm
import phase2_index as P2
import phase3_filter as F
import phase4_hyde as P4

PHASE5 = "phase5"
OUT_DIR = C.MY_WORKER_DIR / PHASE5
APP_LOG = OUT_DIR / "app_log.jsonl"
CACHE5 = C.CACHE_DIR / PHASE5 / C.WORKER
SCHEMA = "phase5-result-v1"

# ---------------------------------------------------------------------------- knobs (doc defaults)
DEFAULT_WEIGHTS = {"alpha": 0.5, "beta": 0.1}
UNVERIFIED_PENALTY = 0.05
V1_SOFT_BONUS = 0.02
DIVERSITY_MARGIN = 0.03
MAX_PICKS = int(getattr(C, "TOP_K", 3) or 3)
MAX_REASONS = 3
SPEC_TTL_S = 600            # speculative jobs expire after 10 minutes
SPEC_MAX_JOBS = 50          # ... and at most 50 are kept in memory
SPEC_MAX_PER_VISITOR = 2    # at most 2 jobs are started per visitor
SPEC_DEBOUNCE_S = 1.0       # step-4 changes restart the job after 1 s of quiet
VEC_CACHE_MAX = 2048
PRIMARY_PURPOSE_WEIGHT = 2.0   # primary : secondary purpose = 2 : 1, as in Phase 3
HYDE_MODES = ("llm", "template")

# >>> doc section 9c. Paste the decisions here (and in bundle/weights.json); while None the defaults are used and
# logged as fallbacks. Never guessed silently.
F1_DECISION: str | None = None          # e.g. "llm: Gemini HyDE beat the template on ... (doc F1)"
STRUCT_TABLE: dict | None = None        # {component: {"pass": 1.0, "relaxed": 0.0, "unknown": None, "n/a": None}}

# S_struct components (doc names) -> Phase 3 soft rule
STRUCT_COMPONENTS = {"term": "term", "sum_assured": "cover_capacity", "affordability": "budget",
                     "purpose": "purpose", "payment_mode": "payment_mode"}
STRUCT_DEFAULT_GRADES = {"pass": 1.0, "relaxed": 0.0, "fail": 0.0, "unknown": None, "n/a": None}

INSURER_DOMAINS = {"FAR": ("fareastislamilife.com",), "MET": ("metlife.com.bd",), "NLI": ("nlibd.com",)}
LOGO_NAMES = {"FAR": ("far", "fareast"), "MET": ("met", "metlife"), "NLI": ("nli", "national")}   # assets/logos stems
LOGO_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
            ".svg": "image/svg+xml"}
# claim settlement (IDRA annual report table): metric names in claim_metrics / master/claim_metrics.csv
CLAIM_METRIC_AMOUNT = "claim_settlement_pct_amount"
CLAIM_METRIC_COUNT = "claim_settlement_pct_count"
INDUSTRY_CODE = "ALL"
# display bands (DualSurance's own reading thresholds, not an IDRA rating): (min %, level, label)
CLAIM_LEVELS = ((90.0, "strong", "Strong claim record"), (70.0, "fair", "Average claim record"),
                (40.0, "weak", "Weak claim record"), (0.0, "poor", "High risk: most claim money unpaid"))
LIST_FIELDS = ("allowed_terms", "payment_modes", "riders", "key_exclusions", "covered_illnesses")
NOT_STATED = C.SUMMARY_NOT_STATED
NOT_SPECIFIED = P4.NOT_SPECIFIED
PLACEHOLDER_RX = re.compile(r"(?:<|&lt;)\s*official name", re.I)
URL_RX = re.compile(r"https?://[^\s|;,()<>\"']+")
WEBSITE_RX = re.compile(r"Website-sourced values \(no brochure page\):\s*(.*?)(?:\s+\|\s+|$)", re.S)

TYPE_LABELS = {"child_education": "child education", "money_back": "money back", "health_rider": "health rider",
               "whole_life": "whole life", "other": "other"}
MODE_WORDS = {"monthly": "monthly", "quarterly": "quarterly", "half_yearly": "half-yearly", "yearly": "yearly",
              "single": "as a single (one-time) payment"}
UNKNOWN_WORDS = {
    "payment_mode": "Payment modes are not stated", "term": "The allowed policy terms are not fully stated",
    "cover_capacity": "The maximum sum assured is not stated", "health": "Health cover is not stated",
    "budget": "The premium for your age is not stated", "islamic": "Shariah (Islamic) status is not stated",
    "purpose": "Whether it serves your goal could not be confirmed",
    "active": "Whether the plan is still sold is not stated",
    "min_entry_age": "The minimum entry age is not stated", "max_entry_age": "The maximum entry age is not stated",
    "maturity_at_min_term": "The maximum maturity age or minimum term is not stated",
}
MANDATORY_WORDS = {
    "verified": "are not verified in our catalogue", "active": "are no longer sold",
    "min_entry_age": "need applicants to be older", "max_entry_age": "do not accept applicants of your age",
    "maturity_at_min_term": "would run past their maximum maturity age at your age",
    "child_plan_needs_child": f"are child plans that need a child aged {F.CHILD_PLAN_MAX_CHILD_AGE} or younger",
}

FALLBACKS: list[str] = []
_FB_LOCK = threading.Lock()
_LOG_LOCK = threading.Lock()


# ============================================================================ small helpers
def note_fallback(msg: str) -> None:
    """Record a fallback; printed the first time (no silent fallbacks)."""
    with _FB_LOCK:
        if msg in FALLBACKS:
            return
        FALLBACKS.append(msg)
    print(f"[phase5] FALLBACK: {msg}")


def _rel(p: Path | str) -> str:
    try:
        return str(Path(p).resolve().relative_to(C.ROOT.resolve()))
    except ValueError:
        return str(p)


def _short(e: Any, n: int = 200) -> str:
    return re.sub(r"\s+", " ", str(e))[:n]


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _jsonable(v: Any) -> Any:
    if isinstance(v, dict):
        return {str(k): _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_jsonable(x) for x in v]
    if isinstance(v, np.generic):
        return v.item()
    if isinstance(v, np.ndarray):
        return v.tolist()
    if hasattr(v, "model_dump"):
        return v.model_dump(mode="json")
    return v


def group_bdt(x: Any) -> str:
    """150000 -> '1,50,000' (Bangladeshi lakh grouping)."""
    n = int(round(float(x)))
    s, neg = str(abs(n)), n < 0
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return ("-" if neg else "") + s


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None


def _int_str(v: Any) -> str:
    f = _num(v)
    return "" if f is None else (str(int(f)) if f.is_integer() else f"{f:g}")


def _positive(v: Any) -> bool:
    """A value that states a positive, meaningful fact: not NULL, not false/0, not empty."""
    if v is None or v is False:
        return False
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v != 0
    if isinstance(v, str):
        return bool(v.strip())
    if isinstance(v, (list, tuple, dict)):
        return len(v) > 0
    return bool(v)


def readable_type(t: str | None) -> str:
    if not t:
        return "type not stated"
    return TYPE_LABELS.get(t, t.replace("_", " "))


def company_name(code: str) -> str:
    name = C.COMPANY_NAMES.get(code)
    if not name or "<" in name:
        raise RuntimeError(f"config.COMPANY_NAMES has no usable name for {code!r}: {name!r}")
    return name


def file_route() -> str:
    """URL prefix of Gradio's file route for the installed Gradio: '/gradio_api/file=' (5.x and 6.x) or
    '/file=' (4.x). Checked against the version, never assumed."""
    try:
        import gradio
        major = int(str(gradio.__version__).split(".")[0])
    except Exception:  # noqa: BLE001 - CLI test without Gradio: the app checks again when it starts
        return "/gradio_api/file="
    return "/gradio_api/file=" if major >= 5 else "/file="


def log_app_error(sid: str | None, step: str, exc: BaseException) -> str:
    """Append to workers/member_<W>/phase5/app_log.jsonl. Returns the reference id shown to the visitor."""
    ref = sid or str(uuid.uuid4())
    rec = {"ts": C.now_iso(), "sid": ref, "session_saved": sid is not None, "step": step,
           "exception": type(exc).__name__, "message": _short(exc, 500),
           "traceback": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-4000:]}
    try:
        with _LOG_LOCK:
            APP_LOG.parent.mkdir(parents=True, exist_ok=True)
            with open(APP_LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as e:
        print(f"[phase5] could not write {APP_LOG}: {e}")
    return ref


# ============================================================================ data parsing
def find_logos() -> tuple[dict, dict]:
    """{code: data URI}. bundle/logos/<CODE>.* first, then assets/logos/ (any file whose name starts with the code
    or the insurer's short name, e.g. NLI.png, nli_logo.jpg, national-life.webp)."""
    logos, files = {}, {}
    for code in sorted(INSURER_DOMAINS):
        cands = []
        for d in (C.BUNDLE_DIR / "logos", Path(C.LOGOS_DIR)):
            if d.is_dir():
                cands += sorted(p for p in d.iterdir() if p.suffix.lower() in LOGO_EXT and
                                any(re.sub(r"[^a-z]", "", p.stem.lower()).startswith(k) for k in LOGO_NAMES[code]))
        if cands:
            p = cands[0]
            logos[code] = (f"data:{LOGO_EXT[p.suffix.lower()]};base64," +
                           base64.b64encode(p.read_bytes()).decode("ascii"))
            files[code] = _rel(p)
    missing = [c for c in INSURER_DOMAINS if c not in logos]
    if missing:
        note_fallback(f"no logo file for {missing} in bundle/logos or assets/logos: a text wordmark is shown")
    return logos, files


def claim_level(pct: float) -> tuple[str, str]:
    for lo, level, label in CLAIM_LEVELS:
        if pct >= lo:
            return level, label
    return CLAIM_LEVELS[-1][1], CLAIM_LEVELS[-1][2]


def parse_evidence(raw: Any) -> list[dict]:
    try:
        ev = json.loads(raw) if isinstance(raw, str) else (raw or [])
    except ValueError:
        return []
    out = []
    for e in ev if isinstance(ev, list) else []:
        if isinstance(e, dict) and e.get("field"):
            page = e.get("page")
            out.append({"field": str(e["field"]), "quote": str(e.get("quote") or ""),
                        "page": page if isinstance(page, int) and page > 0 else None,
                        "language": e.get("language") or ""})
    return out


def website_fields(notes: str | None) -> dict[str, str]:
    """'Website-sourced values (no brochure page): field: url; field: url' -> {field: url}."""
    out: dict[str, str] = {}
    for m in WEBSITE_RX.finditer(notes or ""):
        for item in m.group(1).split(";"):
            if ":" in item:
                field, url = item.split(":", 1)
                field = field.strip()
                if re.fullmatch(r"[a-z_]+", field):
                    out[field] = url.strip()
    return out


def insurer_url(url: str, code: str) -> str | None:
    """The URL if its host is the insurer's own domain (or a subdomain), else None."""
    url = url.strip().rstrip(".)")
    try:
        p = urlparse(url)
    except ValueError:
        return None
    host = (p.hostname or "").lower()
    if p.scheme not in ("http", "https") or not host:
        return None
    for d in INSURER_DOMAINS.get(code, ()):
        if host == d or host.endswith("." + d):
            return url
    return None


def first_insurer_url(notes: str | None, code: str) -> str | None:
    for m in URL_RX.finditer(notes or ""):
        u = insurer_url(m.group(0), code)
        if u:
            return u
    return None


# ============================================================================ the engine
class EngineError(RuntimeError):
    """The engine refuses to serve (e.g. the smoke check failed)."""


class Engine:
    """Loads the bundle, models and caches once; recommend() is thread-safe."""

    def __init__(self, *, verbose: bool = True):
        self.verbose = verbose
        self.load_ms: dict[str, float] = {}
        self.warnings: list[str] = []
        self._embed_lock = threading.Lock()
        self._lex_lock = threading.Lock()
        self._cache_lock = threading.Lock()
        self._jobs_lock = threading.Lock()
        self._vec_cache: OrderedDict[str, np.ndarray] = OrderedDict()
        self._lex_cache: OrderedDict[str, dict] = OrderedDict()
        self._jobs: OrderedDict[str, dict] = OrderedDict()
        self._visitors: dict[str, dict] = {}
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="p5-spec")
        self.counters = Counter()             # embed_calls, lexical_calls, embedded_texts, ...
        self.lexical = None
        t_all = time.perf_counter()
        for name, fn in (("bundle", self._load_bundle), ("policies", self._load_policies),
                         ("riders", self._load_riders), ("links", self._load_links),
                         ("weights", self._load_weights), ("embedder", self._load_embedder),
                         ("sections", self._load_sections), ("lexical", self._load_lexical)):
            t0 = time.perf_counter()
            fn()
            self.load_ms[name] = round((time.perf_counter() - t0) * 1000, 1)
            self._say(f"loaded {name:<9} {self.load_ms[name]:>9.1f} ms")
        self.load_ms["total"] = round((time.perf_counter() - t_all) * 1000, 1)
        self._say(f"engine ready in {self.load_ms['total'] / 1000:.1f} s on {self.device} | lexical "
                  f"{'on' if self.lexical else 'OFF'} | HYDE_MODE={self.hyde_mode}")

    def _say(self, msg: str) -> None:
        if self.verbose:
            print(f"[phase5] {msg}")

    # ------------------------------------------------------------------ loading
    def _load_bundle(self) -> None:
        self.manifest = P4.manifest()
        ids_path, vec_path = C.BUNDLE_DIR / "policy_ids.json", C.BUNDLE_DIR / "policy_vectors.npy"
        self.policy_ids: list[str] = json.loads(ids_path.read_text(encoding="utf-8"))
        self.vectors = np.load(vec_path).astype(np.float32)
        P2.check_vectors(self.vectors, len(self.policy_ids), _rel(vec_path))
        con = F.load_db()
        rows = [dict(r) for r in con.execute("SELECT * FROM policy_index ORDER BY vector_row")]
        self.row_of = {r["policy_id"]: int(r["vector_row"]) for r in rows}
        bad = [p for p, i in self.row_of.items() if i >= len(self.policy_ids) or self.policy_ids[i] != p]
        if bad or set(self.row_of) != set(self.policy_ids):
            raise EngineError(f"policy_index.vector_row does not match policy_ids.json for {bad or 'the id set'}")
        self.index_sha = {r["policy_id"]: r.get("summary_sha256") for r in rows}
        self.meta = {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM meta")}
        self.catalogue_version = F.db_cache()["catalogue_version"] or self.meta.get("catalogue_version")
        if self.manifest.get("catalogue_version") and self.catalogue_version != self.manifest["catalogue_version"]:
            raise EngineError(f"catalogue_version.txt {str(self.catalogue_version)[:12]} != manifest "
                              f"{self.manifest['catalogue_version'][:12]}: bundle half-synced or edited")
        self.embed_revision = (self.manifest.get("models") or {}).get("embed_revision") or self.meta.get("embed_revision")
        self.claims = [dict(r) for r in con.execute("SELECT * FROM claim_metrics")]
        self.claims_source = "bundle/dualsurance.db claim_metrics"
        master_claims = C.MASTER_DIR / "claim_metrics.csv"
        if not self.claims and master_claims.exists():
            self.claims = C.read_csv(master_claims)
            self.claims_source = _rel(master_claims)
            note_fallback(f"claim_metrics is empty in the bundle: using {_rel(master_claims)} until WORKER D "
                          f"rebuilds the bundle (python run.py bundle)")
        self.logos, self.logo_files = find_logos()
        residual = []
        for g in self.manifest.get("gates") or []:
            if "residual_unsupported" in str(g.get("gate", "")):
                residual += re.findall(r"[A-Z]{3}-\d{2}", str(g.get("detail", "")))
        self.residual_unsupported = sorted(set(residual))

    def _load_policies(self) -> None:
        cache = F.db_cache()
        self.variants: dict[str, dict] = {}
        self.by_policy: dict[str, list[str]] = {}
        for vid, row in cache["variants"].items():
            r = dict(row)
            r["_ev"] = parse_evidence(r.get("evidence_json"))
            r["_lists"] = {f: F._json_list(r.get(f)) for f in LIST_FIELDS}
            r["_web"] = website_fields(r.get("extraction_notes"))
            if PLACEHOLDER_RX.search(str(C.COMPANY_NAMES.get(r.get("company_code")) or "<")):
                raise EngineError(f"config.COMPANY_NAMES[{r.get('company_code')!r}] is missing or a placeholder")
            self.variants[vid] = r
            self.by_policy.setdefault(r["policy_id"], []).append(vid)
        if set(self.by_policy) != set(self.policy_ids):
            raise EngineError(f"policies table ids differ from policy_ids.json: "
                              f"{sorted(set(self.by_policy) ^ set(self.policy_ids))}")
        names: dict[str, set] = {}
        for r in self.variants.values():
            names.setdefault((r.get("policy_name") or "").strip().lower(), set()).add(r["policy_id"])
        self.shared_names = {n for n, pids in names.items() if n and len(pids) > 1}
        dates = sorted(str(r["reviewed_at"]) for r in self.variants.values() if r.get("reviewed_at"))
        self.data_as_of = dates[-1][:10] if dates else None
        if not self.data_as_of:
            note_fallback("no reviewed_at in the policies table: footer shows no data date")
        self.companies = sorted({r["company_code"] for r in self.variants.values()})
        self.max_entry_age_catalogue = max((r["max_entry_age"] for r in self.variants.values()
                                            if r.get("max_entry_age") is not None), default=None)
        self.min_entry_age_catalogue = min((r["min_entry_age"] for r in self.variants.values()
                                            if r.get("min_entry_age") is not None), default=None)

    def _load_riders(self) -> None:
        self.riders: dict[str, list[dict]] = {}
        for pid, rs in F.db_cache()["riders"].items():
            self.riders[pid] = [{**r, "_ev": parse_evidence(r.get("evidence"))} for r in rs]

    def _load_links(self) -> None:
        """Brochure PDFs (sha256 == source_sha256, served by the app) and whitelisted product pages."""
        self.brochure_path: dict[str, str | None] = {}
        self.link_report: dict[str, str] = {}
        checked: dict[str, tuple[str | None, str]] = {}
        for pid in self.policy_ids:
            v = self.variants[self.by_policy[pid][0]]
            rel, want = (v.get("source_file") or "").strip(), (v.get("source_sha256") or "").strip().lower()
            if rel not in checked:
                p = (C.ROOT / rel).resolve() if rel else None
                pol = Path(C.POLICIES_DIR).resolve()
                if not rel:
                    checked[rel] = (None, "no source_file")
                elif pol not in p.parents:
                    checked[rel] = (None, f"{rel} is outside {_rel(pol)}")
                elif not p.exists():
                    checked[rel] = (None, f"{rel} not found")
                elif not want:
                    checked[rel] = (None, f"{rel}: no source_sha256 to check against")
                elif llm.sha256_file(p) != want:
                    checked[rel] = (None, f"{rel}: sha256 differs from source_sha256")
                else:
                    checked[rel] = (str(p), "ok")
            self.brochure_path[pid], self.link_report[pid] = checked[rel]
        bad = {p: why for p, why in self.link_report.items() if why != "ok"}
        if bad:
            note_fallback(f"no brochure link for {len(bad)} policies ({'; '.join(f'{k}: {v}' for k, v in sorted(bad.items()))})")
        # product pages: master/source_documents.csv first, else the first insurer-domain URL in extraction_notes
        doc_urls: dict[str, str] = {}
        doc_brochure: dict[str, str] = {}
        if C.SOURCE_DOCUMENTS_CSV.exists():
            try:
                for r in C.read_csv(C.SOURCE_DOCUMENTS_CSV):
                    pid = (r.get("policy_id") or "").strip()
                    for col in ("product_page_url", "product_url", "page_url", "official_url", "url"):
                        if pid and (r.get(col) or "").strip():
                            doc_urls.setdefault(pid, r[col].strip())
                            break
                    for col in ("brochure_web_url", "brochure_url"):
                        if pid and (r.get(col) or "").strip().startswith("http"):
                            doc_brochure.setdefault(pid, r[col].strip())
                            break
            except Exception as e:  # noqa: BLE001
                note_fallback(f"{_rel(C.SOURCE_DOCUMENTS_CSV)} unreadable ({_short(e, 80)}): URLs from extraction_notes")
        self.product_url: dict[str, str | None] = {}
        for pid in self.policy_ids:
            code = self.variants[self.by_policy[pid][0]]["company_code"]
            url = insurer_url(doc_urls[pid], code) if pid in doc_urls else None
            if url is None:
                for vid in self.by_policy[pid]:
                    url = first_insurer_url(self.variants[vid].get("extraction_notes"), code)
                    if url:
                        break
            self.product_url[pid] = url
            if pid in doc_urls and url is None:
                note_fallback(f"{pid}: product_page_url {doc_urls[pid]!r} is not on {INSURER_DOMAINS.get(code)}: ignored")
        # web brochure (used when the app cannot serve the Drive PDF)
        self.brochure_web: dict[str, str | None] = {}
        for pid in self.policy_ids:
            code = self.variants[self.by_policy[pid][0]]["company_code"]
            self.brochure_web[pid] = insurer_url(doc_brochure[pid], code) if pid in doc_brochure else None
        # insurer homepage (scheme + host of an insurer-domain URL found in the data): every card gets an official link
        self.insurer_home: dict[str, str] = {}
        for v in self.variants.values():
            code = v["company_code"]
            for u in [self.product_url.get(v["policy_id"]) or ""] + URL_RX.findall(v.get("extraction_notes") or ""):
                ok = insurer_url(u, code) if u else None
                if ok and code not in self.insurer_home:
                    pr = urlparse(ok)
                    self.insurer_home[code] = f"{pr.scheme}://{pr.hostname}/"
        missing = [p for p, u in self.product_url.items() if not u]
        if missing:
            note_fallback(f"no product-page URL for {missing}: those cards link to the insurer's website "
                          f"(add rows to master/source_documents.csv for product pages)")
        no_home = sorted(set(INSURER_DOMAINS) - set(self.insurer_home))
        if no_home:
            note_fallback(f"no insurer website URL found in the data for {no_home}")

    def _load_weights(self) -> None:
        path = Path(getattr(C, "WEIGHTS_JSON", C.BUNDLE_DIR / "weights.json"))
        data: dict = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except ValueError as e:
                raise EngineError(f"{_rel(path)} is not valid JSON: {e}") from None
        else:
            note_fallback(f"{_rel(path)} not found: weights alpha={DEFAULT_WEIGHTS['alpha']}, "
                          f"beta={DEFAULT_WEIGHTS['beta']} (defaults)")
        self.base_weights = {"alpha": float(data.get("alpha", DEFAULT_WEIGHTS["alpha"])),
                             "beta": float(data.get("beta", DEFAULT_WEIGHTS["beta"]))}
        self.weights_source = _rel(path) if path.exists() else "defaults"
        _check_weights(self.base_weights)
        self.headings = P2.template_headings()
        self.section_table = _parse_section_table(data.get("section_weights"), self.headings)
        if self.section_table is None:
            note_fallback("doc 7.5 section-weights table missing: S_sem uses equal weights over the known sections")
        if STRUCT_TABLE is None:
            note_fallback("S_struct table missing from the doc: pass=1, relaxed fail=0, unknown and n/a left out")
        self.struct_grades = _parse_struct_table(STRUCT_TABLE)
        mode = getattr(C, "HYDE_MODE", None)
        if mode not in HYDE_MODES:
            note_fallback(f"config.HYDE_MODE is {mode!r}: using 'llm'")
            mode = "llm"
        self.hyde_mode = mode
        if F1_DECISION is None:
            note_fallback(f"F1 decision pending: HYDE_MODE='{mode}' is the default, not a documented decision")
        self.p95_target_ms = getattr(C, "PHASE5_P95_TARGET_MS", None)
        if self.p95_target_ms is None:
            note_fallback("no PHASE5_P95_TARGET_MS: latency is reported only (no PASS/FAIL gate)")

    def _load_embedder(self) -> None:
        self.embedder_info = P4.check_embedder()
        smoke = P4.smoke_check()
        self.smoke = smoke
        if not smoke.get("ran"):
            raise EngineError("smoke check could not run (no smoke_test in the manifest or no policy vectors): "
                              "refusing to serve, because query vectors cannot be shown to match the bundle")
        if smoke["problems"]:
            raise EngineError("smoke check failed, refusing to serve: " + "; ".join(smoke["problems"]))
        self.warnings += smoke.get("warnings") or []
        self.device = "cuda" if "cuda" in str(getattr(P2._EMBEDDER, "device", "")) else "cpu"
        if self.device == "cpu":
            self.warnings.append("embedding on CPU (~5.8 s per text): use a T4 GPU runtime for the live app")
        P2.embed_texts(["warm-up"], batch_size=1)   # first encode allocates buffers / CUDA kernels

    def _load_sections(self) -> None:
        """Every summary split into its 11 sections; known section bodies embedded once and cached."""
        self.sections: dict[str, list[dict]] = {}
        self.summary_text: dict[str, str] = {}
        stale = []
        for pid in self.policy_ids:
            text = P2.load_summary(pid)
            self.summary_text[pid] = text
            if self.index_sha.get(pid) and sha256_text(text) != self.index_sha[pid]:
                stale.append(pid)
            secs, _ = P2.parse_summary(text, self.headings)
            if [h for h, _ in secs] != self.headings:
                note_fallback(f"{pid}: summary headings differ from the template: S_sem uses the whole document")
                self.sections[pid] = [{"heading": h, "body": "", "known": False} for h in self.headings]
                continue
            self.sections[pid] = [{"heading": h, "body": b.strip(),
                                   "known": bool(b.strip()) and b.strip() != NOT_STATED} for h, b in secs]
        if stale:
            self.warnings.append(f"summary sha256 differs from policy_index for {stale}: bundle vectors may be stale")
        path = CACHE5 / f"section_vectors_{str(self.catalogue_version)[:12]}_{str(self.embed_revision)[:12]}.npz"
        want = [(f"{pid}|{i}", sha256_text(s["body"]), s["body"]) for pid in self.policy_ids
                for i, s in enumerate(self.sections[pid]) if s["known"]]
        old: dict[str, tuple[str, np.ndarray]] = {}
        if path.exists():
            try:
                z = P2.load_npz(path)
                old = {k: (s, v) for k, s, v in zip(z["keys"].tolist(), z["sha256"].tolist(), z["vectors"])}
            except Exception as e:  # noqa: BLE001
                note_fallback(f"{_rel(path)} unreadable ({_short(e, 80)}): rebuilding the section vectors")
        todo = [(k, s, t) for k, s, t in want if k not in old or old[k][0] != s]
        new = {}
        if todo:
            vecs = self._embed_raw([t for _, _, t in todo])
            new = {k: (s, v) for (k, s, _), v in zip(todo, vecs)}
        self.section_vecs: dict[str, np.ndarray] = {}
        for k, s, _ in want:
            self.section_vecs[k] = np.asarray((new.get(k) or old[k])[1], dtype=np.float32)
        if todo or set(old) != {k for k, _, _ in want}:
            keys = [k for k, _, _ in want]
            buf = io.BytesIO()
            np.savez(buf, keys=np.array(keys, dtype=str), sha256=np.array([s for _, s, _ in want], dtype=str),
                     vectors=np.stack([self.section_vecs[k] for k in keys]).astype(np.float32),
                     model=np.array(C.EMBED_MODEL), revision=np.array(str(self.embed_revision)),
                     created_at=np.array(C.now_iso()))
            C.atomic_write_bytes(path, buf.getvalue())
        self.section_cache = {"path": _rel(path), "sections_known": len(want), "embedded_now": len(todo),
                              "reused": len(want) - len(todo)}
        self._say(f"section vectors: {len(want)} known sections, {len(todo)} embedded now, "
                  f"{len(want) - len(todo)} reused from {_rel(path)}")

    def _load_lexical(self) -> None:
        """BGE-M3 sparse head via FlagEmbedding BGEM3FlagModel at the pinned revision. Any problem -> lexical OFF."""
        self.lexical = None
        self.lexical_info: dict = {"available": False}
        try:
            import torch
            cuda = bool(torch.cuda.is_available())
        except Exception:  # noqa: BLE001
            cuda = False
        try:
            from FlagEmbedding import BGEM3FlagModel
            import huggingface_hub
            from importlib.metadata import version as _v
            path = huggingface_hub.snapshot_download(
                C.EMBED_MODEL, revision=self.embed_revision, cache_dir=str(C.HF_MODELS_DIR),
                allow_patterns=["config.json", "tokenizer*", "sentencepiece.bpe.model", "special_tokens_map.json",
                                "model.safetensors", "colbert_linear.pt", "sparse_linear.pt"])
            if Path(path).name != self.embed_revision:
                raise RuntimeError(f"snapshot {Path(path).name} is not the pinned revision {self.embed_revision}")
            for f in ("sparse_linear.pt", "colbert_linear.pt"):   # without both, FlagEmbedding initialises the
                if not (Path(path) / f).exists():                 # sparse head randomly: never use that
                    raise RuntimeError(f"{f} missing in the BGE-M3 snapshot")
            model = BGEM3FlagModel(path, use_fp16=cuda, devices=["cuda:0"] if cuda else ["cpu"],
                                   normalize_embeddings=True)
            for attr in ("encode", "compute_lexical_matching_score"):
                if not callable(getattr(model, attr, None)):
                    raise RuntimeError(f"BGEM3FlagModel has no {attr}() in this FlagEmbedding version")
            try:
                fe_version = _v("FlagEmbedding")
            except Exception:  # noqa: BLE001
                fe_version = getattr(__import__("FlagEmbedding"), "__version__", "unknown")
            self.lexical = model
            self.lexical_info = {"available": True, "flagembedding": fe_version, "revision": Path(path).name,
                                 "device": "cuda" if cuda else "cpu", "fp16": cuda}
        except Exception as e:  # noqa: BLE001 - ImportError, download, RAM: the engine still serves without it
            self.lexical = None
            self.lexical_info = {"available": False, "reason": f"{type(e).__name__}: {_short(e, 200)}"}
            note_fallback(f"lexical signal unavailable ({self.lexical_info['reason']}): beta=0, "
                          f"alpha rescaled to alpha/(1-beta)")
            return
        texts = {pid: self.lexical_text(pid) for pid in self.policy_ids}
        path = CACHE5 / f"lexical_{str(self.catalogue_version)[:12]}_{str(self.embed_revision)[:12]}.json"
        old = {}
        if path.exists():
            try:
                old = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                old = {}
        todo = [p for p in self.policy_ids if (old.get(p) or {}).get("sha256") != sha256_text(texts[p])]
        if todo:
            ws = self._lexical_raw([texts[p] for p in todo])
            for p, w in zip(todo, ws):
                old[p] = {"sha256": sha256_text(texts[p]), "weights": w}
            C.atomic_write_json(path, {p: old[p] for p in self.policy_ids})
        self.policy_lexical = {p: old[p]["weights"] for p in self.policy_ids}
        self.lexical_info.update({"cache": _rel(path), "computed_now": len(todo)})

    # ------------------------------------------------------------------ encoders (locked, cached)
    def _embed_raw(self, texts: list[str]) -> np.ndarray:
        with self._embed_lock:                   # one shared model across Gradio's queue workers
            self.counters["embed_calls"] += 1
            self.counters["embedded_texts"] += len(texts)
            return P2.embed_texts(texts, batch_size=min(16, max(1, len(texts))))

    def embed(self, texts: list[str]) -> np.ndarray:
        """Unit vectors in one batched encode for the texts not cached yet."""
        keys = [sha256_text(t) for t in texts]
        with self._cache_lock:
            missing = list(OrderedDict.fromkeys(k for k in keys if k not in self._vec_cache))
        if missing:
            todo = [texts[keys.index(k)] for k in missing]
            vecs = self._embed_raw(todo)
            with self._cache_lock:
                for k, v in zip(missing, vecs):
                    self._vec_cache[k] = np.asarray(v, dtype=np.float32)
                while len(self._vec_cache) > VEC_CACHE_MAX:
                    self._vec_cache.popitem(last=False)
        with self._cache_lock:
            out = []
            for k in keys:
                v = self._vec_cache.get(k)
                if v is None:                     # evicted by a concurrent request: embed again
                    v = self._embed_raw([texts[keys.index(k)]])[0]
                out.append(v)
                self._vec_cache.move_to_end(k) if k in self._vec_cache else None
        return np.stack(out).astype(np.float32)

    def _lexical_raw(self, texts: list[str]) -> list[dict]:
        with self._lex_lock:
            self.counters["lexical_calls"] += 1
            out = self.lexical.encode(texts, batch_size=min(16, max(1, len(texts))), max_length=C.EMBED_MAX_LEN,
                                      return_dense=False, return_sparse=True, return_colbert_vecs=False)
        ws = out["lexical_weights"]
        if isinstance(ws, dict):
            ws = [ws]
        return [{str(k): float(v) for k, v in w.items()} for w in ws]

    def lexical_weights(self, text: str) -> dict | None:
        if self.lexical is None:
            return None
        k = sha256_text(text)
        with self._cache_lock:
            hit = self._lex_cache.get(k)
        if hit is not None:
            return hit
        w = self._lexical_raw([text])[0]
        with self._cache_lock:
            self._lex_cache[k] = w
            while len(self._lex_cache) > VEC_CACHE_MAX:
                self._lex_cache.popitem(last=False)
        return w

    def lexical_score(self, a: dict, b: dict) -> float:
        return float(self.lexical.compute_lexical_matching_score(a, b))

    def clear_query_caches(self) -> None:
        """Forget query vectors / lexical weights (latency tests only; policy-side caches stay)."""
        with self._cache_lock:
            self._vec_cache.clear()
            self._lex_cache.clear()

    def lexical_text(self, pid: str) -> str:
        """Known section bodies of a summary (headings and 'Not stated' fillers are left out)."""
        bodies = [s["body"] for s in self.sections[pid] if s["known"]]
        return " ".join(bodies) if bodies else self.summary_text[pid]

    # ------------------------------------------------------------------ weights
    def resolve_weights(self, override: dict | None = None) -> dict:
        w = {**self.base_weights, **{k: float(v) for k, v in (override or {}).items() if k in ("alpha", "beta")}}
        _check_weights(w)
        out = {"alpha": w["alpha"], "beta": w["beta"], "requested": dict(w), "source": self.weights_source,
               "lexical_available": self.lexical is not None, "rescaled": False}
        if self.lexical is None and w["beta"] > 0:
            out["alpha"] = w["alpha"] / (1.0 - w["beta"]) if w["beta"] < 1 else 0.0
            out["beta"] = 0.0
            out["rescaled"] = True
        out["struct"] = round(1.0 - out["alpha"] - out["beta"], 10)
        return out

    def section_weights(self, purposes: list[str]) -> list[float]:
        if self.section_table is None:
            return [1.0] * len(self.headings)
        cs = [PRIMARY_PURPOSE_WEIGHT, 1.0][:len(purposes)]
        tot = sum(cs)
        return [sum(c * self.section_table.get(p, [1.0] * len(self.headings))[i] for c, p in zip(cs, purposes)) / tot
                for i in range(len(self.headings))]

    # ------------------------------------------------------------------ preview + speculative
    def preview(self, profile: Any) -> dict:
        prof = _as_profile(profile)
        res = F.hard_filter(prof)
        return {"eligible": len(res.eligible_ids), "unverified": len(res.unverified_ids),
                "no_result": not (res.eligible_ids or res.unverified_ids)}

    def start_speculative(self, partial_profile: dict, *, visitor: str | None = None, delay: float = 0.0) -> str | None:
        """Background normalize + filter + HyDE + query embeddings. Writes nothing to Drive, Chroma or sessions.
        visitor = a per-browser key (Gradio session hash); at most 2 jobs are started per visitor."""
        job_id = uuid.uuid4().hex
        with self._jobs_lock:
            self._gc_jobs()
            v = self._visitors.setdefault(visitor or job_id, {"started": 0, "pending": None, "latest": None})
            pend = self._jobs.get(v["pending"]) if v["pending"] else None
            if pend and pend["state"] == "scheduled":
                if pend.get("timer"):
                    pend["timer"].cancel()
                pend["state"] = "cancelled"
            if v["started"] >= SPEC_MAX_PER_VISITOR:
                self.counters["spec_refused"] += 1
                return v["latest"]
            job = {"id": job_id, "visitor": visitor or job_id, "created": time.monotonic(), "state": "scheduled",
                   "future": None, "timer": None}
            self._jobs[job_id] = job
            v["pending"], v["latest"] = job_id, job_id
            self._gc_jobs()                          # TTL + cap (oldest first)
        payload = dict(partial_profile)
        if delay > 0:
            t = threading.Timer(delay, self._launch, args=(job_id, payload))
            t.daemon = True
            job["timer"] = t
            t.start()
        else:
            self._launch(job_id, payload)
        return job_id

    def _launch(self, job_id: str, payload: dict) -> None:
        with self._jobs_lock:
            job = self._jobs.get(job_id)
            if job is None or job["state"] != "scheduled":
                return
            v = self._visitors[job["visitor"]]
            if v["started"] >= SPEC_MAX_PER_VISITOR:
                job["state"] = "skipped"
                return
            v["started"] += 1
            job["state"] = "running"
            job["future"] = self._pool.submit(self._spec_run, job_id, payload)
            self.counters["spec_started"] += 1

    def _spec_run(self, job_id: str, payload: dict) -> dict:
        t0 = time.perf_counter()
        try:
            prof = _as_profile(payload)
            res = F.hard_filter(prof)
            if not (res.eligible_ids or res.unverified_ids):
                out = {"no_result": True, "key": None, "mode": self.hyde_mode, "ms": {"total": _ms(t0)}}
            else:
                mode = self.hyde_mode
                t1 = time.perf_counter()
                h = self._hyde_no_persist(res.normalized, mode)
                t2 = time.perf_counter()
                q = self._query(h, prof.purposes)
                out = {"no_result": False, "key": h["key"], "mode": mode, "hyde": h,
                       "ms": {"hyde": _ms(t1, t2), "embed": q["ms"]["embed"], "lexical": q["ms"]["lexical"],
                              "total": _ms(t0)}}
        except Exception as e:  # noqa: BLE001 - a failed job only means a miss at submit
            out = {"error": f"{type(e).__name__}: {_short(e, 200)}", "key": None, "mode": self.hyde_mode,
                   "ms": {"total": _ms(t0)}}
        with self._jobs_lock:
            if job_id in self._jobs:
                self._jobs[job_id]["state"] = "done"
        return out

    def _gc_jobs(self) -> None:
        now = time.monotonic()
        for jid in [j for j, job in self._jobs.items() if now - job["created"] > SPEC_TTL_S]:
            self._jobs.pop(jid, None)
        while len(self._jobs) > SPEC_MAX_JOBS:
            self._jobs.popitem(last=False)
        live = {job["visitor"] for job in self._jobs.values()}
        for vk in [k for k in self._visitors if k not in live]:
            self._visitors.pop(vk, None)

    def _hyde_no_persist(self, norm: dict, mode: str) -> dict:
        """phase4_hyde.hyde() without its disk writes (speculative jobs write nothing). Same validation, same
        template fallback; reads the HyDE / llm caches but never writes them. The text is persisted at submit."""
        if mode != "llm":
            return P4.hyde(norm, use_llm=False)
        t0 = time.perf_counter()
        facts = P4.hyde_facts(norm)
        key, ptype = P4.cache_key(facts), facts["known"]["policy_type"]

        def done(text, path, reason="", problems=None, persist=False):
            return {"text": text, "path": path, "reason": reason, "problems": problems or [], "key": key,
                    "policy_type": ptype, "ms": _ms(t0), "_persist": persist}

        def template(reason, problems=None):
            return done(P4.build_template_hyde(norm), "template", reason, problems)

        cached = P4._cache_get(key, facts)
        if cached is not None:
            return done(cached, "cache")
        if P4._LLM_OFF:
            return template(f"LLM disabled for this process: {P4._LLM_OFF}")
        if not C.has_gemini_key():
            return template("GEMINI_API_KEY not set")
        prompt, kw = P4.hyde_prompt(facts), P4._gemini_kwargs()
        try:
            hit = llm._cache_read(llm.cache_key("text", kw["model"], prompt, "", ""))
            raw = hit["text"] if hit and isinstance(hit.get("text"), str) else \
                llm._call_api("text", prompt, None, None, "", kw["model"], kw["temperature"], kw["timeout"])
        except llm.StopRun as e:
            P4._LLM_OFF = f"{type(e).__name__}: {_short(e, 120)}"
            P4.note_fallback(f"HyDE LLM switched off ({P4._LLM_OFF}); template from now on")
            return template(P4._LLM_OFF)
        except Exception as e:  # noqa: BLE001
            code = P4._client_error_code(e)
            if code:
                P4._LLM_OFF = f"Gemini rejected the request (HTTP {code}): {_short(e, 160)}"
                P4.note_fallback(f"HyDE LLM switched off: {P4._LLM_OFF}")
            return template(f"{type(e).__name__}: {_short(e, 160)}")
        text, problems = P4._validated_text(raw, facts, ptype)
        if problems:
            return template("LLM output failed validation", problems)
        return done(text, "llm", persist=True)

    def get_result(self, profile: Any, job_id: str | None = None, **kw) -> dict:
        """Submit. Reuses a speculative job only if its HyDE facts key equals the submitted profile's key."""
        t0 = time.perf_counter()
        spec: dict = {"status": "none"}
        pre = None
        if job_id:
            with self._jobs_lock:
                job = self._jobs.get(job_id)
            fut = job.get("future") if job else None
            if job is None:
                spec = {"status": "miss", "reason": "job expired or unknown"}
            elif fut is None:
                with self._jobs_lock:
                    if job["state"] == "scheduled":          # submitted inside the 1 s debounce window
                        if job.get("timer"):
                            job["timer"].cancel()
                        job["state"] = "cancelled"
                spec = {"status": "miss", "reason": f"job {job['state']} (not started)"}
            else:
                try:
                    r = fut.result(timeout=C.HYDE_TIMEOUT_S)   # a running job: wait, but never past the budget
                except FuturesTimeout:
                    r, spec = None, {"status": "miss", "reason": f"job still running after {C.HYDE_TIMEOUT_S}s"}
                if r is not None:
                    try:
                        key = P4.cache_key(P4.hyde_facts(F.normalize(_as_profile(profile))))
                    except Exception:  # noqa: BLE001 - invalid profile: recommend() reports it
                        key = None
                    mode = kw.get("hyde_mode") or self.hyde_mode
                    if r.get("error"):
                        spec = {"status": "miss", "reason": r["error"]}
                    elif r.get("no_result"):
                        spec = {"status": "miss", "reason": "job found no eligible policy"}
                    elif r.get("key") == key and r.get("mode") == mode:
                        pre = r
                        saved = round(r["ms"]["hyde"] + r["ms"]["embed"] + r["ms"]["lexical"], 1)
                        spec = {"status": "hit", "time_saved_ms": saved, "job_ms": r["ms"]}
                    else:
                        spec = {"status": "miss", "reason": "answers changed after the job started"}
        self.counters[f"spec_{spec['status']}"] += 1
        return self.recommend(profile, _pre=pre, _spec=spec, _t0=t0, **kw)

    # ------------------------------------------------------------------ query side
    def _query(self, h: dict, purposes: list[str]) -> dict:
        """HyDE dict -> header-stripped body, its 11 sections, vectors (one batched encode) and lexical weights."""
        _, body = P4.split_header(h["text"])
        secs, _ = P2.parse_summary(body, self.headings)
        if [x for x, _ in secs] != self.headings:
            raise RuntimeError(f"HyDE text does not have the {len(self.headings)} template headings")
        sec = [{"heading": x, "body": b.strip(), "known": bool(b.strip()) and b.strip() != NOT_SPECIFIED}
               for x, b in secs]
        known_idx = [i for i, s in enumerate(sec) if s["known"]]
        t0 = time.perf_counter()
        vecs = self.embed([body] + [sec[i]["body"] for i in known_idx])
        t1 = time.perf_counter()
        lex_text = " ".join(sec[i]["body"] for i in known_idx) or body
        lw = self.lexical_weights(lex_text)
        t2 = time.perf_counter()
        return {"body": body, "sections": sec, "qvec": vecs[0],
                "sec_vecs": {i: vecs[j + 1] for j, i in enumerate(known_idx)}, "lexical": lw,
                "ms": {"embed": _ms(t0, t1), "lexical": _ms(t1, t2)}}

    # ------------------------------------------------------------------ recommend
    def recommend(self, profile: Any, *, hyde_mode: str | None = None, weights: dict | None = None,
                  diversity: bool = True, session: bool = True, **internal) -> dict:
        """The full pipeline. Keyword arguments let Phase 6 run ablations without editing code."""
        return self._recommend(profile, hyde_mode=hyde_mode, weights=weights, diversity=diversity,
                               session=session, **internal)[0]

    def _recommend(self, profile: Any, *, hyde_mode=None, weights=None, diversity=True, session=True,
                   _pre: dict | None = None, _spec: dict | None = None, _t0: float | None = None,
                   _session_root: Path | None = None, _store: bool = True) -> tuple[dict, Any]:
        t0 = _t0 or time.perf_counter()
        tm: dict[str, float] = {}
        mark = [time.perf_counter()]

        def lap(name: str) -> None:
            now = time.perf_counter()
            tm[name] = round(tm.get(name, 0.0) + (now - mark[0]) * 1000, 2)
            mark[0] = now

        if _spec and _spec.get("status") != "none":
            tm["speculative_wait"] = _ms(t0, mark[0])
        mode = hyde_mode or self.hyde_mode
        if mode not in HYDE_MODES:
            raise ValueError(f"hyde_mode must be one of {HYDE_MODES}, got {mode!r}")
        w = self.resolve_weights(weights)
        prof = _as_profile(profile)
        lap("validate")
        res = F.hard_filter(prof)
        norm = res.normalized
        cands = list(res.eligible_ids) + list(res.unverified_ids)
        lap("filter")
        base = {"schema": SCHEMA, "created_at": C.now_iso(), "catalogue_version": self.catalogue_version,
                "embed_model": C.EMBED_MODEL, "embed_revision": self.embed_revision, "hyde_mode": mode,
                "data_as_of": self.data_as_of, "device": self.device,
                "profile_flags": list(norm.get("profile_flags") or []), "relaxed_rules": list(res.relaxed_rules),
                "eligible_count": len(res.eligible_ids), "unverified_count": len(res.unverified_ids),
                "suggested_term": norm.get("suggested_term"), "weights": w, "swaps": [],
                "speculative": (_spec or {"status": "none"})["status"], "speculative_detail": _spec or {},
                "lexical": dict(self.lexical_info), "fallbacks": list(FALLBACKS), "session_id": None}
        if not cands:
            result = {**base, "status": "no_result", "picks": [], "candidates": [], "hyde_path": None,
                      "hyde_reason": "no eligible policy: no HyDE text, no Gemini call, no embedding",
                      "no_result": self._no_result(prof, res)}
            lap("build")
            self._finish(result, prof, res, None, tm, t0, session, _session_root, _store, mark)
            return result, res

        if _pre is not None:
            h = dict(_pre["hyde"])
            if h.pop("_persist", False) and h["path"] == "llm":
                P4._cache_put(h["key"], h["text"])     # what a normal request would have cached
        elif mode == "llm":
            h = P4.hyde(norm, use_llm=True)
        else:
            h = P4.hyde(norm, use_llm=False)
        h.pop("_persist", None)
        lap("hyde")
        q = self._query(h, prof.purposes)
        tm["embed"], tm["lexical"] = q["ms"]["embed"], q["ms"]["lexical"]
        mark[0] = time.perf_counter()
        scored = self._score(cands, res, q, w, prof)
        order = sorted(scored, key=lambda s: (-s["final"], s["policy_id"]))
        top = order[:min(MAX_PICKS, len(order))]
        swaps = []
        if diversity and len(top) == MAX_PICKS and len({s["company"] for s in top}) == 1:
            other = next((s for s in order[MAX_PICKS:] if s["company"] != top[0]["company"]), None)
            if other is not None and other["final"] >= top[-1]["final"] - DIVERSITY_MARGIN:
                swaps.append({"out": top[-1]["policy_id"], "out_final": top[-1]["final"],
                              "in": other["policy_id"], "in_final": other["final"], "margin": DIVERSITY_MARGIN,
                              "rule": "top 3 from one insurer; best other-insurer candidate within 0.03 of pick 3"})
                top = top[:-1] + [other]
            else:
                swaps.append({"considered": True, "swapped": False,
                              "best_other": other["policy_id"] if other else None,
                              "best_other_final": other["final"] if other else None,
                              "needed": round(top[-1]["final"] - DIVERSITY_MARGIN, 4)})
        lap("score")
        picks = [self._pick(s, rank, res, prof) for rank, s in enumerate(top, 1)]
        result = {**base, "status": "ok", "picks": picks, "candidates": scored,
                  "swaps": [s for s in swaps if "out" in s], "diversity_check": swaps,
                  "hyde_path": h["path"], "hyde_reason": h.get("reason") or "", "hyde_problems": h.get("problems") or [],
                  "hyde_key": h["key"], "hyde_text": h["text"], "hyde_body_sha256": sha256_text(q["body"]),
                  "query_sections_known": [s["heading"] for s in q["sections"] if s["known"]]}
        lap("build")
        self._finish(result, prof, res, q, tm, t0, session, _session_root, _store, mark, path=h["path"])
        return result, res

    def _finish(self, result, prof, res, q, tm, t0, session, root, store, mark, path="") -> None:
        sid = None
        if session:
            sid = F.save_session(prof, res, root=root)
            d = Path(root or C.SESSIONS_DIR) / sid
            result["session_id"] = sid
            C.atomic_write_json(d / "recommendation.json", strip_html(result))
            if q is not None and store and root is None:
                P4.store_hyde_async(sid, q["body"], q["qvec"], path=path)
            now = time.perf_counter()
            tm["save"] = round((now - mark[0]) * 1000, 2)
            mark[0] = now
        tm["total"] = round((time.perf_counter() - t0) * 1000, 2)
        result["timing_ms"] = tm
        if session:
            line = {"ts": C.now_iso(), "timing_ms": tm, "status": result["status"], "hyde_path": result.get("hyde_path"),
                    "speculative": result["speculative"], "device": self.device}
            with open(Path(root or C.SESSIONS_DIR) / sid / "latency.json", "a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")

    # ------------------------------------------------------------------ scoring
    def _score(self, cands: list[str], res, q: dict, w: dict, prof) -> list[dict]:
        sw = self.section_weights(list(prof.purposes))
        rows = []
        for pid in cands:
            vid = res.best_variant[pid]
            cos = float(self.vectors[self.row_of[pid]] @ q["qvec"])
            num = den = 0.0
            shared = []
            for i, s in enumerate(self.sections[pid]):
                if s["known"] and i in q["sec_vecs"]:
                    c = float(self.section_vecs[f"{pid}|{i}"] @ q["sec_vecs"][i])
                    num += sw[i] * c
                    den += sw[i]
                    shared.append(i + 1)
            flags = []
            if den > 0:
                s_sem = num / den
            else:
                s_sem = cos
                flags.append("sem=whole_doc")
            comps = {}
            for comp, rule in STRUCT_COMPONENTS.items():
                r = _soft_result(res, pid, vid, rule)
                comps[comp] = {"rule": rule, "result": r, "score": self.struct_grades[comp].get(r)}
            vals = [c["score"] for c in comps.values() if c["score"] is not None]
            if vals:
                s_struct = float(np.mean(vals))
            else:
                s_struct = 0.5
                flags.append("struct=none_computable")
            raw_lex = self.lexical_score(q["lexical"], self.policy_lexical[pid]) if self.lexical is not None else None
            unverified = pid in res.unverified_ids
            soft_passed = sum(1 for rule in F.SOFT_RULE_ORDER if _soft_result(res, pid, vid, rule) == "pass")
            rows.append({"policy_id": pid, "variant_id": vid, "company": self.variants[vid]["company_code"],
                         "status": "unverified" if unverified else "eligible", "cosine": round(cos, 6),
                         "S_sem": round(s_sem, 6), "sem_sections": shared, "lex_raw": raw_lex,
                         "S_struct": round(s_struct, 6), "struct_components": comps, "flags": flags,
                         "fit_score": res.fit_scores.get(pid), "soft_passed": soft_passed,
                         "v1": round(cos + V1_SOFT_BONUS * soft_passed - UNVERIFIED_PENALTY * unverified, 6)})
        if self.lexical is not None:
            raws = [r["lex_raw"] for r in rows]
            lo, hi = min(raws), max(raws)
            for r in rows:
                r["S_lex"] = round((r["lex_raw"] - lo) / (hi - lo), 6) if hi > lo else 1.0
        else:
            for r in rows:
                r["S_lex"] = None
                r["flags"].append("lexical=unavailable")
        for r in rows:
            lex = r["S_lex"] if r["S_lex"] is not None else 0.0
            r["final"] = round(w["alpha"] * r["S_sem"] + w["beta"] * lex + w["struct"] * r["S_struct"]
                               - UNVERIFIED_PENALTY * (r["status"] == "unverified"), 6)
        finals = [r["final"] for r in rows]
        lo, hi = min(finals), max(finals)
        for r in rows:
            r["relative_strength"] = round((r["final"] - lo) / (hi - lo), 4) if hi > lo else 1.0
        return rows

    # ------------------------------------------------------------------ one pick
    def _pick(self, s: dict, rank: int, res, prof) -> dict:
        pid, vid = s["policy_id"], s["variant_id"]
        v = self.variants[vid]
        code = v["company_code"]
        name = (v.get("policy_name") or "").strip() or pid
        if name.lower() in self.shared_names:
            lo, hi = v.get("min_term_yrs"), v.get("max_term_yrs")
            name += f" ({_int_str(lo)}–{_int_str(hi)} yrs)" if lo is not None and hi is not None else f" ({pid})"
        unverified = s["status"] == "unverified"
        badges = []
        if v.get("is_islamic") == 1:
            badges.append({"kind": "islamic", "text": "Islamic (Shariah-compliant)"})
        if (v.get("policy_type") or "") == "health_rider":
            badges.append({"kind": "addon", "text": "Add-on: needs a base life policy"})
        if _is_group_plan(v):
            badges.append({"kind": "group", "text": "Group plan (through an employer or group)"})
        if (v["_lists"].get("payment_modes") or []) == ["single"]:
            badges.append({"kind": "single", "text": "One-time premium"})
        if unverified:
            badges.append({"kind": "verify", "text": "Verify eligibility with the insurer"})
        cb = self.claim_badge(code)
        if cb["available"] and cb["level"] in ("weak", "poor"):
            badges.insert(0, {"kind": "risk", "text": f"Claim risk: {cb['pct']:.1f}% of claim money paid in {cb['year']}"})
        notes = []
        if pid in self.residual_unsupported:
            notes.append("Summary partly unverified")
        pe = res.premium_estimates.get(pid) or {"basis": "unknown", "annual_bdt": None, "detail": ""}
        if pe.get("basis") == "rate_table" and pe.get("annual_bdt") is not None:
            ptxt = (f"Estimated from the brochure rate table: about BDT {group_bdt(pe['annual_bdt'])} a year for the "
                    f"smallest cover allowed. Not a quote.")
        elif pe.get("basis") == "stated_minimum" and pe.get("annual_bdt") is not None:
            ptxt = f"Brochure minimum premium: BDT {group_bdt(pe['annual_bdt'])} a year. Not a quote."
        else:
            ptxt = "Premium on request"
        brochure = self.brochure_path.get(pid)
        pick = {
            "rank": rank, "policy_id": pid, "variant_id": vid, "company_code": code, "company": company_name(code),
            "name": name, "type": readable_type(v.get("policy_type")), "badges": badges, "notes": notes,
            "status": s["status"], "cosine": s["cosine"], "S_sem": s["S_sem"], "S_lex": s["S_lex"],
            "S_struct": s["S_struct"], "final": s["final"], "relative_strength": s["relative_strength"],
            "v1": s["v1"], "flags": s["flags"], "fit_score": s["fit_score"],
            "match_reasons": self.match_reasons(v, prof, res, pid),
            "exclusions": self.exclusions(v), "unknowns": self.unknowns(res, pid),
            "premium_basis": {"basis": pe.get("basis") or "unknown", "annual_bdt": pe.get("annual_bdt"),
                              "detail": pe.get("detail") or "", "text": ptxt},
            "claim_badge": self.claim_badge(code),
            "brochure_url": (file_route() + quote(brochure, safe="/")) if brochure else self.brochure_web.get(pid),
            "brochure_source": "app" if brochure else ("insurer website" if self.brochure_web.get(pid) else None),
            "product_page_url": self.product_url.get(pid),
            "insurer_url": self.insurer_home.get(code),
            "compare": self.compare_row(v),
            "variants_kept": res.variants.get(pid, []),
        }
        pick["card_html"] = render_card(pick, self.logos.get(code))
        return pick

    def _ev_pages(self, v: dict, field: str) -> list[int]:
        return sorted({e["page"] for e in v["_ev"] if e["field"] == field and e["page"]})

    def _reason_ok(self, v: dict, field: str) -> list[int] | None:
        """Pages if the field may back a match reason: verified row, positive value, same-field evidence with a
        page, and not website-sourced. Else None."""
        if (v.get("verification_status") or "").strip().lower() != "verified":
            return None
        val = v["_lists"].get(field) if field in LIST_FIELDS else v.get(field)
        if not _positive(val) or field in v["_web"]:
            return None
        pages = self._ev_pages(v, field)
        return pages or None

    def match_reasons(self, v: dict, prof, res, pid: str) -> list[dict]:
        out: list[dict] = []
        used: set[str] = set()

        def add(text: str, fields: list[str], value: Any, pages: list[int]) -> None:
            if len(out) < MAX_REASONS and not used & set(fields):
                pg = sorted(set(pages))
                out.append({"text": f"{text} (brochure {'p.' if len(pg) == 1 else 'pp.'} {', '.join(map(str, pg))})",
                            "field": fields[0] if len(fields) == 1 else fields, "value": value, "pages": pg})
                used.update(fields)

        age = prof.age
        lo, hi = v.get("min_entry_age"), v.get("max_entry_age")
        p_lo, p_hi = self._reason_ok(v, "min_entry_age"), self._reason_ok(v, "max_entry_age")
        if p_hi and hi is not None and age <= hi and (lo is None or age >= lo):
            if p_lo and lo:
                add(f"Accepts applicants aged {_int_str(lo)}–{_int_str(hi)}, so age {age} qualifies",
                    ["min_entry_age", "max_entry_age"], [lo, hi], p_lo + p_hi)
            else:
                add(f"Accepts applicants up to age {_int_str(hi)}, so age {age} qualifies", ["max_entry_age"], hi, p_hi)

        def purpose_reason(purpose: str) -> None:
            if purpose == "protection" and (pg := self._reason_ok(v, "death_benefit")):
                add("Pays a death benefit to your nominee", ["death_benefit"], True, pg)
            elif purpose == "savings" and (pg := self._reason_ok(v, "maturity_benefit")):
                add("Pays a maturity benefit at the end of the term", ["maturity_benefit"], True, pg)
            elif purpose == "education" and (pg := self._reason_ok(v, "has_child_education")):
                add("Includes a child education benefit", ["has_child_education"], 1, pg)
            elif purpose == "retirement" and (pg := self._reason_ok(v, "has_pension")):
                add("Provides a pension (retirement income)", ["has_pension"], 1, pg)
            elif purpose == "health":
                health_reason()

        def health_reason() -> None:
            for f, txt in (("has_critical_illness", "Includes critical illness cover"),
                           ("has_hospitalization", "Includes hospital cover"),
                           ("has_health_cover", "Includes health cover")):
                if pg := self._reason_ok(v, f):
                    add(txt, [f], 1, pg)
                    return

        for p in prof.purposes:
            purpose_reason(p)
        if prof.islamic_pref == "yes" and v.get("is_islamic") == 1 and (pg := self._reason_ok(v, "is_islamic")):
            add("Shariah-compliant (Islamic / takaful) plan, as you asked", ["is_islamic"], 1, pg)
        if prof.wants_health:
            health_reason()
        if prof.children_ages and (pg := self._reason_ok(v, "has_child_education")):
            add("Includes a child education benefit for your child", ["has_child_education"], 1, pg)
        mode = prof.payment_mode_pref
        modes = [F._norm_mode(str(m)) for m in (v["_lists"].get("payment_modes") or [])]
        if mode and mode in modes and (pg := self._reason_ok(v, "payment_modes")):
            add(f"Lets you pay {MODE_WORDS.get(mode, mode)}, as you asked", ["payment_modes"], mode, pg)
        t = res.normalized.get("suggested_term")
        if t and _soft_result(res, pid, v["variant_id"], "term") == "pass":
            allowed = v["_lists"].get("allowed_terms") or []
            nums = [int(float(a)) for a in allowed if _num(a) is not None]
            if nums and t in nums and (pg := self._reason_ok(v, "allowed_terms")):
                add(f"Offers a {t}-year term, the length we suggest for you", ["allowed_terms"], t, pg)
            else:
                plo, phi = self._reason_ok(v, "min_term_yrs"), self._reason_ok(v, "max_term_yrs")
                tlo, thi = v.get("min_term_yrs"), v.get("max_term_yrs")
                if plo and phi and tlo is not None and thi is not None and tlo <= t <= thi:
                    add(f"Offers terms of {_int_str(tlo)}–{_int_str(thi)} years, which covers the {t}-year term "
                        f"we suggest", ["min_term_yrs", "max_term_yrs"], [tlo, thi], plo + phi)
        return out

    def exclusions(self, v: dict) -> dict:
        items = []
        web = v["_web"]
        for x in v["_lists"].get("key_exclusions") or []:
            if str(x).strip():
                items.append({"text": str(x).strip(), "field": "key_exclusions",
                              "pages": self._ev_pages(v, "key_exclusions"), "website": "key_exclusions" in web})
        if (v.get("pre_existing_rule") or "").strip():
            items.append({"text": v["pre_existing_rule"].strip(), "field": "pre_existing_rule",
                          "pages": self._ev_pages(v, "pre_existing_rule"), "website": "pre_existing_rule" in web})
        wp = _num(v.get("waiting_period_months"))
        if wp:
            items.append({"text": f"Waiting period of {_int_str(wp)} months before some benefits apply",
                          "field": "waiting_period_months", "pages": self._ev_pages(v, "waiting_period_months"),
                          "website": "waiting_period_months" in web})
        return {"items": items,
                "text": None if items else "Exclusions not stated in the brochure: ask the insurer."}

    @staticmethod
    def unknowns(res, pid: str) -> list[str]:
        out = []
        for f in res.soft_flags.get(pid, []):
            m = re.match(r"^(unknown|unverified):(\w+)", f)
            if m:
                txt = UNKNOWN_WORDS.get(m.group(2), m.group(2).replace("_", " ") + " is not stated")
                line = f"{txt}: verify with insurer"
                if line not in out:
                    out.append(line)
        return out

    def claim_badge(self, code: str) -> dict:
        """Latest year's claim settlement rate (share of claim money paid), with the by-number rate and the industry
        figure of the same year. Never a number without year, metric, source and as-of date."""
        need = ("year", "metric", "value", "source", "as_of")
        rows = []
        for r in self.claims:
            if all(str(r.get(k) or "").strip() for k in ("company_code",) + need) and _num(r.get("value")) is not None:
                rows.append(r)

        def get(c, metric, year=None):
            sel = [r for r in rows if r["company_code"] == c and r["metric"] == metric
                   and (year is None or str(r["year"]) == str(year))]
            return max(sel, key=lambda r: (str(r["year"]), str(r["as_of"]))) if sel else None

        amt = get(code, CLAIM_METRIC_AMOUNT)
        if amt is None:
            return {"available": False, "text": "Claim ratio: not available", "level": None}
        year = str(amt["year"])
        pct = float(amt["value"])
        cnt = get(code, CLAIM_METRIC_COUNT, year)
        ind = get(INDUSTRY_CODE, CLAIM_METRIC_AMOUNT, year)
        level, label = claim_level(pct)
        text = f"Claims paid in {year}: {pct:.1f}% of the claimed money"
        if cnt is not None:
            text += f" ({float(cnt['value']):.1f}% of claims by number)"
        return {"available": True, "year": year, "metric": amt["metric"], "value": pct, "pct": pct,
                "count_pct": float(cnt["value"]) if cnt else None,
                "industry_pct": float(ind["value"]) if ind else None, "level": level, "label": label,
                "source": amt["source"], "as_of": amt["as_of"], "text": text}

    def compare_row(self, v: dict) -> dict:
        web = v["_web"]

        def cell(text: Any, *fields: str) -> dict:
            t = None if text is None or (isinstance(text, str) and not text.strip()) else str(text)
            return {"text": t, "website": any(f in web for f in fields)}

        lo, hi = v.get("min_entry_age"), v.get("max_entry_age")
        age = (f"{_int_str(lo)}–{_int_str(hi)}" if lo is not None and hi is not None else
               f"up to {_int_str(hi)}" if hi is not None else f"from {_int_str(lo)}" if lo is not None else None)
        tlo, thi = v.get("min_term_yrs"), v.get("max_term_yrs")
        allowed = v["_lists"].get("allowed_terms")
        term = (f"{_int_str(tlo)}–{_int_str(thi)} years" if tlo is not None and thi is not None else
                f"from {_int_str(tlo)} years" if tlo is not None else f"up to {_int_str(thi)} years" if thi is not None
                else None)
        if term and allowed and len(allowed) <= 6:
            term += f" (allowed: {', '.join(map(str, allowed))})"
        modes = v["_lists"].get("payment_modes")
        hflags = [(f, lbl) for f, lbl in (("has_health_cover", "health"), ("has_critical_illness", "critical illness"),
                                          ("has_hospitalization", "hospital"))]
        yes = [lbl for f, lbl in hflags if v.get(f) == 1]
        health = ("Yes: " + ", ".join(yes)) if yes else ("No" if all(v.get(f) == 0 for f, _ in hflags) else None)
        edu = {1: "Yes", 0: "No"}.get(v.get("has_child_education"))
        excl = (v["_lists"].get("key_exclusions") or [None])[0] or (v.get("pre_existing_rule") or None)
        return {"entry_age": cell(age, "min_entry_age", "max_entry_age"),
                "term": cell(term, "min_term_yrs", "max_term_yrs", "allowed_terms"),
                "payment_modes": cell(", ".join(_mode_label(m) for m in modes) if modes else None, "payment_modes"),
                "death_benefit": cell(v.get("death_benefit"), "death_benefit"),
                "maturity_benefit": cell(v.get("maturity_benefit"), "maturity_benefit"),
                "health_cover": cell(health, *[f for f, _ in hflags]),
                "education_benefit": cell(edu, "has_child_education"),
                "key_exclusion": cell(excl, "key_exclusions", "pre_existing_rule")}

    # ------------------------------------------------------------------ no result
    def _no_result(self, prof, res) -> dict:
        """Which mandatory rule blocked how many policies, in plain words, plus rule-based suggestions."""
        blocked: dict[str, set] = {}
        for r in res.decision_log:
            if r["rule"] in F.MANDATORY_RULES and r["result"] == "fail":
                blocked.setdefault(r["rule"], set()).add(r["policy_id"])
        n_all = len(self.policy_ids)
        reasons, suggestions = [], []
        for rule, pids in sorted(blocked.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            n = len(pids)
            reasons.append({"rule": rule, "policies": n, "policy_ids": sorted(pids),
                            "text": f"{n} of {n_all} policies {MANDATORY_WORDS.get(rule, 'fail ' + rule)}."})
        mx, mn = self.max_entry_age_catalogue, self.min_entry_age_catalogue
        if mx is not None and prof.age > mx:
            reasons.insert(0, {"rule": "max_entry_age", "policies": n_all, "policy_ids": [],
                               "text": f"No policy in our catalogue accepts applicants older than {_int_str(mx)} "
                                       f"(you entered {prof.age})."})
            suggestions.append("If your age was entered by mistake, go back to step 1 and correct it.")
            suggestions.append(f"Our catalogue only has plans for applicants up to age {_int_str(mx)}. Ask an insurer "
                               f"directly about plans for older applicants.")
        if mn is not None and prof.age < mn:
            suggestions.append(f"Every plan here needs applicants aged at least {_int_str(mn)}.")
        if "maturity_at_min_term" in blocked and (mx is None or prof.age <= mx):
            suggestions.append("Some plans must end before a maximum age. A plan with a shorter term may fit: "
                               "ask the insurer.")
        if "child_plan_needs_child" in blocked and "education" in prof.purposes:
            suggestions.append(f"Child education plans need a child aged {F.CHILD_PLAN_MAX_CHILD_AGE} or "
                               f"younger. Add your child's age on step 2, or choose another goal such as savings.")
        if not reasons:
            reasons.append({"rule": "unknown", "policies": n_all, "policy_ids": [],
                            "text": "No policy passed the eligibility rules."})
        if not suggestions:
            suggestions.append("Check your answers on the earlier steps, then try again.")
        return {"reasons": reasons, "suggestions": suggestions}


# ============================================================================ module helpers
def _mode_label(m: Any) -> str:
    k = F._norm_mode(str(m))
    return "single (one-time)" if k == "single" else MODE_WORDS.get(k, str(m))


def _ms(t0: float, t1: float | None = None) -> float:
    return round(((t1 or time.perf_counter()) - t0) * 1000, 2)


def _as_profile(profile: Any):
    if isinstance(profile, F.UserProfile):
        return profile
    return F.UserProfile.model_validate(profile)


def _check_weights(w: dict) -> None:
    a, b = w["alpha"], w["beta"]
    if not (0 <= a and 0 <= b and a + b <= 1 + 1e-12):
        raise ValueError(f"weights need 0 <= alpha, beta and alpha + beta <= 1 (got alpha={a}, beta={b})")


def _parse_section_table(raw: Any, headings: list[str]) -> dict[str, list[float]] | None:
    """weights.json 'section_weights': {purpose: [11 weights]} or {purpose: {"1".."11" or heading: w}}."""
    if not raw:
        return None
    out = {}
    for purpose, row in raw.items():
        if purpose not in F.PURPOSES:
            raise ValueError(f"weights.json section_weights: unknown purpose {purpose!r}")
        if isinstance(row, list):
            vals = [float(x) for x in row]
        else:
            vals = []
            for i, h in enumerate(headings, 1):
                key = next((k for k in (str(i), h, re.sub(r"^#+\s*", "", h)) if k in row), None)
                vals.append(float(row[key]) if key is not None else 1.0)
        if len(vals) != len(headings) or any(x < 0 for x in vals) or sum(vals) <= 0:
            raise ValueError(f"weights.json section_weights[{purpose}]: need {len(headings)} weights >= 0")
        out[purpose] = vals
    for p in F.PURPOSES:
        out.setdefault(p, [1.0] * len(headings))
    return out


def _parse_struct_table(raw: dict | None) -> dict[str, dict]:
    grades = {c: dict(STRUCT_DEFAULT_GRADES) for c in STRUCT_COMPONENTS}
    for comp, g in (raw or {}).items():
        if comp not in grades:
            raise ValueError(f"STRUCT_TABLE: unknown component {comp!r} (use {list(STRUCT_COMPONENTS)})")
        grades[comp].update(g)
    return grades


def _soft_result(res, pid: str, vid: str, rule: str) -> str:
    for r in res.decision_log:
        if r["policy_id"] == pid and r["variant_id"] == vid and r["rule"] == rule:
            return r["result"]
    return "n/a"


def _is_group_plan(v: dict) -> bool:
    txt = f"{v.get('plan_category') or ''} {v.get('extraction_notes') or ''}".lower()
    return bool(re.search(r"category \"group insurance\"|\bgroup (insurance|plan|policy)\b", txt)) or \
        "group" in str(v.get("plan_category") or "").lower()


def strip_html(result: dict) -> dict:
    """The Result minus card_html (what recommendation.json stores; the HyDE text is kept for Phase 6)."""
    out = dict(result)
    out["picks"] = [{k: v for k, v in p.items() if k != "card_html"} for p in result.get("picks", [])]
    return _jsonable(out)


# ============================================================================ card HTML (everything escaped)
def _e(x: Any) -> str:
    return html.escape(str(x), quote=True)


def _link_button(url: str | None, label: str) -> str:
    if url:
        return (f'<a class="ds-btn" href="{_e(url)}" target="_blank" rel="noopener noreferrer">{_e(label)}'
                f'<span class="ds-sr"> (opens in a new tab)</span></a>')
    return f'<span class="ds-btn ds-btn-off" aria-disabled="true">{_e(label)}: not available</span>'


def render_card(p: dict, logo_uri: str | None = None) -> str:
    rank1 = p["rank"] == 1
    pct = int(round(100 * float(p["relative_strength"])))
    logo = (f'<img class="ds-logo" src="{_e(logo_uri)}" alt="{_e(p["company"])} logo">' if logo_uri else
            f'<span class="ds-logo-text" aria-hidden="true">{_e(p["company_code"])}</span>')
    badges = "".join(f'<span class="ds-badge ds-b-{_e(b["kind"])}">{_e(b["text"])}</span>' for b in p["badges"])
    notes = "".join(f'<p class="ds-note">{_e(n)}</p>' for n in p["notes"])
    reasons = "".join(f"<li>{_e(r['text'])}</li>" for r in p["match_reasons"]) or \
        "<li>No reason could be backed by a brochure page.</li>"
    ex = p["exclusions"]
    if ex["items"]:
        shown = ex["items"][:3]
        exl = "".join(f"<li>{_e(_clip(i['text'], 140))}" + (f" <span class='ds-pg'>(p. {', '.join(map(str, i['pages']))})</span>"
                                                       if i["pages"] else "")
                      + (" <span class='ds-pg'>(source: insurer website)</span>" if i.get("website") else "") + "</li>"
                      for i in shown)
        more = f'<li class="ds-muted">+{len(ex["items"]) - 3} more in the compare table</li>' if len(ex["items"]) > 3 else ""
        exl = f"<ul>{exl}{more}</ul>"
    else:
        exl = f'<p class="ds-muted">{_e(ex["text"])}</p>'
    unk = "".join(f"<li>{_e(u)}</li>" for u in p["unknowns"])
    unk = f'<h4>To check</h4><ul class="ds-unknowns">{unk}</ul>' if unk else ""
    claim = p["claim_badge"]
    rank_label = "Best match" if rank1 else f"Match {p['rank']}"
    if claim.get("available"):
        cpct = float(claim["pct"])
        ind = claim.get("industry_pct")
        by_count = f" · {claim['count_pct']:.1f}% of claims by number" if claim.get("count_pct") is not None else ""
        industry = f" · industry {ind:.1f}%" if ind is not None else ""
        marker = (f'<i class="ds-meter-ind" style="left:{min(max(ind, 0), 100):.1f}%" title="Industry average"></i>'
                  if ind is not None else "")
        claim_html = (
            f'<div class="ds-claimbox ds-c-{_e(claim["level"])}"><div class="ds-claim-head"><span>Claims paid '
            f'({_e(claim["year"])})</span><strong>{cpct:.1f}%</strong></div>'
            f'<div class="ds-meter" role="img" aria-label="{cpct:.1f} percent of claim money paid'
            f'{"; industry average " + format(ind, ".1f") + " percent" if ind is not None else ""}">'
            f'<span style="width:{max(min(cpct, 100), 1.5):.1f}%"></span>{marker}</div>'
            f'<p class="ds-claim-label">{_e(claim["label"])}{by_count}{industry}</p>'
            f'<p class="ds-src">Source: {_e(claim["source"])}, as of {_e(claim["as_of"])}</p></div>')
    else:
        claim_html = f'<p class="ds-claim">{_e(claim["text"])}</p>'
    official = (_link_button(p["product_page_url"], "Official page") if p.get("product_page_url") else
                _link_button(p.get("insurer_url"), "Insurer website"))
    return (
        f'<article class="ds-card{" ds-rank1" if rank1 else ""}" data-policy-id="{_e(p["policy_id"])}" '
        f'aria-label="{_e(rank_label)}: {_e(p["name"])}">'
        f'<div class="ds-card-top">{logo}<span class="ds-rank">{_e(rank_label)}</span></div>'
        f'<h3 class="ds-name">{_e(p["name"])}</h3>'
        f'<p class="ds-company">{_e(p["company"])}</p><p class="ds-type">{_e(p["type"].capitalize())}</p>'
        f'<div class="ds-badges">{badges}</div>{notes}'
        f'<div class="ds-strength"><div class="ds-strength-label">Match strength: {pct}% '
        f'<span class="ds-muted">(relative to the other eligible policies, not a probability)</span></div>'
        f'<div class="ds-bar" role="img" aria-label="Relative match strength {pct} percent">'
        f'<span style="width:{max(pct, 2)}%"></span></div></div>'
        f'<h4>Why it matches</h4><ul class="ds-reasons">{reasons}</ul>'
        f'<h4>Key exclusions</h4>{exl}{unk}'
        f'<h4>Premium</h4><p>{_e(p["premium_basis"]["text"])}</p>'
        f'{claim_html}'
        f'<div class="ds-actions">{_link_button(p["brochure_url"], "Brochure (PDF)")}{official}</div>'
        f'</article>')


def _clip(s: str, n: int) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


# ============================================================================ singleton
_ENGINE: Engine | None = None
_ENGINE_LOCK = threading.Lock()


def get_engine(reload: bool = False) -> Engine:
    """The process-wide engine (the CLI test and the app share it, so models load once)."""
    global _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is None or reload:
            _ENGINE = Engine()
        return _ENGINE


# ============================================================================ CLI test + HANDOFF 5
def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "scenario"


def _pct(vals: list[float], q: float) -> float | None:
    return round(float(np.percentile(vals, q)), 1) if vals else None


def check_result(engine: Engine, prof, res, result: dict) -> list[str]:
    """Hard checks on one Result (FAIL if any is broken)."""
    out = []
    allowed = set(res.eligible_ids) | set(res.unverified_ids)
    ids = [p["policy_id"] for p in result["picks"]]
    if not set(ids) <= allowed:
        out.append(f"returned ids outside eligible/unverified: {sorted(set(ids) - allowed)}")
    if len(ids) > MAX_PICKS or len(ids) != min(MAX_PICKS, len(allowed)):
        out.append(f"{len(ids)} picks for {len(allowed)} candidates (never pad, never drop)")
    mv = F.mandatory_violations(prof, res)
    if mv:
        out.append(f"mandatory violations: {mv[:3]}")
    if result["swaps"]:
        top = Counter(p["company_code"] for p in result["picks"]).most_common(1)[0][1]
        if top > 2:
            out.append(f"diversity swap applied but one insurer holds {top} places")
    for p in result["picks"]:
        v = engine.variants[p["variant_id"]]
        for r in p["match_reasons"]:
            fields = r["field"] if isinstance(r["field"], list) else [r["field"]]
            ev_pages = {e["page"] for e in v["_ev"] if e["field"] in fields and e["page"]}
            if not r["pages"] or not set(r["pages"]) <= ev_pages:
                out.append(f"{p['policy_id']}: reason '{r['text']}' pages {r['pages']} not in evidence {sorted(ev_pages)}")
            web = [f for f in fields if f in v["_web"]]
            if web:
                out.append(f"{p['policy_id']}: reason uses website-sourced field(s) {web}")
        if len(p["match_reasons"]) > MAX_REASONS:
            out.append(f"{p['policy_id']}: more than {MAX_REASONS} reasons")
        cb = p["claim_badge"]
        if not engine.claims and (cb["available"] or re.search(r"Claim ratio[^<]*\d", p["card_html"])):
            out.append(f"{p['policy_id']}: a claim number is shown while claim_metrics is empty")
        if cb["available"] and not all(str(cb.get(k) or "").strip() for k in ("year", "metric", "source", "as_of")):
            out.append(f"{p['policy_id']}: claim number without year/metric/source/as-of")
        if cb["available"] and cb["level"] in ("weak", "poor") and not any(b["kind"] == "risk" for b in p["badges"]):
            out.append(f"{p['policy_id']}: low claim settlement without a risk badge")
        if p["status"] == "unverified" and not any(b["kind"] == "verify" for b in p["badges"]):
            out.append(f"{p['policy_id']}: unverified pick without 'Verify eligibility with the insurer'")
        m = re.search(r"Match strength: (\d+)%", p["card_html"])
        if not m or int(m.group(1)) != int(round(100 * float(p["relative_strength"]))):
            out.append(f"{p['policy_id']}: card match strength differs from relative_strength")
        if "no exclusions" in p["card_html"].lower():
            out.append(f"{p['policy_id']}: card says 'no exclusions'")
    blob = json.dumps(_jsonable(result), ensure_ascii=False)
    if PLACEHOLDER_RX.search(blob) or "official name as printed" in blob:
        out.append("'<official name …>' placeholder in the output")
    for c in result.get("candidates", []):
        rng = {"S_sem": (-1, 1), "S_struct": (0, 1), "relative_strength": (0, 1), "final": (-1.06, 1.0)}
        if c["S_lex"] is not None:
            rng["S_lex"] = (0, 1)
        for k, (lo, hi) in rng.items():
            if not lo - 1e-9 <= c[k] <= hi + 1e-9:
                out.append(f"{c['policy_id']}: {k}={c[k]} outside [{lo}, {hi}]")
    return out


def _parse(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="run.py phase5")
    ap.add_argument("--runs", type=int, default=10, help="warm runs per profile for median / P95")
    ap.add_argument("--wait", type=float, default=3.0, help="seconds a visitor spends on step 4 (speculative test)")
    return ap.parse_args(argv if argv is not None else [])


def main(argv: list[str] | None = None) -> int:
    """8 scenarios x {llm, template}: hard checks, score checks, latency, run_log.json, samples, HANDOFF 5."""
    args = _parse(argv)
    W = C.WORKER
    C.ensure_dirs()
    (OUT_DIR / "samples").mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    warnings: list[str] = []
    try:
        engine = get_engine()
    except EngineError as e:
        print(f"[phase5] ENGINE REFUSED: {e}")
        problems.append(f"engine refused: {e}")
        engine = None
    if engine is None:
        _write_handoff(W, "FAILED", problems, warnings, {}, {}, None)
        return 1
    warnings += engine.warnings
    local_root = C.LOCAL_DIR / "phase5_test_sessions"      # test sessions stay out of the shared Drive folder
    scen = F.scenario_tests()
    rows, samples = [], {}
    stats0 = llm.stats()
    for name, prof, _, _ in scen:
        res_by_mode = {}
        for mode in HYDE_MODES:
            calls0, emb0 = llm.stats().get("calls", 0), engine.counters["embed_calls"]
            try:
                result, res = engine._recommend(prof, hyde_mode=mode, session=True, _session_root=local_root)
            except Exception as e:  # noqa: BLE001
                problems.append(f"{name} [{mode}]: {type(e).__name__}: {_short(e, 300)}")
                traceback.print_exc()
                continue
            probs = check_result(engine, prof, res, result)
            if name.startswith("age 66"):
                if result["picks"]:
                    probs.append(f"age 66 returned {len(result['picks'])} picks (expected 0)")
                if not result.get("no_result", {}).get("reasons"):
                    probs.append("age 66: no-result reasons are empty")
                if llm.stats().get("calls", 0) != calls0:
                    probs.append("age 66: a Gemini call was made for a no-result answer")
                if engine.counters["embed_calls"] != emb0:
                    probs.append("age 66: an embedding was computed for a no-result answer")
            again = engine.recommend(prof, hyde_mode="template" if mode == "template" else mode, session=False)
            if result["status"] == "ok" and again.get("hyde_text") == result.get("hyde_text"):
                f1 = {c["policy_id"]: c["final"] for c in result["candidates"]}
                f2 = {c["policy_id"]: c["final"] for c in again["candidates"]}
                if f1 != f2:
                    probs.append(f"final not reproducible for the same profile, weights and HyDE text: {f1} vs {f2}")
            problems += [f"{name} [{mode}]: {p}" for p in probs]
            res_by_mode[mode] = result
            rows.append({"scenario": name, "mode": mode, "status": result["status"],
                         "hyde_path": result.get("hyde_path"), "hyde_reason": result.get("hyde_reason"),
                         "eligible": result["eligible_count"], "unverified": result["unverified_count"],
                         "picks": [{"policy_id": p["policy_id"], "final": p["final"], "S_sem": p["S_sem"],
                                    "S_lex": p["S_lex"], "S_struct": p["S_struct"], "v1": p["v1"],
                                    "status": p["status"], "reasons": [r["text"] for r in p["match_reasons"]]}
                                   for p in result["picks"]],
                         "swaps": result["swaps"], "no_result": result.get("no_result"),
                         "timing_ms": result["timing_ms"], "checks": "PASS" if not probs else "FAIL",
                         "problems": probs})
            print(f"[phase5] {name[:26]:<27}{mode:<9}{str(result.get('hyde_path')):<9}"
                  f"{'PASS' if not probs else 'FAIL'}  picks {[p['policy_id'] for p in result['picks']] or '-'}"
                  f"{'  swap ' + str([(s['out'], s['in']) for s in result['swaps']]) if result['swaps'] else ''}")
            for p in probs:
                print(f"           ! {p}")
        samples[name] = {m: strip_html(r) | {"hyde_text": r.get("hyde_text")} for m, r in res_by_mode.items()}
        C.atomic_write_json(OUT_DIR / "samples" / f"{_slug(name)}.json", samples[name])

    # one real round trip: Drive sessions folder + HyDE store (as the app does)
    rt = {}
    try:
        prof = scen[1][1]
        r = engine.recommend(prof, hyde_mode="template", session=True)
        P4.flush_stores()
        d = C.SESSIONS_DIR / r["session_id"]
        rt = {"session_id": r["session_id"],
              "files": sorted(p.name for p in d.iterdir()) if d.exists() else [],
              "store_errors": P4.flush_stores()}
        need = {"profile.json", "filter_log.csv", "filter_result.json", "recommendation.json", "latency.json",
                "hyde.txt"}
        if not need <= set(rt["files"]):
            problems.append(f"session round trip: missing {sorted(need - set(rt['files']))} in {_rel(d)}")
        if rt["store_errors"]:
            problems.append(f"HyDE store errors: {rt['store_errors'][:3]}")
        rec = json.loads((d / "recommendation.json").read_text(encoding="utf-8"))
        if any("card_html" in p for p in rec.get("picks", [])):
            problems.append("recommendation.json contains card_html")
    except Exception as e:  # noqa: BLE001
        problems.append(f"session round trip: {type(e).__name__}: {_short(e, 200)}")

    # latency, configured HYDE_MODE, measured from submit
    lat = _latency(engine, scen, args.runs, args.wait, local_root)
    llm_delta = {k: v - stats0.get(k, 0) for k, v in llm.stats().items() if isinstance(v, (int, float))}
    llm_rows = [r for r in rows if r["mode"] == "llm" and r["status"] == "ok"]
    gemini_never = C.has_gemini_key() and llm_rows and all(r["hyde_path"] == "template" for r in llm_rows)
    if not C.has_gemini_key():
        warnings.append("GEMINI_API_KEY not set: the llm mode fell back to the template everywhere")
    if gemini_never:
        warnings.insert(0, f"Gemini never answered in llm mode: {sorted({r['hyde_reason'][:100] for r in llm_rows})}")
    if engine.lexical is None:
        warnings.insert(0, f"lexical signal unavailable: {engine.lexical_info.get('reason')}")
    over = engine.p95_target_ms is not None and lat["summary"]["warm_p95_ms"] is not None and \
        lat["summary"]["warm_p95_ms"] > engine.p95_target_ms
    if over:
        warnings.insert(0, f"warm P95 {lat['summary']['warm_p95_ms']} ms > target {engine.p95_target_ms} ms")
    if engine.device == "cpu":
        warnings.append("measured on CPU: the live app must run on a T4 GPU runtime")
    status = "FAILED" if problems else ("PARTIAL" if (engine.lexical is None or gemini_never or over) else "PASS")
    log = {"worker": W, "profile": C.PROFILE, "status": status, "rows": rows, "latency": lat,
           "session_roundtrip": rt, "engine": {"load_ms": engine.load_ms, "device": engine.device,
                                              "lexical": engine.lexical_info, "section_cache": engine.section_cache,
                                              "weights": engine.resolve_weights(), "hyde_mode": engine.hyde_mode,
                                              "brochure_links": engine.link_report,
                                              "product_urls": engine.product_url, "smoke": engine.smoke,
                                              "embedder": engine.embedder_info, "counters": dict(engine.counters)},
           "problems": problems, "warnings": warnings, "fallbacks": FALLBACKS + P4.FALLBACKS,
           "llm_stats_delta": llm_delta, "data_as_of": engine.data_as_of, "created_at": C.now_iso()}
    C.atomic_write_json(OUT_DIR / "run_log.json", _jsonable(log))
    os.sync()
    _write_handoff(W, status, problems, warnings, lat, {"rows": rows, "engine": engine, "llm": llm_delta}, rt)
    return 0 if status == "PASS" else 1


class _ColdHyde:
    """Empty HyDE / llm disk caches and HyDE memory cache for one request, so 'first request' really calls Gemini
    (cache misses are written to a throwaway local folder). Run the CLI test BEFORE launching the app."""
    last_call = 0.0

    def __init__(self, engine: Engine):
        self.engine = engine

    def __enter__(self):
        import tempfile
        if self.engine.hyde_mode == "llm" and C.has_gemini_key():     # stay under GEMINI_RPM_FAST
            gap = 60.0 / max(1, int(getattr(C, "GEMINI_RPM_FAST", 10))) + 0.5
            time.sleep(max(0.0, _ColdHyde.last_call + gap - time.monotonic()))
            _ColdHyde.last_call = time.monotonic()
        C.LOCAL_DIR.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix="p5cold-", dir=str(C.LOCAL_DIR)))
        self.saved = (P4.HYDE_CACHE_DIR, C.LLM_CACHE_DIR, dict(P4._MEM_CACHE))
        P4.HYDE_CACHE_DIR, C.LLM_CACHE_DIR = tmp / "hyde", tmp / "llm"
        P4._MEM_CACHE.clear()
        self.engine.clear_query_caches()
        return self

    def __exit__(self, *exc):
        P4.HYDE_CACHE_DIR, C.LLM_CACHE_DIR, mem = self.saved
        P4._MEM_CACHE.update(mem)
        return False


def _latency(engine: Engine, scen, runs: int, wait: float, root: Path) -> dict:
    out, warm_all = [], []
    for name, prof, _, _ in scen:
        with _ColdHyde(engine):
            r1 = engine.recommend(prof, session=True, _session_root=root, _store=False)
        warm = []
        for _ in range(max(1, runs)):
            warm.append(engine.recommend(prof, session=True, _session_root=root, _store=False)["timing_ms"]["total"])
        with _ColdHyde(engine):
            job = engine.start_speculative(prof.model_dump(), visitor=f"latency-{_slug(name)}")
            time.sleep(wait)
            r3 = engine.get_result(prof, job, session=True, _session_root=root, _store=False)
        warm_all += warm
        out.append({"scenario": name, "first_ms": r1["timing_ms"]["total"], "first_path": r1.get("hyde_path"),
                    "first_steps": r1["timing_ms"], "warm_median_ms": round(statistics.median(warm), 1),
                    "warm_p95_ms": _pct(warm, 95), "speculative": r3["speculative"],
                    "speculative_ms": r3["timing_ms"]["total"],
                    "time_saved_ms": (r3.get("speculative_detail") or {}).get("time_saved_ms")})
        print(f"[phase5] latency {name[:26]:<27} first {out[-1]['first_ms']:>8.1f} ms ({r1.get('hyde_path')})  "
              f"warm p50 {out[-1]['warm_median_ms']:>7.1f} p95 {out[-1]['warm_p95_ms']:>7.1f}  speculative "
              f"{r3['speculative']} {out[-1]['speculative_ms']:>7.1f} ms")
    ok = [o for o in out if o["first_path"] is not None]
    try:
        import torch
        gpu = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    except Exception:  # noqa: BLE001
        gpu = None
    summary = {"device": engine.device, "gpu": gpu, "runs_per_profile": runs,
               "first_p50_ms": _pct([o["first_ms"] for o in ok], 50), "first_max_ms": max((o["first_ms"] for o in ok), default=None),
               "warm_p50_ms": _pct(warm_all, 50), "warm_p95_ms": _pct(warm_all, 95),
               "speculative_p50_ms": _pct([o["speculative_ms"] for o in ok], 50),
               "speculative_hits": sum(o["speculative"] == "hit" for o in ok), "speculative_n": len(ok),
               "p95_target_ms": engine.p95_target_ms, "measured_from": "submit"}
    return {"per_profile": out, "summary": summary}


def _write_handoff(W, status, problems, warnings, lat, ctx, rt) -> None:
    engine = ctx.get("engine") if ctx else None
    rows = ctx.get("rows", []) if ctx else []
    pk = {}
    pk_path = OUT_DIR / "packages.json"
    if pk_path.exists():
        try:
            pk = json.loads(pk_path.read_text(encoding="utf-8"))
        except ValueError:
            pk = {}
    s = (lat or {}).get("summary", {})
    n_warn = len(warnings)
    label = f"{status}" + (f" ({n_warn} warnings)" if n_warn and status != "FAILED" else "")
    C.print_handoff("PHASE 5", label,
                    counts={"scenario x mode runs": len(rows),
                            "hard checks": "PASS" if not problems else f"FAIL ({len(problems)})",
                            "lexical": "on" if engine and engine.lexical else "OFF",
                            "device": s.get("device"), "warm p50/p95 ms": f"{s.get('warm_p50_ms')}/{s.get('warm_p95_ms')}",
                            "first-request p50/max ms": f"{s.get('first_p50_ms')}/{s.get('first_max_ms')}",
                            "speculative hits": f"{s.get('speculative_hits')}/{s.get('speculative_n')}"},
                    notes=(problems[:10] + warnings + FALLBACKS) or None,
                    next_step="" if status != "FAILED" else "fix the problems above, then rerun: python run.py phase5")
    handoff.write_handoff(5, {
        "Status": f"{label} (profile {C.PROFILE})",
        "Schema version": f"{SCHEMA}; scoring v2 final = alpha*S_sem + beta*S_lex + (1-alpha-beta)*S_struct - 0.05*unverified; "
                          f"catalogue {str(engine.catalogue_version if engine else '')[:12]}",
        "Files written": [_rel(OUT_DIR / "run_log.json"), _rel(OUT_DIR / "samples") + "/<scenario>.json",
                          _rel(APP_LOG) + " (app errors)",
                          _rel(CACHE5) + "/section_vectors_*.npz, lexical_*.json",
                          _rel(C.SESSIONS_DIR) + "/<sid>/recommendation.json, latency.json (+ Phase 3 files, hyde.txt)"],
        "Functions exposed": [
            "phase5_rank.get_engine() -> Engine (loaded once per process)",
            "Engine.recommend(profile, *, hyde_mode=None, weights=None, diversity=True, session=True) -> Result dict",
            "Engine.start_speculative(partial_profile, visitor=None, delay=0) -> job_id; Engine.get_result(profile, job_id)",
            "Engine.preview(profile) -> eligible/unverified counts (SQL filter only)",
            "phase5_rank.check_result(engine, profile, filter_result, result) -> hard-check problems",
            "phase5_app.build_app(engine) -> gr.Blocks; phase5_app.launch(share=True) -> public URL"],
        "Counts": {"runs": len(rows), "picks per scenario [llm]": {r["scenario"]: [p["policy_id"] for p in r["picks"]]
                                                                   for r in rows if r["mode"] == "llm"},
                   "latency summary": s, "gemini calls in test": (ctx or {}).get("llm", {}).get("calls"),
                   "engine load ms": engine.load_ms if engine else None,
                   "packages": pk or "see notebook Step 2"},
        "Model IDs": {"embed": f"{C.EMBED_MODEL} @ {engine.embed_revision if engine else '?'}, normalize_embeddings=True",
                      "lexical": (engine.lexical_info if engine else {"available": False}),
                      "hyde": f"{C.GEMINI_MODEL_FAST} (HYDE_MODE={engine.hyde_mode if engine else '?'})",
                      "weights": engine.resolve_weights() if engine else DEFAULT_WEIGHTS},
        "Tests": ["ids within Phase 3 eligible ∪ unverified; 0 mandatory violations; age 66 -> 0 picks with reasons, "
                  "no Gemini call, no embedding; <= 2 places per insurer after a diversity swap; every match reason "
                  "has a same-field evidence page, none website-sourced; claim numbers only with year, metric, source and as-of, risk badge when low; "
                  "no '<official name>' placeholder; scores in range; final reproducible: "
                  + ("PASS" if not problems else "FAIL"),
                  f"session round trip (Drive sessions + HyDE store): {'PASS' if rt and not [p for p in problems if 'round trip' in p or 'store' in p] else 'FAIL'}",
                  "3 profiles' picks and match reasons: HUMAN CHECK (notebook Step 8)"],
        "Known unknowns": warnings + [f"fallback: {f}" for f in FALLBACKS] + problems[:10],
        "Next phase must not assume": [
            "relative strength is a probability: it is min-max of final within the eligible candidates",
            "a premium_basis is a quote: it is the cheapest allowed policy (rate table x min SA) or the stated minimum",
            "unverified picks are confirmed eligible: a mandatory field is NULL ('Verify eligibility with the insurer')",
            "S_lex is always on: lexical may be unavailable (beta=0, alpha rescaled; see result['weights'])",
            "the section-weights / S_struct tables / F1 decision are final: defaults while doc 9c is empty",
            "user_hyde_queries persists: /content is wiped on runtime reset (sessions/<W>/<sid>/hyde.txt stays)"],
    }, worker=W)
