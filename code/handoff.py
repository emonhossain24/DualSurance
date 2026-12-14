"""Write, combine and show phase HANDOFF blocks."""
import json, os, datetime
from pathlib import Path

ROOT = Path(os.environ.get("DUALSURANCE_ROOT", "/content/drive/MyDrive/DualSurance"))
HDIR = ROOT / "code" / "handoffs"
COMBINED = ROOT / "code" / "HANDOFFS.md"
FIELDS = ["Status", "Schema version", "Files written", "Functions exposed",
          "Counts", "Model IDs", "Tests", "Known unknowns", "Next phase must not assume"]

def _fmt(value):
    if isinstance(value, dict):
        return "\n".join(f"  - {k}: {v}" for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return "\n".join(f"  - {v}" for v in value)
    return f" {value}"

def write_handoff(phase, info, worker=None):
    """phase: 0-6. info: dict keyed by FIELDS. worker: 'A'..'D' for per-worker runs."""
    missing = [f for f in FIELDS if f not in info]
    if missing:
        raise ValueError(f"Handoff missing fields: {missing}")
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    who = worker or os.environ.get("DUALSURANCE_WORKER", "?")
    lines = [f"=== PHASE {phase} HANDOFF ===", f"Written: {stamp} by worker {who}"]
    for f in FIELDS:
        v = _fmt(info[f])
        lines.append(f"{f}:{v}" if v.startswith(" ") else f"{f}:\n{v}")
    text = "\n".join(lines) + "\n"
    HDIR.mkdir(parents=True, exist_ok=True)
    name = f"phase{phase}" + (f"_{worker}" if worker else "")
    tmp = HDIR / f"{name}.md.tmp"
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(HDIR / f"{name}.md")                      # atomic
    (HDIR / f"{name}.json").write_text(json.dumps(info, indent=2, default=str), encoding="utf-8")
    print(text)
    return text

def combine():
    """Integrator: rebuild HANDOFFS.md from all phase files, in phase order."""
    files = sorted(HDIR.glob("phase*.md"), key=lambda p: (int(p.stem[5]), p.stem))
    body = "# DualSurance handoffs\n\n" + "\n".join(p.read_text(encoding="utf-8") for p in files)
    COMBINED.write_text(body, encoding="utf-8")
    print(f"HANDOFFS.md rebuilt from {len(files)} files")

def show(*phases):
    """Print handoffs to copy into the next chat, e.g. show(0, 1, 2)."""
    for p in phases:
        for f in sorted(HDIR.glob(f"phase{p}*.md")):
            print(f.read_text(encoding="utf-8"))
