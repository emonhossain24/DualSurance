"""DualSurance - Phase 6 - phase6_selftest.py

The section 9 tests. No Gemini calls (HyDE in template mode; S6 is not called). Everything that writes files works
in a throwaway sandbox folder (never in evaluation/labels/returns) and is deleted afterwards.

  import phase6_selftest as T; T.run_all(engine)        # engine = phase5_rank.get_engine() (or None: pure tests only)
"""
from __future__ import annotations

import contextlib
import json
import math
import random
import re
import shutil
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np

import config as C
import phase3_filter as F
import phase5_rank as R
import phase6_eval as E

RESULTS: list[tuple[str, str, str]] = []
PID_RX = re.compile(r"^[A-Z]{3}-\d{2}$")


def _record(name: str, ok: bool | None, detail: str = "") -> None:
    status = "PASS" if ok else ("SKIP" if ok is None else "FAIL")
    RESULTS.append((name, status, detail))
    print(f"[selftest] {status:<4} {name}" + (f"  ({detail})" if detail else ""), flush=True)


def _try(name: str, fn, *a, **k):
    try:
        ok, detail = fn(*a, **k)
        _record(name, ok, detail)
    except Exception as e:  # noqa: BLE001
        _record(name, False, f"{type(e).__name__}: {e}")
        traceback.print_exc()


# ---------------------------------------------------------------------------- pure tests
def t_metrics():
    lab = {"A": 3, "B": 2, "C": 0, "D": 1}
    # ranked C, A, B: DCG = 0 + 7/log2(3) + 3/log2(4); ideal A, B, D = 7 + 3/log2(3) + 1/2
    want = (7 / math.log2(3) + 3 / 2) / (7 + 3 / math.log2(3) + 0.5)
    checks = {
        "ndcg": abs(E.ndcg_at_k(["C", "A", "B"], lab) - want) < 1e-12,
        "ndcg_perfect": abs(E.ndcg_at_k(["A", "B", "D"], lab) - 1.0) < 1e-12,
        "ndcg_all_zero_nan": math.isnan(E.ndcg_at_k(["A"], {"A": 0, "B": 0})),
        "mrr": E.mrr(["C", "D", "B"], lab) == 1 / 3,
        "mrr_none": E.mrr(["C", "D"], lab) == 0.0,
        "hit1": E.hit(["C", "D"], lab, 1) == 1.0 and E.hit(["C"], lab, 1) == 0.0,
        "recall": E.recall(["A", "C"], lab) == 0.5,
        "precision_shown": E.precision(["A", "C"], lab) == 0.5 and math.isnan(E.precision([], lab)),
        "round_half_up": E.round_half_up(1.5) == 2 and E.round_half_up(2.5) == 3 and E.round_half_up(0.49) == 0,
    }
    m1, lo1, hi1 = E.bootstrap_ci([0.1, 0.5, 0.9, 0.3])
    m2, lo2, hi2 = E.bootstrap_ci([0.1, 0.5, 0.9, 0.3])
    checks["bootstrap_seeded"] = (lo1, hi1) == (lo2, hi2) and abs(m1 - 0.45) < 1e-12 and lo1 <= m1 <= hi1
    h = E.holm({"a": 0.01, "b": 0.04, "c": 0.03})
    checks["holm"] = abs(h["a"] - 0.03) < 1e-12 and abs(h["c"] - 0.06) < 1e-12 and abs(h["b"] - 0.06) < 1e-12
    bad = [k for k, v in checks.items() if not v]
    return not bad, f"failed: {bad}" if bad else f"{len(checks)} checks"


def t_krippendorff():
    """Krippendorff (2011) 'Computing Krippendorff's alpha-reliability', 4 coders x 12 units: ordinal alpha = 0.815."""
    n = None
    A = [1, 2, 3, 3, 2, 1, 4, 1, 2, n, n, n]
    B = [1, 2, 3, 3, 2, 2, 4, 1, 2, 5, n, 3]
    Cc = [n, 3, 3, 3, 2, 3, 4, 2, 2, 5, 1, n]
    D = [1, 2, 3, 3, 2, 4, 4, 1, 2, 5, 1, n]
    units = [list(u) for u in zip(A, B, Cc, D)]
    a = E.krippendorff_alpha_ordinal(units)
    ok = abs(a - 0.815) < 0.0015
    detail = f"ordinal alpha {a:.4f} (textbook 0.815)"
    try:
        import krippendorff as KP
        mat = np.array([[np.nan if x is None else x for x in r] for r in (A, B, Cc, D)], dtype=float)
        pk = KP.alpha(reliability_data=mat, level_of_measurement="ordinal")
        ok = ok and abs(pk - a) < 1e-9
        detail += f"; krippendorff package {pk:.4f}"
    except ImportError:
        detail += "; package not installed"
    return ok, detail


