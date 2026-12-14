"""DualSurance - Phase 0 - config.py

Single source of truth for paths, model IDs and knobs.
Every other module does `import config as C` and never hard-codes a path.

Env vars (set by the bootstrap cell in every Colab account):
  DUALSURANCE_ROOT     shared Drive folder (/content/drive/MyDrive/DualSurance)
  DUALSURANCE_WORKER   A | B | C | D   (D = integrator, the only one who writes master/ and bundle/)
  DUALSURANCE_PROFILE  dev | final     (dev = only DEV_N policies per worker)
  GEMINI_API_KEY       read ONLY by llm.py; this module only reports whether it exists.
Optional:
  DUALSURANCE_LOCAL      local scratch dir (default /content/dualsurance_local)
  DUALSURANCE_MAX_CALLS  per-run Gemini call cap (default MAX_CALLS_PER_RUN below)
"""
from __future__ import annotations

import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------- 1. environment
WORKERS = ("A", "B", "C", "D")
INTEGRATOR = "D"
PROFILES = ("dev", "final")

ROOT = Path(os.environ.get("DUALSURANCE_ROOT", "/content/drive/MyDrive/DualSurance"))
WORKER = os.environ.get("DUALSURANCE_WORKER", "").strip().upper()
PROFILE = os.environ.get("DUALSURANCE_PROFILE", "dev").strip().lower()

if WORKER not in WORKERS:
    raise RuntimeError(
        f"DUALSURANCE_WORKER must be one of {WORKERS}, got {WORKER!r}. Run the bootstrap cell first."
    )
if PROFILE not in PROFILES:
    raise RuntimeError(f"DUALSURANCE_PROFILE must be one of {PROFILES}, got {PROFILE!r}.")

IS_INTEGRATOR = WORKER == INTEGRATOR


def has_gemini_key() -> bool:
    """True if the key is present. Never returns or prints the key itself."""
    return bool(os.environ.get("GEMINI_API_KEY", "").strip())


# ---------------------------------------------------------------- 2. data contract (Drive)
POLICIES_DIR = ROOT / "policies"                      # policies/<company>/*.pdf
TEMPLATES_DIR = ROOT / "templates"
SCHEMA_HEADER_CSV = TEMPLATES_DIR / "master_schema_header.csv"   # one header row, master schema columns
SUMMARY_TEMPLATE_MD = TEMPLATES_DIR / "summary_template.md"      # the 11-heading summary template
ASSETS_DIR = ROOT / "assets"
LOGOS_DIR = ASSETS_DIR / "logos"
CODE_DIR = ROOT / "code"

MASTER_DIR = ROOT / "master"                          # WORKER D only
POLICY_REGISTRY_CSV = MASTER_DIR / "policy_registry.csv"
ASSIGNMENTS_CSV = MASTER_DIR / "assignments.csv"
SOURCE_DOCUMENTS_CSV = MASTER_DIR / "source_documents.csv"       # hand-made: brochure/product URLs
POLICIES_MASTER_CSV = MASTER_DIR / "policies_master.csv"         # Phase 1 source of truth

WORKERS_DIR = ROOT / "workers"
WORKER_DIRS = {w: WORKERS_DIR / f"member_{w}" for w in WORKERS}
MY_WORKER_DIR = WORKER_DIRS[WORKER]                   # the ONLY place a worker writes phase output

CACHE_DIR = ROOT / "cache"
LLM_CACHE_DIR = CACHE_DIR / "llm" / WORKER            # per worker: no two accounts write the same file

BUNDLE_DIR = ROOT / "bundle"                          # WORKER D only
SESSIONS_DIR = ROOT / "sessions" / WORKER

EVAL_DIR = ROOT / "evaluation"
EVAL_SUBDIRS = {                                      # edit names here if your design doc differs
    "scenarios": EVAL_DIR / "scenarios",              # 30 frozen synthetic scenarios
    "labels": EVAL_DIR / "labels",                    # blind expert labels
    "runs": EVAL_DIR / "runs",                        # system outputs per run
    "reports": EVAL_DIR / "reports",                  # metrics + ablation tables
}

