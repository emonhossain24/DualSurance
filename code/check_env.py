"""DualSurance - Phase 0 - check_env.py

Read-only health check (except one tiny write test in workers/member_<WORKER>/).
Prints PASS / WARN / FAIL per item; exit code 1 if anything FAILs.
The Gemini key is reported only as present / missing.
"""
from __future__ import annotations

import importlib.metadata as md
import importlib.util
import os
import time
import urllib.error
import urllib.request

import config as C

# import name -> pip distribution name (must match requirements.txt)
PACKAGES = {
    "google.genai": "google-genai",
    "pypdf": "pypdf",
    "pydantic": "pydantic",
    "jsonschema": "jsonschema",
    "pandas": "pandas",
    "numpy": "numpy",
    "sentence_transformers": "sentence-transformers",
    "torch": "torch",
    "chromadb": "chromadb",
    "gradio": "gradio",
}
URLS = {
    "generativelanguage.googleapis.com": "https://generativelanguage.googleapis.com/",
    "huggingface.co": "https://huggingface.co/api/models/BAAI/bge-m3",
}
LOGO_EXT = {".png", ".jpg", ".jpeg", ".svg", ".webp"}

_results: list[tuple[str, str, str]] = []


def _rec(status: str, item: str, detail: str = "") -> None:
    _results.append((status, item, detail))
    print(f"[{status:<4}] {item}" + (f" - {detail}" if detail else ""))


def check_env_vars() -> None:
    _rec("PASS", "env DUALSURANCE_WORKER", C.WORKER + (" (integrator)" if C.IS_INTEGRATOR else ""))
    _rec("PASS", "env DUALSURANCE_PROFILE", C.PROFILE)
    _rec("PASS" if C.ROOT.exists() else "FAIL", "env DUALSURANCE_ROOT", str(C.ROOT))
    _rec("PASS" if C.has_gemini_key() else "FAIL", "GEMINI_API_KEY present", str(C.has_gemini_key()))
    _rec("PASS" if C.models_configured() else "WARN", "Gemini model IDs set in config.py",
         "ok" if C.models_configured() else "still PASTE_... placeholders")


def check_folders() -> None:
    must = [C.POLICIES_DIR, C.TEMPLATES_DIR, C.LOGOS_DIR, C.CODE_DIR, C.MY_WORKER_DIR,
            C.LLM_CACHE_DIR, C.SESSIONS_DIR]
    if C.IS_INTEGRATOR:
        must += [C.MASTER_DIR, C.BUNDLE_DIR, *C.EVAL_SUBDIRS.values()]
    for d in must:
        _rec("PASS" if d.is_dir() else "FAIL", f"folder {d.relative_to(C.ROOT)}")
    for name in (C.MASTER_DIR, C.BUNDLE_DIR):
        if not C.IS_INTEGRATOR:
            _rec("PASS" if name.is_dir() else "WARN", f"folder {name.relative_to(C.ROOT)} (read-only for you)",
                 "" if name.is_dir() else f"created by WORKER {C.INTEGRATOR}")