def t_kappa():
    a = [0, 1, 2, 3, 3, 2, 1, 0]
    k_same = E.quadratic_kappa(a, a)
    # hand-computed quadratic kappa for one swapped pair
    b = [0, 1, 2, 3, 3, 2, 0, 1]
    k = E.quadratic_kappa(a, b)
    obs = np.zeros((4, 4))
    for x, y in zip(a, b):
        obs[x, y] += 1
    w = np.array([[(i - j) ** 2 / 9 for j in range(4)] for i in range(4)])
    exp = np.outer(obs.sum(1), obs.sum(0)) / obs.sum()
    want = 1 - (w * obs).sum() / (w * exp).sum()
    return abs(k_same - 1) < 1e-12 and abs(k - want) < 1e-12, f"kappa {k:.4f} vs hand {want:.4f}"


def t_sparse():
    ids = np.array([0, 10, 11, 10, 2, 1])            # 0 cls, 2 eos, 1 pad
    w = np.array([0.9, 0.2, 0.0, 0.5, 0.7, 0.3])
    out = E.sparse_from_token_weights(ids, w, {0, 1, 2, 3})
    ok = out == {"10": 0.5} and E.lexical_match({"10": 0.5, "7": 1.0}, {"10": 2.0}) == 1.0
    return ok, str(out)


def t_loader(path: Path | None = None):
    path = path or E.SCEN_CSV
    scen = E.load_profiles(path)
    ids = [s["id"] for s in scen]
    probs = []
    if len(scen) != 30:
        probs.append(f"{len(scen)} rows")
    if ids[:3] != ["001", "002", "003"] or not all(isinstance(i, str) and len(i) == 3 for i in ids):
        probs.append(f"ids lost leading zeros: {ids[:3]}")
    probs += E.check_groups(scen)
    table = E.phase3_table(scen)
    probs += E.check_phase3(scen, table)
    return not probs, "; ".join(probs[:5]) or f"30 rows, version {scen[0]['version']}, Phase 3 counts match"


# ---------------------------------------------------------------------------- engine tests
def _profiles(engine):
    scen = E.load_profiles(E.SCEN_CSV)
    return [(f"scenario {s['id']}", s["profile"]) for s in scen] + [(n, p) for n, p, _, _ in F.scenario_tests()]


def t_equality(engine):
    probs = E.equality_check(engine, _profiles(engine), mode="template")
    return not probs, "; ".join(probs[:5]) or "30 + 8 profiles: candidates, final (1e-9), S_sem, cosine, picks equal"


def t_isolation(engine):
    """Each ablation changes only its own component."""
    probs = []
    n_sec_changed = n_cos_changed = 0
    for name, prof in _profiles(engine):
        ctx = E.Ctx(engine, prof)
        if not ctx.cands:
            continue
        base = {r["policy_id"]: r for r in E.components(ctx, "template", "engine", dict(E.DEFAULT_OPTIONS), None)}

        def comp(**o):
            return {r["policy_id"]: r for r in E.components(ctx, "template", o.pop("table", "engine"),
                                                            {**E.DEFAULT_OPTIONS, **o}, None)}
        hdr = comp(hyde_header=True)
        for pid, r in hdr.items():
            b = base[pid]
            if r["_sec_cos"] != b["_sec_cos"]:
                probs.append(f"{name} {pid}: header changed a section cosine")
            if r["_sec_cos"] and r["S_sem"] != b["S_sem"]:
                probs.append(f"{name} {pid}: header changed section-based S_sem")
            n_cos_changed += r["cosine"] != b["cosine"]
        nos = comp(sections=False)
        for pid, r in nos.items():
            if r["S_sem"] != r["cosine"] or r["cosine"] != base[pid]["cosine"] or r["S_struct"] != base[pid]["S_struct"]:
                probs.append(f"{name} {pid}: noSec changed more than S_sem")
        doc = comp(table=E.DOC75_TABLE)
        for pid, r in doc.items():
            if r["cosine"] != base[pid]["cosine"] or r["_sec_cos"] != base[pid]["_sec_cos"] or \
                    r["S_struct"] != base[pid]["S_struct"]:
                probs.append(f"{name} {pid}: section table changed more than S_sem")
            n_sec_changed += r["S_sem"] != base[pid]["S_sem"]
        unk = comp(drop_unknown=False)
        for pid, r in unk.items():
            if r["cosine"] != base[pid]["cosine"] or r["S_struct"] != base[pid]["S_struct"]:
                probs.append(f"{name} {pid}: unknown changed more than S_sem")
            if any(abs(r["_sec_cos"][i] - c) > 1e-12 for i, c in base[pid]["_sec_cos"].items()):
                probs.append(f"{name} {pid}: unknown changed a known-known section cosine")
            if len(r["_sec_cos"]) != len(engine.headings):
                probs.append(f"{name} {pid}: unknown compared {len(r['_sec_cos'])} sections, not all 11")
        out0 = E.score_variant(engine, prof, hyde_mode="template", ctx=ctx)
        ns = E.score_variant(engine, prof, hyde_mode="template", ctx=ctx, options={"use_struct": False})
        w = ns["weights"]
        for c in ns["candidates"]:
            want = round(w["alpha"] * c["S_sem"] + w["beta"] * (c["S_lex"] or 0) - 0.05 * (c["status"] == "unverified"), 6)
            if abs(c["final"] - want) > 1e-9:
                probs.append(f"{name}: noStruct final has an S_struct term")
        nd = E.score_variant(engine, prof, hyde_mode="template", ctx=ctx, options={"diversity": False})
        if [c["final"] for c in nd["candidates"]] != [c["final"] for c in out0["candidates"]]:
            probs.append(f"{name}: noDiv changed scores")
        cl = E.score_variant(engine, prof, hyde_mode="template", ctx=ctx, options={"claim_penalty": 0.1})
        pct = E.claim_pcts(engine)
        for c0, c1 in zip(out0["candidates"], cl["candidates"]):
            low = pct.get(c0["company"]) is not None and pct[c0["company"]] < 40
            if abs((c0["final"] - c1["final"]) - (0.1 if low else 0.0)) > 1e-6:
                probs.append(f"{name} {c0['policy_id']}: claim penalty wrong")
    detail = (f"header changed cosine for {n_cos_changed} rows and no section cosine; doc 7.5 table changed S_sem for "
              f"{n_sec_changed} rows")
    return not probs, "; ".join(probs[:5]) or detail