# ---------------------------------------------------------------- 3. local scratch (/content, not Drive)
LOCAL_DIR = Path(os.environ.get("DUALSURANCE_LOCAL", "/content/dualsurance_local"))
HF_MODELS_DIR = LOCAL_DIR / "hf_models"               # BGE-M3 download goes here, never to Drive
CHROMA_BUILD_DIR = LOCAL_DIR / "chroma_build"         # Chroma built here, then zipped to bundle/

# ---------------------------------------------------------------- 4. corpus
COMPANY_CODES = {"metlife": "MET", "nli": "NLI", "fareast": "FAR"}   # folder name -> id prefix (edit names)
COMPANY_NAMES = {"MET": 'MetLife Bangladesh',
                 "NLI": 'National Life Insurance PLC',
                 "FAR": "Fareast Islami Life Insurance Company Limited"}
EXPECTED_POLICY_COUNT = 20

# ---------------------------------------------------------------- 5. Gemini
# Paste the exact model IDs from AI Studio (e.g. what the "Get code" button shows).
GEMINI_MODEL_EXTRACT = "models/gemini-3.5-flash-lite"
GEMINI_MODEL_EXTRACT_FALLBACK = "models/gemini-3.6-flash"
GEMINI_MODEL_FAST = "gemini-flash-lite-latest"       # Flash-Lite: HyDE
# Requests per minute, client side. Set at or below the limits AI Studio shows for your key.
GEMINI_RPM_EXTRACT = 5
GEMINI_RPM_FAST = 10
GEMINI_RPM_DEFAULT = 5

MAX_CALLS_PER_RUN = int(os.environ.get("DUALSURANCE_MAX_CALLS", "150"))
LLM_MAX_RETRIES = 5                                   # on 429 / 5xx / network timeouts
LLM_BACKOFF_BASE_S = 2.0                              # 2, 4, 8, 16, 32 s (+ jitter), capped below
LLM_BACKOFF_MAX_S = 60.0
LLM_DEFAULT_TIMEOUT_S = 180                           # per HTTP request when the caller gives none
FILES_API_REUSE_HOURS = 46                            # Files API deletes uploads after 48 h


def rpm_for(model: str) -> int:
    if model == GEMINI_MODEL_EXTRACT:
        return GEMINI_RPM_EXTRACT
    if model == GEMINI_MODEL_FAST:
        return GEMINI_RPM_FAST
    return GEMINI_RPM_DEFAULT


def models_configured() -> bool:
    return not any(m.startswith("PASTE_") for m in (GEMINI_MODEL_EXTRACT, GEMINI_MODEL_FAST))


# ---------------------------------------------------------------- 6. embeddings + online knobs
EMBED_MODEL = "BAAI/bge-m3"
EMBED_DIM = 1024
EMBED_MAX_LEN = 1024
DEV_N = 2
TOP_K = 3
HYDE_TIMEOUT_S = 6


# ---------------------------------------------------------------- 7. helpers
def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def ensure_dirs() -> list[Path]:
    """Create the folders this worker is allowed to write. Returns the list it ensured."""
    dirs = [POLICIES_DIR, TEMPLATES_DIR, LOGOS_DIR, CODE_DIR, MY_WORKER_DIR,
            LLM_CACHE_DIR, SESSIONS_DIR, LOCAL_DIR, HF_MODELS_DIR, CHROMA_BUILD_DIR]
    if IS_INTEGRATOR:
        dirs += [MASTER_DIR, BUNDLE_DIR, EVAL_DIR, *EVAL_SUBDIRS.values(), *WORKER_DIRS.values()]
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)
    return dirs


def require_integrator(action: str) -> None:
    if not IS_INTEGRATOR:
        raise PermissionError(f"'{action}' writes master/ or bundle/: only WORKER {INTEGRATOR} may run it "
                              f"(you are WORKER {WORKER}).")


def _tmp_for(path: Path) -> Path:
    return path.with_name(f".{path.name}.tmp-{os.getpid()}")


def atomic_write_bytes(path: Path, data: bytes) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_for(path)
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return path


def atomic_write_text(path: Path, text: str) -> Path:
    return atomic_write_bytes(path, text.encode("utf-8"))


