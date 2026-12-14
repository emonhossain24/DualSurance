"""DualSurance - Phase 0 - registry.py

Scans policies/<company>/*.pdf (case-insensitive), checks there are exactly 20, and writes
  master/policy_registry.csv   one row per brochure, keyed by an immutable policy_id (e.g. MET-01)
  master/assignments.csv       policy_id -> worker A..D, 5 each, companies mixed
Only WORKER D may write. Anyone can run `python run.py registry --dry-run` to preview.

ID rules (never renumber):
  1. first run: ids minted per company from filenames sorted case-insensitively: MET-01, MET-02, ...
  2. later runs: an existing id is kept if the sha256 matches (file renamed is fine), else if the
     company+filename matches (file content replaced: warned). New files get the next free number.
  3. an existing id whose file disappeared stops the run; nothing is written.
brochure_url / product_page_url are merged from master/source_documents.csv when it exists
(matched by policy_id if that column is filled, else by filename), otherwise kept from the old registry.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import config as C

REGISTRY_FIELDS = ["policy_id", "company", "company_code", "filename", "rel_path", "sha256",
                   "pages", "size_bytes", "brochure_url", "product_page_url", "first_registered"]
ASSIGN_FIELDS = ["policy_id", "worker", "company_code"]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _pages(path: Path) -> int:
    from pypdf import PdfReader
    r = PdfReader(str(path))
    if r.is_encrypted:
        r.decrypt("")
    return len(r.pages)


def scan() -> list[dict]:
    """Return one dict per PDF found. Raises on unknown/missing company folders or count != 20."""
    if not C.POLICIES_DIR.exists():
        raise FileNotFoundError(f"{C.POLICIES_DIR} not found")
    codes = {k.lower(): v for k, v in C.COMPANY_CODES.items()}
    found, unknown, seen = [], [], set()
    for d in sorted(C.POLICIES_DIR.iterdir(), key=lambda p: p.name.lower()):
        if not d.is_dir() or d.name.startswith("."):
            continue
        key = d.name.lower()
        if key not in codes:
            unknown.append(d.name)
            continue
        seen.add(key)
        for p in sorted(d.iterdir(), key=lambda p: p.name.lower()):
            if p.is_file() and p.suffix.lower() == ".pdf" and not p.name.startswith("."):
                found.append({"company": key, "company_code": codes[key], "filename": p.name,
                              "rel_path": p.relative_to(C.ROOT).as_posix(), "path": p})
    problems = []
    if unknown:
        problems.append(f"folders not in COMPANY_CODES: {unknown}")
    missing = sorted(set(codes) - seen)
    if missing:
        problems.append(f"company folders missing: {missing}")
    per = {c: sum(1 for r in found if r["company"] == c) for c in sorted(codes)}
    if len(found) != C.EXPECTED_POLICY_COUNT:
        problems.append(f"found {len(found)} PDFs, expected {C.EXPECTED_POLICY_COUNT} (per company: {per})")
    if problems:
        raise AssertionError("registry scan failed:\n  - " + "\n  - ".join(problems))

    print(f"[registry] hashing {len(found)} PDFs ...")
    for r in found:
        p = r["path"]
        r["sha256"] = _sha256(p)
        r["size_bytes"] = p.stat().st_size
        try:
            r["pages"] = _pages(p)
        except Exception as e:
            raise AssertionError(f"cannot read {r['rel_path']}: {type(e).__name__}: {e}") from None
    dup = {}
    for r in found:
        dup.setdefault(r["sha256"], []).append(r["rel_path"])
    dups = [v for v in dup.values() if len(v) > 1]
    if dups:
        raise AssertionError(f"identical PDFs (same sha256) found: {dups}")
    print(f"[registry] per company: {per}")
    return found


def assign_ids(found: list[dict], existing: list[dict]) -> tuple[list[dict], list[str]]:
    """Attach policy_id to each scanned row, preserving existing ids. Returns (rows, notes)."""
    notes = []
    by_hash = {r["sha256"]: r for r in existing}
    by_name = {(r["company"].lower(), r["filename"].lower()): r for r in existing}
    claimed: set[str] = set()

    # pass 1: hash match, pass 2: filename match
    for r in found:
        old = by_hash.get(r["sha256"])
        if old and old["policy_id"] not in claimed:
            r["policy_id"] = old["policy_id"]
            r["_old"] = old
            claimed.add(old["policy_id"])
            if old["filename"] != r["filename"]:
                notes.append(f"{old['policy_id']}: renamed {old['filename']} -> {r['filename']}")
    for r in found:
        if "policy_id" in r:
            continue
        old = by_name.get((r["company"], r["filename"].lower()))
        if old and old["policy_id"] not in claimed:
            r["policy_id"] = old["policy_id"]
            r["_old"] = old
            claimed.add(old["policy_id"])
            notes.append(f"WARNING {old['policy_id']}: content changed for {r['filename']} "
                         f"(sha256 differs) - re-run its Phase 1/2 work")

    gone = sorted({r["policy_id"] for r in existing} - claimed)
    if gone:
        raise AssertionError(f"registered ids whose PDF is missing: {gone}. Restore the files "
                             f"(ids are never reused or renumbered). Nothing was written.")

    # pass 3: mint new ids after the highest existing number per company
    next_n: dict[str, int] = {}
    for r in existing:
        code, n = r["policy_id"].rsplit("-", 1)
        next_n[code] = max(next_n.get(code, 0), int(n))
    for r in found:  # found is already sorted by company folder, then filename
        if "policy_id" not in r:
            n = next_n.get(r["company_code"], 0) + 1
            next_n[r["company_code"]] = n
            r["policy_id"] = f"{r['company_code']}-{n:02d}"
            notes.append(f"{r['policy_id']}: new ({r['filename']})")
    return found, notes


def merge_urls(rows: list[dict]) -> list[str]:
    notes = []
    src = C.read_csv(C.SOURCE_DOCUMENTS_CSV) if C.SOURCE_DOCUMENTS_CSV.exists() else []
    by_id = {s["policy_id"].strip(): s for s in src if s.get("policy_id", "").strip()}
    by_file = {s["filename"].strip().lower(): s for s in src if s.get("filename", "").strip()}
    matched = set()
    for r in rows:
        old = r.get("_old", {})
        s = by_id.get(r["policy_id"]) or by_file.get(r["filename"].lower())
        if s:
            matched.add(id(s))
        for col in ("brochure_url", "product_page_url"):
            r[col] = ((s or {}).get(col) or "").strip() or old.get(col, "")
    if src:
        unmatched = [s.get("policy_id") or s.get("filename") for s in src if id(s) not in matched]
        notes.append(f"source_documents.csv: {len(src) - len(unmatched)} rows matched")
        if unmatched:
            notes.append(f"WARNING source_documents.csv rows matched no PDF: {unmatched}")
    else:
        notes.append("source_documents.csv not found: URLs kept from previous registry (or empty)")
    return notes


def build_assignments(rows: list[dict], existing: list[dict]) -> list[dict]:
    """Keep existing assignments; new ids go round-robin over a company-interleaved order."""
    ids = {r["policy_id"] for r in rows}
    kept = [a for a in existing if a["policy_id"] in ids and a.get("worker", "").upper() in C.WORKERS]
    done = {a["policy_id"] for a in kept}
    groups: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: r["policy_id"]):
        if r["policy_id"] not in done:
            groups.setdefault(r["company_code"], []).append(r)
    order = []  # MET-01, NLI-01, FAR-01, MET-02, ... so each worker gets a mix of companies
    while any(groups.values()):
        for code in C.COMPANY_CODES.values():
            if groups.get(code):
                order.append(groups[code].pop(0))
    out = [{"policy_id": a["policy_id"], "worker": a["worker"].upper(),
            "company_code": a["policy_id"].rsplit("-", 1)[0]} for a in kept]
    load = {w: sum(1 for a in out if a["worker"] == w) for w in C.WORKERS}
    i = 0
    for r in order:
        if not kept:          # first run: strict A, B, C, D round-robin
            w = C.WORKERS[i % len(C.WORKERS)]
            i += 1
        else:                 # later runs: give new ids to the least-loaded worker
            w = min(C.WORKERS, key=lambda x: (load[x], x))
        load[w] += 1
        out.append({"policy_id": r["policy_id"], "worker": w, "company_code": r["company_code"]})
    return sorted(out, key=lambda a: a["policy_id"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="run.py registry")
    ap.add_argument("--dry-run", action="store_true", help="scan and print; write nothing")
    args = ap.parse_args(argv if argv is not None else [])
    if not args.dry_run:
        C.require_integrator("registry")
        C.ensure_dirs()

    found = scan()
    existing = C.read_csv(C.POLICY_REGISTRY_CSV) if C.POLICY_REGISTRY_CSV.exists() else []
    rows, notes = assign_ids(found, existing)
    notes += merge_urls(rows)
    for r in rows:
        r["first_registered"] = r.get("_old", {}).get("first_registered") or C.now_iso()
    rows.sort(key=lambda r: r["policy_id"])
    old_assign = C.read_csv(C.ASSIGNMENTS_CSV) if C.ASSIGNMENTS_CSV.exists() else []
    assigns = build_assignments(rows, old_assign)
    wmap = {a["policy_id"]: a["worker"] for a in assigns}

    print(f"\n{'policy_id':<8} {'w':<2} {'pages':>5} {'KB':>7}  filename")
    for r in rows:
        print(f"{r['policy_id']:<8} {wmap[r['policy_id']]:<2} {r['pages']:>5} {r['size_bytes'] // 1024:>7}  "
              f"{r['company']}/{r['filename']}")
    per_worker = {w: [a["policy_id"] for a in assigns if a["worker"] == w] for w in C.WORKERS}
    print()
    for w, ids in per_worker.items():
        print(f"worker {w}: {len(ids)} -> {', '.join(ids)}")
    for n in notes:
        print(f"[registry] {n}")

    if args.dry_run:
        C.print_handoff("0-registry (dry run)", "OK", counts={"pdfs": len(rows)},
                        next_step=f"WORKER {C.INTEGRATOR} runs: python run.py registry")
        return 0

    C.atomic_write_csv(C.POLICY_REGISTRY_CSV, rows, REGISTRY_FIELDS)
    C.atomic_write_csv(C.ASSIGNMENTS_CSV, assigns, ASSIGN_FIELDS)
    C.print_handoff(
        "0-registry", "OK",
        outputs={"policy_registry.csv": C.POLICY_REGISTRY_CSV, "assignments.csv": C.ASSIGNMENTS_CSV},
        counts={"policies": len(rows), **{f"worker_{w}": len(v) for w, v in per_worker.items()},
                "new_ids": sum(1 for r in rows if "_old" not in r)},
        notes=[n for n in notes if n.startswith("WARNING")],
        next_step="every worker: python run.py check  (then Phase 1 when it is delivered)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