def t_grid(engine, seed: int = 7):
    """Grid re-combination == a direct score_variant(weights=...) == Engine.recommend(weights=...) (same table)."""
    rng = random.Random(seed)
    pts = rng.sample(E.grid_points(lex_on=False), 3)
    probs = []
    for name, prof in _profiles(engine)[:12]:
        ctx = E.Ctx(engine, prof)
        if not ctx.cands:
            continue
        pre = E.precompute(ctx, "template", "engine", None)
        for al, be in pts:
            rec = E.recombine(pre, engine, al, be, lex_on=False)
            direct = [p["policy_id"] for p in E.score_variant(engine, prof, hyde_mode="template", ctx=ctx,
                                                                weights={"alpha": al, "beta": be})["picks"]]
            live = [p["policy_id"] for p in engine.recommend(prof, hyde_mode="template", session=False,
                                                              weights={"alpha": al, "beta": be})["picks"]]
            if not rec == direct == live:
                probs.append(f"{name} ({al},{be}): grid {rec} direct {direct} live {live}")
        pre75 = E.precompute(ctx, "template", E.DOC75_TABLE, None)
        al, be = pts[0]
        rec = E.recombine(pre75, engine, al, be, lex_on=False)
        direct = [p["policy_id"] for p in E.score_variant(engine, prof, hyde_mode="template", ctx=ctx, weights=
                                                            {"alpha": al, "beta": be}, section_table=E.DOC75_TABLE)["picks"]]
        if rec != direct:
            probs.append(f"{name}: doc 7.5 grid {rec} != direct {direct}")
    return not probs, "; ".join(probs[:4]) or f"3 grid points {pts} x 12 profiles"


def t_mix(engine):
    """mix_section_weights == Engine.section_weights for the live table (proves the 2:1 mix is the engine's)."""
    tab = engine.section_table
    probs = []
    for ps in (["protection"], ["education", "protection"], ["health", "savings"], ["retirement", "savings"]):
        a = E.mix_section_weights(tab, ps, len(engine.headings))
        b = engine.section_weights(ps)
        if a != b:
            probs.append(f"{ps}: {a} vs {b}")
    return not probs, "; ".join(probs) or f"table {'equal' if tab is None else 'from weights.json'}"


# ---------------------------------------------------------------------------- sandbox (files)
PATH_NAMES = ("SCEN_DIR", "LABELS_DIR", "RUNS_DIR", "REPORTS_DIR", "SCEN_CSV", "SCEN_SHA", "FORMS_DIR", "PACKETS_DIR",
              "RETURNS_DIR", "ADJ_CSV", "TO_ADJ_CSV", "VALIDATE_STATE", "SYSTEM_RUNS", "RUN_META", "PARTIAL",
              "WEIGHTS_LOCK", "WEIGHTS_JSON", "DEV_DIR", "AI_DRAFTS_CSV", "LABEL_SOURCE")


