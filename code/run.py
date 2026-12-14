"""DualSurance - run.py - single entry point.

Usage (from the code/ folder):  python run.py <command> [args]

Each command imports code/<module>.py and calls its main(argv). Phases not delivered yet print
"not built yet". Integrator-only commands refuse to run unless DUALSURANCE_WORKER=D.
A quota/call-cap stop (llm.StopRun) exits cleanly with code 2 after printing stats:
finished work is already on disk, so rerunning the same command resumes.
"""
from __future__ import annotations

import importlib
import importlib.util
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# command -> (module, integrator_only, help). Edit module names here if your phase files differ.
COMMANDS = {
    "check":    ("check_env",        False, "environment health check (every worker)"),
    "registry": ("registry",         True,  "scan PDFs, mint ids, write registry + assignments (D); --dry-run for anyone"),
    "phase1":   ("phase1_extract",   False, "P1: Gemini extraction of my assigned PDFs -> workers/member_X/"),
    "merge1":   ("merge",            True,  "P1: merge worker JSONL into a review sheet (D); --force = test merge"),
    "finalize": ("merge",            True,  "P1: reviewed sheet -> master/policies_master.csv (D)"),
    "status":   ("merge",            False, "P1: per-worker progress (ids done, variants, DONE.json)"),
    "phase2":   ("phase2_index",     False, "P2: 11-heading summaries + grounding + BGE-M3 vectors -> worker phase2/"),
    "bundle":   ("merge",            True,  "P2: build bundle/ (SQLite, vectors, Chroma zip, cards, manifest) (D)"),
    "phase3":   ("phase3_filter",    False, "P3: questionnaire -> UserProfile -> SQL hard filter (test run)"),
    "phase4":   ("phase4_hyde",      False, "P4: HyDE ideal-policy text -> query vector (test run)"),
    "phase5":   ("phase5_rank",      False, "P5: rank candidates, top 0-3 with evidence (test run)"),
    "app":      ("phase5_app",       False, "P5: launch the Gradio site"),
    "phase6":   ("phase6_eval",      False, "P6: evaluation, --mode draft|tune|run|validate|final (tune: WORKER D)"),
}
PHASE6_MODES = ("draft", "tune", "run", "validate", "final")
ENTRY = {"merge1": "merge1", "finalize": "finalize", "status": "status", "bundle": "build_bundle"}


def help_text() -> str:
    lines = ["DualSurance - python run.py <command> [args]", "", "commands:"]
    for cmd, (mod, integ, desc) in COMMANDS.items():
        lines.append(f"  {cmd:<9} {desc}")
    lines += ["", "examples:", "  python run.py check", "  python run.py registry --dry-run",
              "  python run.py phase6 --mode draft"]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(help_text())
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd not in COMMANDS:
        print(f"unknown command: {cmd!r}\n")
        print(help_text())
        return 64

    if cmd == "phase6":
        if "--mode" not in rest or rest.index("--mode") + 1 >= len(rest) \
                or rest[rest.index("--mode") + 1] not in PHASE6_MODES:
            print(f"phase6 needs --mode {'|'.join(PHASE6_MODES)}")
            return 64

    try:
        import config as C
    except RuntimeError as e:  # env vars missing
        print(f"config error: {e}")
        return 78

    module_name, integrator_only, _ = COMMANDS[cmd]
    if integrator_only and not C.IS_INTEGRATOR and not (cmd == "registry" and "--dry-run" in rest):
        print(f"'{cmd}' is integrator-only: run it from WORKER {C.INTEGRATOR}'s Colab (you are {C.WORKER}).")
        return 77
    if importlib.util.find_spec(module_name) is None:
        print(f"'{cmd}' is not built yet: code/{module_name}.py does not exist.")
        return 69

    try:
        mod = importlib.import_module(module_name)
        rc = getattr(mod, ENTRY.get(cmd, "main"))(rest)
        return int(rc or 0)
    except KeyboardInterrupt:
        print("\ninterrupted - finished items are saved; rerun to resume")
        return 130
    except Exception as e:
        llm = sys.modules.get("llm")
        if llm is not None and isinstance(e, llm.StopRun):
            print(f"\nCLEAN STOP: {e}")
            C.print_handoff(cmd, "PARTIAL", notes=[str(e)], next_step=f"rerun: python run.py {' '.join(argv)}")
            return 2
        traceback.print_exc()
        C.print_handoff(cmd, "FAILED", notes=[f"{type(e).__name__}: {e}"])
        return 1
    finally:
        llm = sys.modules.get("llm")
        if llm is not None and llm.stats().get("calls", 0) + llm.stats().get("cache_hits", 0) > 0:
            llm.print_stats()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