def atomic_write_json(path: Path, obj) -> Path:
    return atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def atomic_write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> Path:
    import io
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fieldnames})
    return atomic_write_text(path, buf.getvalue())


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [dict(r) for r in csv.DictReader(f)]


def my_policy_ids() -> list[str]:
    """Policy ids assigned to this WORKER in master/assignments.csv (first DEV_N in dev profile)."""
    if not ASSIGNMENTS_CSV.exists():
        raise FileNotFoundError(f"{ASSIGNMENTS_CSV} not found. WORKER {INTEGRATOR} must run "
                                f"`python run.py registry` first.")
    ids = sorted(r["policy_id"] for r in read_csv(ASSIGNMENTS_CSV) if r.get("worker", "").upper() == WORKER)
    return ids[:DEV_N] if PROFILE == "dev" else ids


def print_handoff(phase: str, status: str, outputs: dict | None = None, counts: dict | None = None,
                  next_step: str = "", notes: list[str] | None = None) -> None:
    """Uniform end-of-main() block. status: OK | PARTIAL | FAILED."""
    line = "=" * 64
    print(f"\n{line}\nHANDOFF {phase}")
    print(f"worker : {WORKER}   profile: {PROFILE}   time: {now_iso()}")
    print(f"status : {status}")
    for title, d in (("outputs", outputs), ("counts", counts)):
        if d:
            print(f"{title}:")
            for k, v in d.items():
                print(f"  - {k}: {v}")
    for n in notes or []:
        print(f"note   : {n}")
    if next_step:
        print(f"next   : {next_step}")
    print(line)

# ---------------------------------------------------------------- 8. Phase 2 (summaries, embeddings, bundle)
# New constants only; nothing above changes.
HANDOFF_FILE = ROOT / "HANDOFFS.md"   # combined by handoff.combine(); Phase 2 writes through handoff.write_handoff
SUMMARY_N_HEADINGS = 11
SUMMARY_NOT_STATED = "Not stated in the reviewed source."
# None = detect the heading style of the template (markdown / numbered / bold / ALL CAPS / "Heading:") and use
# the first style that finds exactly 11 headings. Set a regex here to pin it, e.g. r"^\d{1,2}\.\s+\S.*$".
SUMMARY_HEADING_REGEX = None
REGISTRY_PATH_COLUMN = "rel_path"     # policy_registry.csv column with the PDF path, relative to ROOT
EMBED_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"                 # None = latest; set a 40-char HF commit hash to pin (npz records the real hash)
EMBED_BATCH_SIZE = 4
CHROMA_COLLECTION = "policy_summaries"
SCANNED_PDF_IDS = ("MET-01", "MET-02", "MET-03", "MET-04", "MET-06", "MET-08")   # Phase 1 handoffs
SMOKE_QUERIES = ("child education savings plan", "pure term protection for young earner", "pension after 60")

# ---------------------------------------------------------------- 9. Phase 5 (ranking + website)
# New constants only; nothing above changes.
HYDE_MODE = "llm"   # "llm" | "template"; template = no profile data goes to Gemini (doc 9c F1)
WEIGHTS_JSON = BUNDLE_DIR / "weights.json"   # alpha/beta + section weights; read-only for Phase 5
PHASE5_P95_TARGET_MS = None   # P95 from submit on GPU; None = report only

# ---------------------------------------------------------------- 10. Phase 6 (evaluation)
# New constants only; nothing above changes.
PHASE6_MAX_CALLS = 400   # Phase 6 sets DUALSURANCE_MAX_CALLS to this for its own runs only
EVAL_DEV_DIR = EVAL_DIR / "dev"   # dev profiles + labels for tune
PHASE6_S6_MODEL = ""   # S6 listwise model; empty = GEMINI_MODEL_FAST
INCLUDE_CLAIMS_IN_PACKET = True   # IDRA claim rates (year + source) in the expert catalogue
PHASE6_MIN_EXPERTS = 1   # one domain expert (with a re-rating sheet for consistency)
PHASE6_BLIND_FRACTION = 0.1   # share of form items shown WITHOUT the AI draft