@contextlib.contextmanager
def sandbox():
    """Redirect every Phase 6 path into a temp folder; handoffs are not written. Deleted afterwards."""
    C.LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="p6sandbox-", dir=str(C.LOCAL_DIR)))
    saved = {n: getattr(E, n) for n in PATH_NAMES}
    saved_h = E.handoff.write_handoff
    try:
        E.SCEN_DIR, E.LABELS_DIR, E.RUNS_DIR, E.REPORTS_DIR = tmp / "scenarios", tmp / "labels", tmp / "runs", tmp / "reports"
        for d in (E.SCEN_DIR, E.LABELS_DIR, E.RUNS_DIR, E.REPORTS_DIR):
            d.mkdir(parents=True)
        E.SCEN_CSV, E.SCEN_SHA = E.SCEN_DIR / "scenarios.csv", E.SCEN_DIR / "scenarios.sha256"
        shutil.copyfile(saved["SCEN_CSV"], E.SCEN_CSV)
        E.FORMS_DIR, E.PACKETS_DIR, E.RETURNS_DIR = E.LABELS_DIR / "forms", E.LABELS_DIR / "packets", E.LABELS_DIR / "returns"
        E.ADJ_CSV, E.TO_ADJ_CSV, E.VALIDATE_STATE = E.LABELS_DIR / "adjudication.csv", E.LABELS_DIR / "to_adjudicate.csv", \
            E.LABELS_DIR / "validate_state.json"
        E.SYSTEM_RUNS, E.RUN_META, E.PARTIAL = E.RUNS_DIR / "system_runs.csv", E.RUNS_DIR / "run_meta.json", \
            E.RUNS_DIR / "partial.jsonl"
        E.WEIGHTS_LOCK, E.WEIGHTS_JSON = E.RUNS_DIR / "weights_lock.json", tmp / "weights.json"
        E.DEV_DIR = tmp / "dev"
        E.AI_DRAFTS_CSV = E.LABELS_DIR / "ai_drafts.csv"
        E.LABEL_SOURCE = E.LABELS_DIR / "label_source.json"
        E.handoff.write_handoff = lambda *a, **k: None
        yield tmp
    finally:
        for n, v in saved.items():
            setattr(E, n, v)
        E.handoff.write_handoff = saved_h
        shutil.rmtree(tmp, ignore_errors=True)


def _empty_sid() -> str:
    """The scenario the SQL filter leaves empty in the current scenario set (020 in v1/v2, 018 in v3)."""
    v = E.scen_version()
    return next(k for k, n in E.PHASE3_EXPECTED[v]["n"].items() if n == 0)


class _A:
    def __init__(self, **k):
        self.__dict__.update({"refreeze": False, "experts": "", "allow_cpu": True, "fresh": False, "mode": "x",
                              "ai_drafts_in_form": False, "preview_ai": False, "defaults": False, "scores": "",
                              "label_status": "", **k})


def _rel_col(ws) -> int:
    for row in ws.iter_rows():
        if row[0].value == "policy_id":
            return next(c.column for c in row if c.value == "rel (0-3)")
    raise AssertionError(f"{ws.title}: no header")


def _fill_returns(n_experts: int, seed: int = 11, change_share: float = 0.0, forms: list | None = None) -> dict:
    """SYNTHETIC test labels (sandbox only): shared base + noise; with AI drafts, blind cells are filled and a share of
    the shown drafts is changed. Never real expert data. Returns {'changed': n, 'blind_filled': n}."""
    from openpyxl import load_workbook
    rng = random.Random(seed)
    E.RETURNS_DIR.mkdir(parents=True, exist_ok=True)
    base, info = {}, {"changed": 0, "blind_filled": 0}
    forms = forms or [p for p in sorted(E.FORMS_DIR.glob("*.xlsx")) if not E.is_retest(p)][:n_experts]
    for form in forms:
        wb = load_workbook(form)
        for ws in wb.worksheets:
            if not ws.title.startswith("S"):
                continue
            rc = _rel_col(ws)
            for row in ws.iter_rows():
                pid = str(row[0].value or "")
                if not PID_RX.match(pid):
                    continue
                key = (ws.title, pid)
                cur = ws.cell(row[0].row, rc).value
                if change_share and cur is not None and str(cur) != "":
                    if rng.random() < change_share:
                        ws.cell(row[0].row, rc).value = (int(cur) + 1) % 4
                        info["changed"] += 1
                    continue
                base.setdefault(key, rng.choice([0, 0, 0, 1, 1, 2, 3]))
                if change_share and (cur is None or str(cur) == ""):
                    info["blind_filled"] += 1
                ws.cell(row[0].row, rc).value = max(0, min(3, base[key] + rng.choice([0, 0, 0, 1, -1])))
            if ws.title == f"S{_empty_sid()}":
                for row in ws.iter_rows():
                    if row[0].value == "no_suitable_policy":
                        ws.cell(row[0].row, 3).value = "x"
                    if PID_RX.match(str(row[0].value or "")):
                        ws.cell(row[0].row, rc).value = 0
        wb.save(E.RETURNS_DIR / form.name)
    return info