def check_pdfs() -> None:
    if not C.POLICIES_DIR.is_dir():
        _rec("FAIL", "policy PDFs", "policies/ missing")
        return
    total = 0
    for name, code in C.COMPANY_CODES.items():
        d = next((p for p in C.POLICIES_DIR.iterdir() if p.is_dir() and p.name.lower() == name.lower()), None)
        if d is None:
            _rec("FAIL", f"policies/{name}/", "folder missing")
            continue
        n = sum(1 for p in d.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")
        total += n
        _rec("PASS" if n else "FAIL", f"policies/{d.name}/ ({code})", f"{n} PDFs")
    _rec("PASS" if total == C.EXPECTED_POLICY_COUNT else "FAIL", "total PDFs",
         f"{total} (expected {C.EXPECTED_POLICY_COUNT})")


def check_templates() -> None:
    for p in (C.SCHEMA_HEADER_CSV, C.SUMMARY_TEMPLATE_MD):
        ok = p.is_file() and p.stat().st_size > 0
        _rec("PASS" if ok else "FAIL", f"template {p.relative_to(C.ROOT)}", "" if ok else "missing or empty")
    if C.SUMMARY_TEMPLATE_MD.is_file():
        n = sum(1 for line in C.SUMMARY_TEMPLATE_MD.read_text(encoding="utf-8").splitlines()
                if line.startswith("## "))
        _rec("PASS" if n == 11 else "FAIL", "summary template headings", f"{n} '## ' headings (expected 11)")


def check_logos() -> None:
    files = [p for p in C.LOGOS_DIR.iterdir()] if C.LOGOS_DIR.is_dir() else []
    for name, code in C.COMPANY_CODES.items():
        hit = [p.name for p in files if p.suffix.lower() in LOGO_EXT and p.stem.lower() in (name.lower(), code.lower())]
        _rec("PASS" if hit else "WARN", f"logo for {name}", hit[0] if hit else
             f"expected assets/logos/{name}.png or {code}.png (needed in Phase 5)")


def check_packages() -> None:
    for mod, dist in PACKAGES.items():
        try:
            found = importlib.util.find_spec(mod) is not None
        except ModuleNotFoundError:
            found = False
        if found:
            try:
                ver = md.version(dist)
            except md.PackageNotFoundError:
                ver = "?"
            _rec("PASS", f"package {dist}", ver)
        else:
            _rec("FAIL", f"package {dist}", "not importable: run the pip install cell")


def check_internet() -> None:
    for host, url in URLS.items():
        t0 = time.monotonic()
        try:
            urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=10).close()
            _rec("PASS", f"internet {host}", f"{(time.monotonic() - t0) * 1000:.0f} ms")
        except urllib.error.HTTPError as e:  # any HTTP answer means the host is reachable
            _rec("PASS", f"internet {host}", f"HTTP {e.code}, reachable")
        except Exception as e:
            _rec("FAIL", f"internet {host}", f"{type(e).__name__}: {e}")


def check_drive_write() -> None:
    p = C.MY_WORKER_DIR / f".write_test_{C.WORKER}_{os.getpid()}.txt"
    token = f"dualsurance {C.WORKER} {C.now_iso()}"
    try:
        C.atomic_write_text(p, token)
        ok = p.read_text(encoding="utf-8") == token
        p.unlink()
        _rec("PASS" if ok else "FAIL", f"Drive write test workers/member_{C.WORKER}/")
    except Exception as e:
        _rec("FAIL", f"Drive write test workers/member_{C.WORKER}/", f"{type(e).__name__}: {e}")


def check_registry_info() -> None:
    if C.ASSIGNMENTS_CSV.exists():
        try:
            ids = C.my_policy_ids()
            _rec("PASS", "assignments.csv", f"my ids ({C.PROFILE}): {', '.join(ids) or 'none'}")
        except Exception as e:
            _rec("FAIL", "assignments.csv", str(e))
    else:
        _rec("WARN", "assignments.csv", f"not yet created (WORKER {C.INTEGRATOR}: python run.py registry)")


def main(argv: list[str] | None = None) -> int:
    _results.clear()
    print(f"DualSurance environment check - WORKER {C.WORKER}, profile {C.PROFILE}\n")
    C.ensure_dirs()
    for fn in (check_env_vars, check_folders, check_pdfs, check_templates, check_logos,
               check_packages, check_internet, check_drive_write, check_registry_info):
        try:
            fn()
        except Exception as e:
            _rec("FAIL", fn.__name__, f"{type(e).__name__}: {e}")
    n = {s: sum(1 for r in _results if r[0] == s) for s in ("PASS", "WARN", "FAIL")}
    fails = [f"{i}: {d}" for s, i, d in _results if s == "FAIL"]
    C.print_handoff(
        "0-check", "OK" if not fails else "FAILED", counts=n, notes=fails[:10],
        next_step=("fix the FAIL lines and rerun `python run.py check`" if fails else
                   (f"python run.py registry" if C.IS_INTEGRATOR and not C.ASSIGNMENTS_CSV.exists()
                    else "ready for the next phase")))
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