def _synthetic_runs(engine_or_none) -> None:
    """Tiny SYNTHETIC system_runs (S1 from the real filter, S5 = S1 reversed) + meta, so final can be exercised."""
    scen = E.load_profiles(E.SCEN_CSV)
    rows, table = [], E.phase3_table(scen)
    for s in scen:
        res = F.hard_filter(s["profile"])
        cands = list(res.eligible_ids) + list(res.unverified_ids)
        for system, order in (("S1", cands[:3]), ("S5", list(reversed(cands))[:3])):
            if not order:
                rows.append({"system": system, "ablation": "", "scenario_id": s["id"], "group": s["group"], "rank": "",
                             "policy_id": "", "variant_id": "", "score": "", "status": "", "mandatory_violation": "",
                             "latency_ms": "", "hyde_path": "", "gemini_calls": 0, "error": ""})
            for i, p in enumerate(order, 1):
                rows.append({"system": system, "ablation": "", "scenario_id": s["id"], "group": s["group"], "rank": i,
                             "policy_id": p, "variant_id": res.best_variant[p], "score": 1.0 / i, "status": "eligible",
                             "mandatory_violation": False, "latency_ms": 10.0 * i, "hyde_path": "template",
                             "gemini_calls": 0, "error": ""})
    C.atomic_write_csv(E.SYSTEM_RUNS, rows, E.RUN_COLUMNS)
    C.atomic_write_json(E.WEIGHTS_JSON, {"alpha": 0.5, "beta": 0.0, "section_weights": E.DOC75_TABLE})
    sha = E.sha256_file(E.WEIGHTS_JSON)
    C.atomic_write_json(E.WEIGHTS_LOCK, {"weights_json_sha256": sha})
    C.atomic_write_json(E.RUN_META, {"phase3": table, "weights_sha256": sha, "scenario_version": scen[0]["version"],
                                     "scenarios_sha256": E.scenario_sha(), "device": "test", "hyde_mode": "template",
                                     "weights": {"alpha": 0.5, "beta": 0.0}, "catalogue_version": "test",
                                     "embed_revision": "test", "lexical": {"status": "off (test)", "method": "c",
                                                                            "live_engine": {"reason": "test"}},
                                     "models": {}, "llm_stats": {}, "equality_problems": [], "fallbacks": []})


def t_roundtrip():
    """draft -> synthetic labels in a sandbox -> validate -> final; then refusals. Sandbox deleted afterwards."""
    saved_min = getattr(C, "PHASE6_MIN_EXPERTS", None)
    C.PHASE6_MIN_EXPERTS = 2                       # this test checks the 2-expert refusals
    try:
        return _t_roundtrip()
    finally:
        if saved_min is None:
            del C.PHASE6_MIN_EXPERTS
        else:
            C.PHASE6_MIN_EXPERTS = saved_min


def _synthetic_drafts() -> None:
    """SYNTHETIC AI drafts for the sandbox test only (the real ones come from labels/ai_drafts.csv)."""
    import csv
    scen = E.load_profiles(E.SCEN_CSV)
    ids = json.loads((C.BUNDLE_DIR / "policy_ids.json").read_text(encoding="utf-8"))
    rng = random.Random(5)
    E.LABELS_DIR.mkdir(parents=True, exist_ok=True)
    with open(E.AI_DRAFTS_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["scenario_id", "policy_id", "draft_rel", "draft_reason", "scenario_version"])
        for sc in scen:
            for p in ids:
                w.writerow([sc["id"], p, rng.choice([0, 0, 1, 2, 3]), "synthetic test reason", sc["version"]])


def t_roundtrip_single():
    """ONE expert with AI drafts: draft form (draft columns, blind items, re-rating sheet) -> synthetic checking ->
    validate (changed share, blind agreement, re-rating) -> final. Sandbox deleted afterwards."""
    saved_min = getattr(C, "PHASE6_MIN_EXPERTS", None)
    C.PHASE6_MIN_EXPERTS = 1
    try:
        with sandbox() as tmp:
            probs = []
            _synthetic_drafts()
            if E.cmd_draft(_A(experts="T1", ai_drafts_in_form=True)) != 0:
                probs.append("draft failed")
            from openpyxl import load_workbook
            meta = json.loads((E.SCEN_DIR / "draft_meta.json").read_text())
            blind = {tuple(x.split("|")) for x in meta["ai_drafts"]["blind_items"]}
            if not meta["ai_drafts"]["used"] or not 40 <= len(blind) <= 80:
                probs.append(f"blind items {len(blind)} (expected about 10% of 600)")
            wb = load_workbook(E.FORMS_DIR / "T1.xlsx")
            ws = wb["S001"]
            heads = [c.value for row in ws.iter_rows() if row[0].value == "policy_id" for c in row if c.value]
            if heads != list(E.DRAFT_HEADERS):
                probs.append(f"headers {heads}")
            rc = _rel_col(ws)
            for row in ws.iter_rows():
                pid = str(row[0].value or "")
                if PID_RX.match(pid):
                    v = ws.cell(row[0].row, rc).value
                    if ("001", pid) in blind and v not in (None, ""):
                        probs.append(f"blind item 001/{pid} is pre-filled")
                    if ("001", pid) not in blind and v in (None, ""):
                        probs.append(f"shown item 001/{pid} is not pre-filled")
            rt = E.FORMS_DIR / "T1_retest.xlsx"
            if not rt.exists() or len([n for n in load_workbook(rt).sheetnames if n.startswith("S")]) != E.RETEST_N:
                probs.append("re-rating sheet missing or wrong size")
            info = _fill_returns(1, change_share=0.1)
            _fill_returns(1, seed=12, forms=[rt])
            # the re-rating file must keep its _retest name
            if not (E.RETURNS_DIR / "T1_retest.xlsx").exists():
                probs.append("retest return not written")
            _synthetic_runs(None)
            if E.cmd_validate(_A()) != 0:
                probs.append("validate failed with one expert")
            ag = json.loads((E.REPORTS_DIR / "agreement.json").read_text())
            d, r = ag["ai_drafts"], ag["retest"]
            ret = load_workbook(E.RETURNS_DIR / "T1.xlsx")
            truth = 0
            for ws in ret.worksheets:
                if not ws.title.startswith("S"):
                    continue
                rc, dc = _rel_col(ws), None
                for row in ws.iter_rows():
                    if row[0].value == "policy_id":
                        dc = next(c.column for c in row if c.value == "AI draft (0-3)")
                    elif dc and PID_RX.match(str(row[0].value or "")):
                        dv, rv = ws.cell(row[0].row, dc).value, ws.cell(row[0].row, rc).value
                        truth += isinstance(dv, int) and rv is not None and int(rv) != dv
            if d.get("changed") != truth or truth < info["changed"]:
                probs.append(f"changed {d.get('changed')} != {truth} counted in the returned file")
            if d.get("blind_n") != len(blind) or d.get("blind_missing") != 0:
                probs.append(f"blind n {d.get('blind_n')} vs {len(blind)}, missing {d.get('blind_missing')}")
            if not r.get("found") or r.get("n", 0) < 5 * 10:
                probs.append(f"re-rating not measured: {r}")
            if E.cmd_final(_A()) != 0:
                probs.append("final failed with one expert")
            rep = (E.REPORTS_DIR / "report.md").read_text()
            for need in ("How the labels were made", "drafted by an AI", "Only one expert", "Re-rating"):
                if need not in rep:
                    probs.append(f"report lacks {need!r}")
            detail = (f"{len(blind)} blind items, {d.get('changed')} changed drafts detected, re-rating kappa "
                      f"{r.get('kappa', float('nan')):.3f}; sandbox {tmp.name} removed")
        return not probs, "; ".join(probs[:6]) or detail
    finally:
        if saved_min is None:
            del C.PHASE6_MIN_EXPERTS
        else:
            C.PHASE6_MIN_EXPERTS = saved_min


def t_blind_preview():
    """Default flow: BLIND form (no AI column, empty scores) -> preview with AI drafts (separate folder, banner) ->
    the expert's own labels -> validate (AI vs expert on all items) -> final (blind wording). Sandbox removed."""
    saved_min = getattr(C, "PHASE6_MIN_EXPERTS", None)
    C.PHASE6_MIN_EXPERTS = 1
    try:
        with sandbox() as tmp:
            probs = []
            _synthetic_drafts()
            E.cmd_draft(_A(experts="T1"))
            from openpyxl import load_workbook
            ws = load_workbook(E.FORMS_DIR / "T1.xlsx")["S009"]
            heads = [c.value for row in ws.iter_rows() if row[0].value == "policy_id" for c in row if c.value]
            if heads != list(E.PLAIN_HEADERS):
                probs.append(f"blind form has columns {heads}")
            rc = _rel_col(ws)
            if any(ws.cell(row[0].row, rc).value not in (None, "") for row in ws.iter_rows()
                   if PID_RX.match(str(row[0].value or ""))):
                probs.append("blind form has pre-filled scores")
            text = " ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value)
            if "synthetic test reason" in text:
                probs.append("AI reasons leaked into the blind form")
            _synthetic_runs(None)
            if E.cmd_final(_A(preview_ai=True)) != 0:
                probs.append("preview failed")
            prev = E.REPORTS_DIR / "preview_ai" / "report.md"
            if not prev.exists() or "PREVIEW" not in prev.read_text()[:200]:
                probs.append("preview report missing or without banner")
            if (E.REPORTS_DIR / "report.md").exists():
                probs.append("preview wrote reports/report.md")
            _fill_returns(1)
            E.cmd_validate(_A())
            d = json.loads((E.REPORTS_DIR / "agreement.json").read_text())["ai_drafts"]
            if not d.get("mode", "").startswith("reference") or d.get("blind_n") != 600 or d.get("shown") != 0:
                probs.append(f"AI-vs-expert stats wrong: { {k: d.get(k) for k in ('mode', 'blind_n', 'shown')} }")
            if E.cmd_final(_A()) != 0:
                probs.append("final failed")
            rep = (E.REPORTS_DIR / "report.md").read_text()
            if "blind by 1 domain expert" not in rep or "PREVIEW" in rep:
                probs.append("final report wording wrong")
            detail = f"blind form, preview kept separate, AI vs expert kappa {d.get('blind_kappa')} on 600; {tmp.name} removed"
        return not probs, "; ".join(probs) or detail
    finally:
        if saved_min is None:
            del C.PHASE6_MIN_EXPERTS
        else:
            C.PHASE6_MIN_EXPERTS = saved_min


def _t_roundtrip():
    with sandbox() as tmp:
        probs = []
        if E.cmd_draft(_A(experts="T1,T2,T3")) != 0:
            probs.append("draft failed")
        forms = sorted(E.FORMS_DIR.glob("*.xlsx"))
        if len(forms) != 3:
            probs.append(f"{len(forms)} workbooks")
        from openpyxl import load_workbook
        wb = load_workbook(forms[0])
        text = " ".join(str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row if c.value)
        scen = E.load_profiles(E.SCEN_CSV)
        leaks = [s["id"] for s in scen if s["notes"] and s["notes"] in text]
        if leaks:
            probs.append(f"scenario_notes leaked into the workbook for {leaks[:5]}")
        if "Not stated in the reviewed source" in text or "S_sem" in text or "eligible" in text.lower().split():
            probs.append("summary text / system output in the workbook")
        if not wb["S001"].protection.sheet:
            probs.append("sheets not protected")
        # final must refuse with 0 and 1 expert files
        _synthetic_runs(None)
        try:
            E.cmd_final(_A())
            probs.append("final ran with 0 expert files")
        except E.Refuse:
            pass
        _fill_returns(1)
        try:
            E.cmd_validate(_A())
        except E.Refuse:
            pass
        try:
            E.cmd_final(_A())
            probs.append("final ran with 1 expert file")
        except E.Refuse:
            pass
        _fill_returns(3)
        rc = E.cmd_validate(_A())
        if rc != 0:
            probs.append(f"validate returned {rc}")
        agree = json.loads((E.REPORTS_DIR / "agreement.json").read_text())
        # stale validate: change a returned file after validate
        f0 = sorted(E.RETURNS_DIR.glob("*.xlsx"))[0]
        saved = f0.read_bytes()
        f0.write_bytes(saved + b"\0")
        try:
            E.cmd_final(_A())
            probs.append("final ran on a stale validate")
        except E.Refuse:
            pass
        f0.write_bytes(saved)
        if E.cmd_final(_A()) != 0:
            probs.append("final failed")
        rep = (E.REPORTS_DIR / "report.md").read_text()
        for need in ("Main results", "Limitations", "Krippendorff", "Holm"):
            if need not in rep:
                probs.append(f"report lacks {need}")
        per = E.C.read_csv(E.REPORTS_DIR / "per_scenario.csv")
        e0 = _empty_sid()
        s020 = [r for r in per if r["scenario_id"] == e0 and r["system"] == "S1"]
        if not s020 or s020[0]["expected_no_result"] != "True" or s020[0]["returned_empty"] != "True":
            probs.append(f"{e0} no-result not counted")
        detail = f"alpha {agree['krippendorff_alpha_ordinal']:.3f} on synthetic labels; sandbox {tmp.name} removed"
    return not probs, "; ".join(probs) or detail


def t_drafts_version():
    """AI drafts made for one scenario set are ignored for another (same ids can be different people)."""
    import csv
    with sandbox():
        _synthetic_drafts()
        v = E.scen_version()
        ok, why = E.drafts_status(v)
        assert ok, why
        rows = list(csv.DictReader(open(E.AI_DRAFTS_CSV, encoding="utf-8")))
        for r in rows:
            r["scenario_version"] = "v_other"
        with open(E.AI_DRAFTS_CSV, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n"); w.writeheader(); w.writerows(rows)
        ok, why = E.drafts_status(v)
        assert not ok and "ignored" in why, why
        assert E.ai_draft_stats([], [], [])["used"] is False
        try:
            E._ai_pseudo_expert([], [])
            raise AssertionError("preview accepted drafts for another scenario set")
        except E.Refuse:
            pass
        with open(E.AI_DRAFTS_CSV, "w", newline="", encoding="utf-8") as f:      # old file without the column
            f.write("scenario_id,policy_id,draft_rel,draft_reason\n001,X,1,r\n")
        assert not E.drafts_status(v)[0]
    return True, "drafts for another scenario set (or without scenario_version) are ignored; preview refuses"


def t_import():
    """Expert's own scores CSV -> returns/E1.xlsx unchanged; gaps refuse; status is recorded."""
    import csv
    with sandbox() as tmp:
        assert E.cmd_draft(_A(experts="E1", refreeze=True)) == 0
        scen = E.load_profiles(E.SCEN_CSV)
        sids = [x["id"] for x in scen]
        pids = sorted(E.engine_lite().policy_ids) if hasattr(E, "engine_lite") else None
        wb0 = E.read_workbook(E.FORMS_DIR / "E1.xlsx", sids, pids)
        pids = sorted({k[1] for k in wb0["labels"]})
        rng = random.Random(3)
        want = {(s, p): rng.choice([0, 1, 1, 2, 3]) for s in sids for p in pids}
        src = tmp / "E1_scores.csv"
        def write(skip=None):
            with open(src, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["scenario_id", "policy_id", "draft_rel", "draft_reason"])
                for (s, p), v in want.items():
                    if (s, p) != skip:
                        w.writerow([str(int(s)), p, v, f"reason {s} {p}"])     # ids without zero padding on purpose
        write(skip=(sids[0], pids[0]))
        try:
            E.cmd_import(_A(scores=str(src), label_status="draft", experts="E1"))
            raise AssertionError("import accepted a file with a missing score")
        except E.Refuse as e:
            assert "no score" in str(e), e
        assert not (E.RETURNS_DIR / "E1.xlsx").exists()
        write()
        assert E.cmd_import(_A(scores=str(src), label_status="draft", experts="E1")) == 0
        got = E.read_workbook(E.RETURNS_DIR / "E1.xlsx", sids, pids)
        assert not got["errors"], got["errors"]
        assert got["labels"] == want, "imported scores differ from the file"
        ls = E.label_source()
        assert ls["status"] == "draft" and ls["rows"] == len(want), ls
    return True, f"{len(want)} scores imported unchanged; a missing score refuses; status recorded"


def t_run_refusals(engine):
    with sandbox():
        probs = []
        E.C.atomic_write_text(E.SCEN_SHA, E.scenario_sha() + "  scenarios.csv\n")
        try:
            E.run_preconditions(engine, _A())
            probs.append("run started without weights_lock.json")
        except E.Refuse:
            pass
        C.atomic_write_json(E.WEIGHTS_JSON, {"alpha": 0.5, "beta": 0.1})
        C.atomic_write_json(E.WEIGHTS_LOCK, {"weights_json_sha256": E.sha256_file(E.WEIGHTS_JSON)})
        C.atomic_write_json(E.WEIGHTS_JSON, {"alpha": 0.6, "beta": 0.1})          # edited after the lock
        try:
            E.run_preconditions(engine, _A())
            probs.append("run started with a stale weights lock")
        except E.Refuse:
            pass
        C.atomic_write_json(E.WEIGHTS_LOCK, {"weights_json_sha256": E.sha256_file(E.WEIGHTS_JSON)})
        E.C.atomic_write_text(E.SCEN_SHA, "0" * 64 + "  scenarios.csv\n")
        try:
            E.run_preconditions(engine, _A())
            probs.append("run started with changed scenarios")
        except E.Refuse:
            pass
    return not probs, "; ".join(probs) or "missing lock, stale lock, changed scenarios: all refused"


def t_lexical(lex):
    if lex is None:
        return None, "lexical not loaded in this test"
    if not lex.available:
        return True, f"method c: {E.NOT_AVAILABLE_LEX} ({lex.status[:120]})"
    c = lex.checks
    ok = c.get("non_negative") and c.get("no_special_tokens") and c.get("stable") and c.get("nonempty")
    return bool(ok), f"method {lex.method}: {c}"


def run_all(engine=None, lexical=None, roundtrip: bool = True) -> list:
    RESULTS.clear()
    t0 = time.time()
    _try("metrics (NDCG, MRR, Hit, Recall, P, bootstrap seed, Holm)", t_metrics)
    _try("Krippendorff alpha textbook value", t_krippendorff)
    _try("quadratic kappa", t_kappa)
    _try("BGE-M3 sparse aggregation", t_sparse)
    _try("scenario loader + Phase 3 counts", t_loader)
    if engine is not None:
        _try("score_variant == Engine.recommend (30 + 8, template)", t_equality, engine)
        _try("section-weight mix == Engine.section_weights", t_mix, engine)
        _try("each ablation changes only its component", t_isolation, engine)
        _try("grid re-combination == direct == recommend(weights=...)", t_grid, engine)
        _try("run refuses (missing/stale lock, changed scenarios)", t_run_refusals, engine)
    else:
        _record("engine tests", None, "no engine given")
    _try("lexical", t_lexical, lexical)
    if roundtrip:
        _try("workbook round trip + final refusals (sandbox)", t_roundtrip)
        _try("one expert + AI drafts + blind items + re-rating (sandbox)", t_roundtrip_single)
        _try("blind form + AI preview + expert's own labels (sandbox)", t_blind_preview)
        _try("AI drafts tied to their scenario set", t_drafts_version)
        _try("import of the expert's own scores file", t_import)
    n_fail = sum(1 for _, s, _ in RESULTS if s == "FAIL")
    print(f"[selftest] {len(RESULTS)} tests, {n_fail} failed, {time.time() - t0:.1f} s")
    return RESULTS
