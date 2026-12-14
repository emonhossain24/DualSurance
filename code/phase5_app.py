"""DualSurance - Phase 5 - phase5_app.py

The public website (Gradio Blocks). The Engine (phase5_rank) is loaded ONCE per process and shared.

  python run.py app                 launch with a public gradio.live link (share=True) and block
  python run.py app --no-share      local only (tests)
  notebook:  import phase5_app as APP;  url = APP.launch()      (in-process: the Engine loads once)

Design: doc section 8 + the 9b resolutions (consent on step 1, no free-text box, #0B7F72 for teal text and
primary buttons, Inter + Noto Sans Bengali, NLI text wordmark, disabled 'not available' buttons, no claim number
without year/metric/source/as-of, up to 3 reasons, 'more' toggles, text badges for unverified picks).
Every value shown in gr.HTML is HTML-escaped. Visitors never see raw errors or the API key: errors go to
workers/member_<W>/phase5/app_log.jsonl and the visitor gets a reference id.
"""
import argparse
import html
import inspect
import re
import uuid
from typing import Any

import gradio as gr

import config as C
import phase3_filter as F
import phase5_rank as R

CONCURRENCY = 4      # queue workers: embedding is serialised by the Engine's lock, so 4 workers let up to 4
                     # visitors overlap their Gemini waits / filter work while one batch embeds at a time
PROGRESS = ("Checking eligibility", "Understanding your needs", "Ranking policies")
FONT_STACK = 'Inter, "Noto Sans Bengali", system-ui, sans-serif'
TEAL_UI, TEAL_TEXT, NAVY, BG = "#0E9F8E", "#0B7F72", "#0F2A44", "#F5F4F1"
BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

PURPOSE_LABELS = [("Protect my family if I die", "protection"), ("Save for my children's education", "education"),
                  ("Build savings", "savings"), ("Retirement income (pension)", "retirement"),
                  ("Health and hospital cover", "health")]
OCCUPATION_LABELS = [("Private-sector salaried", "private_salaried"), ("Government employee", "government"),
                     ("Business owner", "business"), ("Self-employed", "self_employed"),
                     ("Professional (doctor, lawyer, ...)", "professional"), ("Daily wage worker", "daily_wage"),
                     ("Homemaker", "homemaker"), ("Student", "student"), ("Retired", "retired"), ("Other", "other"),
                     ("Prefer not to say", "")]
MODE_LABELS = [("No preference", ""), ("Monthly", "monthly"), ("Quarterly", "quarterly"),
               ("Half-yearly", "half_yearly"), ("Yearly", "yearly"), ("One-time (single premium)", "single")]

# one plain-language "why we ask" line per question
WHY = {
    "consent": "We only use your answers to find matching policies. Nothing is sent to an insurer.",
    "age": "Every policy has entry-age limits, so your age decides which plans you can join.",
    "occupation_type": "Government employees usually retire at 59 and others at 60, which shapes the term we suggest.",
    "tobacco": "Insurers often charge tobacco users more, so we flag it. It never removes a policy.",
    "monthly_income_bdt": "Your income sets how much cover your family would need and what is affordable.",
    "monthly_family_cost_bdt": "Household spending is what the cover should replace if you were not there.",
    "num_dependents": "People who rely on your income are the main reason to have life cover.",
    "children_ages": "Child plans need a child under 18, and your youngest child's age shapes the term.",
    "loans_bdt": "Cover that also repays loans keeps debts from falling on your family.",
    "existing_cover_bdt": "Cover you already have is taken off what you still need.",
    "purpose_main": "Your main goal decides which kind of policy fits best.",
    "purpose_second": "A second goal counts half as much as the main one.",
    "education_cost_bdt": "This helps size an education fund. Only needed if education is a goal.",
    "years_to_education": "This sets the policy term for an education plan.",
    "monthly_budget_bdt": "Policies above your budget are ranked lower, because unaffordable policies tend to lapse.",
    "preferred_term_yrs": "If you already know the term you want, we use it instead of our suggestion.",
    "wants_health": "Some plans include health, critical illness or hospital cover.",
    "ongoing_condition": "Never used to exclude a policy. It only reminds you to check waiting periods.",
    "islamic_pref": "If you choose Islamic only, Shariah-compliant (takaful) plans are preferred.",
    "payment_mode_pref": "Plans differ in how often you can pay.",
}
FIELDS = ["age", "occupation_type", "tobacco", "consent",
          "monthly_income_bdt", "monthly_family_cost_bdt", "num_dependents", "children_ages", "loans_bdt",
          "existing_cover_bdt",
          "purpose_main", "purpose_second", "education_cost_bdt", "years_to_education", "monthly_budget_bdt",
          "preferred_term_yrs", "wants_health", "ongoing_condition",
          "islamic_pref", "payment_mode_pref"]
STEP_FIELDS = {1: FIELDS[0:4], 2: FIELDS[4:10], 3: FIELDS[10:18], 4: FIELDS[18:20]}
STEP_OF = {f: s for s, fs in STEP_FIELDS.items() for f in fs}
MONEY = {"monthly_income_bdt": (True, F.MONEY_MAX), "monthly_family_cost_bdt": (True, F.MONEY_MAX),
         "monthly_budget_bdt": (True, F.MONEY_MAX), "loans_bdt": (False, F.LUMP_MAX),
         "existing_cover_bdt": (False, F.LUMP_MAX), "education_cost_bdt": (False, F.LUMP_MAX)}
FIELD_MSG = {
    "age": f"Please enter your age as a whole number from {F.AGE_MIN} to {F.AGE_MAX}.",
    "num_dependents": "Please enter a whole number from 0 to 15.",
    "children_ages": f"Please enter each child's age as a whole number from 0 to {F.CHILD_AGE_MAX}, separated by commas.",
    "years_to_education": f"Please enter a whole number of years from 0 to {F.CHILD_AGE_MAX}, or leave it empty.",
    "preferred_term_yrs": "Please enter a term from 1 to 40 years, or leave it empty.",
    "monthly_budget_bdt": "Please enter a monthly amount above 0.",
    "consent": "Please tick the box to continue.",
    "purpose_main": "Please choose your main goal.",
}


# ============================================================================ parsing + validation
def _e(x: Any) -> str:
    return html.escape(str(x), quote=True)


def parse_money(text: Any, field: str) -> tuple[float | None, str | None]:
    """'150000', '1,50,000', '150,000', 'BDT 1,50,000', Bangla digits -> float. Rejects negatives and > max."""
    required, maximum = MONEY[field]
    t = str(text or "").translate(BN_DIGITS).strip()
    t = re.sub(r"(?i)\b(?:bdt|tk|taka)\b\.?|৳", "", t).strip()
    if not t:
        return None, ("Please enter an amount (0 if none)." if required else None)
    if t.startswith("-"):
        return None, "Please enter an amount of 0 or more."
    if not re.fullmatch(r"\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?", t):
        return None, "Please enter a number in taka, for example 1,50,000."
    v = float(t.replace(",", ""))
    if v > maximum:
        return None, f"That is more than BDT {R.group_bdt(maximum)}. Please check the amount."
    return v, None


def fmt_money(v: float | None) -> str:
    if v is None:
        return ""
    return R.group_bdt(v) if float(v).is_integer() else f"{R.group_bdt(int(v))}.{str(round(v % 1, 2))[2:]}"


def parse_children(text: Any) -> tuple[list[int] | None, str | None]:
    t = str(text or "").translate(BN_DIGITS).strip()
    if not t:
        return [], None
    parts = [p for p in re.split(r"[,\s;]+", t) if p]
    if not all(re.fullmatch(r"\d{1,2}", p) for p in parts):
        return None, FIELD_MSG["children_ages"]
    return [int(p) for p in parts], None


def _int_or_none(v: Any) -> int | None | str:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        f = float(str(v).translate(BN_DIGITS).strip())
    except (TypeError, ValueError):
        return "bad"
    return int(f) if f.is_integer() else "bad"


def collect(step: int, raw: dict) -> tuple[dict, dict]:
    """Answers of steps 1..step -> (UserProfile kwargs, {field: plain-words error}). Later steps get neutral
    placeholders so UserProfile (extra='forbid') can check the cross-field rules of the steps done so far."""
    errs: dict[str, str] = {}
    kw: dict[str, Any] = {}
    fields = [f for s in range(1, step + 1) for f in STEP_FIELDS[s]]
    for f in fields:
        v = raw.get(f)
        if f in MONEY:
            val, err = parse_money(v, f)
            if err:
                errs[f] = err
            kw[f] = val
        elif f in ("age", "num_dependents", "years_to_education", "preferred_term_yrs"):
            i = _int_or_none(v)
            if i == "bad":
                errs[f] = FIELD_MSG[f]
            elif i is None and f in ("age", "num_dependents"):
                errs[f] = "Please fill this in." if f == "age" else FIELD_MSG[f]
            kw[f] = None if i == "bad" else i
        elif f == "children_ages":
            val, err = parse_children(v)
            if err:
                errs[f] = err
            kw[f] = val or []
        elif f == "consent":
            if v is not True:
                errs[f] = FIELD_MSG["consent"]
            kw[f] = v is True
        elif f == "tobacco":
            kw[f] = {"yes": True, "no": False}.get(v)
        elif f == "wants_health":
            kw[f] = v == "yes"
        elif f in ("occupation_type", "payment_mode_pref", "ongoing_condition", "purpose_main", "purpose_second"):
            kw[f] = v or None
        elif f == "islamic_pref":
            kw[f] = v or "any"
    if step >= 3:
        if not kw.get("purpose_main"):
            errs["purpose_main"] = FIELD_MSG["purpose_main"]
        elif kw.get("purpose_second") == kw.get("purpose_main"):
            errs["purpose_second"] = "Pick a different second goal, or leave it empty."
    prof = {k: v for k, v in kw.items() if k not in ("purpose_main", "purpose_second")}
    prof["purposes"] = [p for p in (kw.get("purpose_main"), kw.get("purpose_second")) if p] or ["protection"]
    if step < 2:
        prof.update(monthly_income_bdt=0.0, monthly_family_cost_bdt=0.0, num_dependents=0, children_ages=[])
    if step < 3:
        inc = prof.get("monthly_income_bdt") or 0
        prof["monthly_budget_bdt"] = min(1.0, inc) if inc > 0 else 1.0
    prof = {k: v for k, v in prof.items() if v is not None or k in ("tobacco",)}
    neutral = {"age": 30, "monthly_income_bdt": 0.0, "monthly_family_cost_bdt": 0.0, "num_dependents": 15,
               "children_ages": [], "monthly_budget_bdt": 1.0, "consent": True}
    check = {**prof, **{k: v for k, v in neutral.items() if k in errs or k == "consent"}}
    for k in ("loans_bdt", "existing_cover_bdt", "education_cost_bdt", "years_to_education", "preferred_term_yrs"):
        if k in errs:
            check.pop(k, None)
    if check.get("monthly_income_bdt", 0) > 0 and "monthly_budget_bdt" in errs:
        check["monthly_budget_bdt"] = min(1.0, check["monthly_income_bdt"])
    try:
        F.UserProfile.model_validate(check)      # still checked when another field has an error
    except Exception as e:  # pydantic.ValidationError: translate, never show the raw message
        for d in getattr(e, "errors", lambda: [])():
            loc = d.get("loc") or ()
            field = loc[0] if loc else None
            msg = str(d.get("msg", ""))
            if field in ("purposes",):
                field = "purpose_main"
            if field is None:
                if "children_ages but num_dependents" in msg:
                    field, text = "children_ages", "You listed more children than dependents. Count your children as dependents too."
                elif "not plausible" in msg:
                    field, text = "children_ages", "A child's age does not fit your own age. Please check it."
                elif "monthly_budget_bdt is above" in msg:
                    field, text = "monthly_budget_bdt", "Your insurance budget is above your monthly income."
                else:
                    field, text = fields[0], "Please check your answers on this step."
            else:
                text = FIELD_MSG.get(field, "Please check this answer.")
            if STEP_OF.get(field, 99) <= step:
                errs.setdefault(field, text)
            elif field not in STEP_OF:
                errs.setdefault(fields[0], "Please check your answers on this step.")
    return prof, errs


# ============================================================================ HTML pieces
def header_html(engine: R.Engine | None = None) -> str:
    n_pol = len(engine.policy_ids) if engine else 20
    n_ins = len(engine.companies) if engine else 3
    stats = (f'<li style="--d:0"><strong class="ds-count-up">{n_pol}</strong><span>policies compared</span></li>'
             f'<li style="--d:1"><strong class="ds-count-up">{n_ins}</strong><span>insurers</span></li>'
             '<li style="--d:2"><strong>4</strong><span>short steps</span></li>'
             '<li style="--d:3"><strong>p.&nbsp;#</strong><span>brochure page behind every reason</span></li>')
    return ('<header class="ds-hero"><div class="ds-hero-glow" aria-hidden="true"></div>'
            '<nav class="ds-topbar"><div class="ds-wordmark" aria-label="DualSurance"><span class="ds-mark" '
            'aria-hidden="true">◆</span>Dual<span>Surance</span></div>'
            '<a class="ds-how-link" href="#how-it-works">How it works</a></nav>'
            '<div class="ds-hero-body"><p class="ds-eyebrow">Independent life-insurance comparison · Bangladesh</p>'
            '<h1 class="ds-hero-title">Find life insurance that fits your family in 2 minutes</h1>'
            '<p class="ds-hero-sub">Answer four short steps. We check every brochure\'s rules, rank the policies that '
            'fit, and show each insurer\'s record of paying claims.</p>'
            f'<ul class="ds-stats">{stats}</ul></div></header>')


def trust_html(engine: R.Engine) -> str:
    items = []
    for code in engine.companies:
        name = R.company_name(code)
        if code in engine.logos:
            items.append(f'<img class="ds-trust-logo" src="{_e(engine.logos[code])}" alt="{_e(name)}">')
        else:      # no logo file (NLI): a text wordmark, never a drawn or fetched logo
            items.append(f'<span class="ds-trust-word" role="img" aria-label="{_e(name)}">{_e(name)}</span>')
    n_pol, n_ins = len(engine.policy_ids), len(engine.companies)
    return (f'<section class="ds-trust" aria-label="Insurers compared"><div class="ds-trust-row">{"".join(items)}</div>'
            f'<p>Comparing {n_pol} policies from {n_ins} insurers. Not affiliated with any insurer.</p></section>')


def progress_bar(step: int) -> str:
    names = ["About you", "Family and money", "Goals and health", "Preferences"]
    cells = "".join(f'<li class="{"ds-on" if i + 1 == step else "ds-done" if i + 1 < step else ""}"'
                    f'{" aria-current=\"step\"" if i + 1 == step else ""}><span>{i + 1}</span> {_e(n)}</li>'
                    for i, n in enumerate(names))
    return (f'<nav class="ds-progress" aria-label="Questionnaire progress"><div class="ds-progress-track">'
            f'<div style="width:{step * 25}%"></div></div><ol>{cells}</ol>'
            f'<p class="ds-sr">Step {step} of 4: {_e(names[step - 1])}</p></nav>')


def progress_line(active: int, extra: str = "") -> str:
    parts = []
    for i, p in enumerate(PROGRESS):
        cls = "ds-on" if i == active else "ds-done" if i < active else ""
        parts.append(f'<span class="{cls}">{"✓ " if i < active else ""}{_e(p)}</span>')
    return (f'<div class="ds-status" role="status" aria-live="polite"><p class="ds-steps">'
            f'{" → ".join(parts)}</p>{extra}</div>')


def skeleton_cards(n: int) -> str:
    one = ('<div class="ds-card ds-skel" aria-hidden="true"><div class="ds-sk ds-sk-a"></div><div class="ds-sk"></div>'
           '<div class="ds-sk ds-sk-b"></div><div class="ds-sk"></div><div class="ds-sk ds-sk-b"></div></div>')
    return f'<div class="ds-cards" aria-busy="true">{one * max(1, n)}</div>'


def cards_html(result: dict) -> str:
    cards = "".join(p["card_html"] for p in result["picks"])
    n = len(result["picks"])
    note = ""
    if n < 3:
        note = (f'<p class="ds-muted">Only {n} {"policy matches" if n == 1 else "policies match"} your answers, so we '
                f'show {"it" if n == 1 else "them"}. We never pad the list.</p>')
    return f'<section aria-label="Recommended policies"><div class="ds-cards ds-n{n}">{cards}</div>{note}</section>'


def no_result_html(result: dict) -> str:
    nr = result["no_result"]
    reasons = "".join(f"<li>{_e(r['text'])}</li>" for r in nr["reasons"][:4])
    sugg = "".join(f"<li>{_e(s)}</li>" for s in nr["suggestions"])
    return ('<section class="ds-noresult" aria-label="No matching policy"><h3>No policy in our catalogue fits these '
            f'answers</h3><p>Why:</p><ul>{reasons}</ul><p>What you could do:</p><ul>{sugg}</ul></section>')


def how_html(result: dict, profile: dict) -> str:
    w = result["weights"]
    active = ["payment mode" if profile.get("payment_mode_pref") else None, "policy term",
              "cover size" if "protection" in profile.get("purposes", []) else None,
              "health cover" if profile.get("wants_health") else None, "budget",
              "Islamic plan" if profile.get("islamic_pref") == "yes" else None, "your goals"]
    soft = ", ".join(a for a in active if a)
    relaxed = ", ".join(r.replace("_", " ") for r in result["relaxed_rules"]) or "none"
    path = {"llm": "AI-written (Gemini)", "cache": "AI-written, reused from an identical earlier profile",
            "template": "rule-based template"}.get(result.get("hyde_path") or "", "not needed")
    rows = "".join(
        f"<tr><th scope='row'>{_e(p['name'])}</th><td>{p['S_sem']:.3f}</td>"
        f"<td>{'–' if p['S_lex'] is None else format(p['S_lex'], '.3f')}</td><td>{p['S_struct']:.3f}</td>"
        f"<td>{p['final']:.3f}</td></tr>" for p in result.get("picks", []))
    table = (f'<table class="ds-table ds-num"><caption>Per-signal scores</caption><thead><tr><th scope="col">Policy</th>'
             f'<th scope="col">Semantic</th><th scope="col">Lexical</th><th scope="col">Structured</th>'
             f'<th scope="col">Final</th></tr></thead><tbody>{rows}</tbody></table>') if rows else ""
    lex = "" if w["lexical_available"] else \
        "<li>Lexical signal unavailable: ranking used the semantic and structured signals only.</li>"
    swaps = "".join(f"<li>Variety rule: {_e(s['in'])} replaced {_e(s['out'])}, so the three picks are not all from "
                    f"one insurer.</li>" for s in result.get("swaps", []))
    spec = {"hit": "prepared while you answered step 4", "miss": "recomputed at submit", "none": "computed at submit"}
    t = result.get("timing_ms", {}).get("total")
    return ('<div class="ds-how"><ul>'
            f"<li>{result['eligible_count']} policies passed every eligibility rule; {result['unverified_count']} more "
            f"may fit but a required detail is missing in the brochure (verify with the insurer).</li>"
            f"<li>Eligibility rules (never relaxed): entry age, maturity age, verified data, still sold, child plans "
            f"need a child.</li><li>Preferences checked: {_e(soft)}.</li><li>Preferences relaxed to find enough "
            f"policies: {_e(relaxed)}.</li><li>Your ideal-policy description: {_e(path)}"
            f"{' (' + _e(result.get('hyde_reason')[:120]) + ')' if result.get('hyde_path') == 'template' and result.get('hyde_reason') else ''}"
            f".</li><li>Weights: semantic {w['alpha']:.2f}, lexical {w['beta']:.2f}, structured {w['struct']:.2f}"
            f"{'; unverified policies get −0.05' if result.get('picks') else ''}.</li>{lex}{swaps}"
            f"{claim_line(result)}"
            f"<li>Answer {_e(spec.get(result.get('speculative'), 'computed at submit'))}; response time "
            f"{'%.1f s' % (t / 1000) if t is not None else 'n/a'}.</li></ul>{table}</div>")


def claim_line(result: dict) -> str:
    cbs = [p["claim_badge"] for p in result.get("picks", []) if p["claim_badge"].get("available")]
    if not cbs:
        return ""
    return (f"<li>Claim records come from {_e(cbs[0]['source'])} (as of {_e(cbs[0]['as_of'])}). They are shown on "
            f"each card but do not change the ranking.</li>")


def _cell(c: dict) -> str:
    if not c or c.get("text") is None:
        return "<td>Not stated</td>"
    t = " ".join(str(c["text"]).split())
    src = ' <span class="ds-src">(source: insurer website)</span>' if c.get("website") else ""
    if len(t) > 110:
        return (f'<td><span>{_e(R._clip(t, 110))}</span><details><summary>more</summary><p>{_e(t)}</p></details>'
                f'{src}</td>')
    return f"<td>{_e(t)}{src}</td>"


def compare_html(result: dict) -> str:
    picks = result.get("picks", [])
    if not picks:
        return ""
    rows = [("Entry age", "entry_age"), ("Term", "term"), ("Payment modes", "payment_modes"),
            ("Death benefit", "death_benefit"), ("Maturity benefit", "maturity_benefit"),
            ("Health cover", "health_cover"), ("Education benefit", "education_benefit"),
            ("Key exclusion", "key_exclusion")]
    head = "".join(f'<th scope="col">{_e(p["name"])}<br><span class="ds-muted">{_e(p["company"])}</span></th>'
                   for p in picks)
    body = "".join(f'<tr><th scope="row">{_e(lbl)}</th>{"".join(_cell(p["compare"][k]) for p in picks)}</tr>'
                   for lbl, k in rows)
    claims = "".join(
        f"<td><strong class='ds-c-txt-{_e(p['claim_badge']['level'])}'>{p['claim_badge']['pct']:.1f}%</strong> "
        f"of claim money paid ({_e(p['claim_badge']['year'])}) <span class='ds-src'>{_e(p['claim_badge']['label'])}</span></td>"
        if p["claim_badge"].get("available") else "<td>Not available</td>" for p in picks)
    body += f'<tr><th scope="row">Claims paid by the insurer</th>{claims}</tr>'
    return (f'<div class="ds-compare-wrap"><table class="ds-table ds-compare"><thead><tr><th scope="col">'
            f'<span class="ds-sr">Feature</span></th>{head}</tr></thead><tbody>{body}</tbody></table></div>')


def footer_html(engine: R.Engine) -> str:
    asof = engine.data_as_of
    try:
        import datetime as _dt
        asof_txt = _dt.date.fromisoformat(asof).strftime("%-d %B %Y") if asof else "not recorded"
    except ValueError:
        asof_txt = asof
    return ('<section id="how-it-works" class="ds-howitworks"><h2>How it works</h2><ol>'
            '<li>Your answers are checked against each brochure\'s eligibility rules (age, term, child plans).</li>'
            '<li>We describe the policy that would suit you and compare it with summaries of every eligible policy.</li>'
            '<li>Up to three policies are shown, each with reasons that cite a brochure page.</li></ol></section>'
            '<footer class="ds-footer"><p>Educational comparison only, not financial advice, not a quote or underwriting '
            'decision. No name or contact details are stored.</p>'
            f'<p>Data as of {_e(asof_txt)}.</p></footer>')


def error_html(ref: str) -> str:
    return ('<div class="ds-error" role="alert"><p>Sorry, something went wrong while preparing your results. Please try '
            f'again in a moment.</p><p>Reference: <code>{_e(ref)}</code></p></div>')


CSS = f"""
:root, .gradio-container {{ --ds-navy:{NAVY}; --ds-navy-2:#173B5E; --ds-teal:{TEAL_UI}; --ds-teal-text:{TEAL_TEXT};
  --ds-gold:#C8A24A; --ds-bg:{BG}; --ds-line:#E3E1DC; --ds-ink:#1B2430; --ds-muted:#4A5563;
  --ds-ok:#1E7B4F; --ds-warn:#8A5A00; --ds-bad:#A4161A; --ds-ease:cubic-bezier(.2,.7,.2,1); }}
.gradio-container {{ background:{BG} !important; font-family:{FONT_STACK} !important; font-size:16px; color:var(--ds-ink);
  max-width:1180px !important; margin:0 auto !important; }}
.gradio-container h1, .gradio-container h2 {{ font-size:28px; color:{NAVY}; letter-spacing:-.3px; }}
.ds-num, .ds-card, .ds-table, .ds-status, .ds-stats {{ font-variant-numeric: tabular-nums; }}
.ds-sr {{ position:absolute; width:1px; height:1px; overflow:hidden; clip:rect(0 0 0 0); white-space:nowrap; }}

/* ---------- hero */
.ds-hero {{ position:relative; overflow:hidden; border-radius:16px; color:#fff; padding:18px 28px 26px;
  background:linear-gradient(135deg, {NAVY} 0%, #173B5E 55%, #0D4F5A 100%); box-shadow:0 10px 30px rgba(15,42,68,.18); }}
.ds-hero-glow {{ position:absolute; inset:-40%; background:
  radial-gradient(circle at 20% 30%, rgba(14,159,142,.35), transparent 40%),
  radial-gradient(circle at 80% 70%, rgba(200,162,74,.22), transparent 38%);
  animation:dsdrift 18s ease-in-out infinite alternate; pointer-events:none; }}
@keyframes dsdrift {{ from {{ transform:translate(-3%, -2%) rotate(0deg); }} to {{ transform:translate(3%, 2%) rotate(8deg); }} }}
.ds-topbar {{ position:relative; display:flex; justify-content:space-between; align-items:center; }}
.ds-wordmark {{ font-size:24px; font-weight:700; letter-spacing:-.4px; color:#fff !important; }}
.ds-wordmark span {{ color:#7FE0D4; }} .ds-wordmark .ds-mark {{ color:var(--ds-gold); margin-right:6px; font-size:18px; }}
.ds-how-link {{ color:#fff !important; font-size:15px; text-decoration:none; border:1px solid rgba(255,255,255,.5);
  padding:6px 12px; border-radius:999px; transition:background .2s; }}
.ds-how-link:hover {{ background:rgba(255,255,255,.12); }}
.ds-hero-body {{ position:relative; max-width:760px; padding-top:18px; animation:dsrise .6s var(--ds-ease) both; }}
.ds-eyebrow {{ color:#BFEDE6 !important; font-size:13px; letter-spacing:.8px; text-transform:uppercase; margin:0; }}
.gradio-container .ds-hero-title {{ color:#fff !important; font-size:34px; line-height:1.15; margin:8px 0 8px; }}
.ds-hero-sub {{ color:#E6EEF5 !important; font-size:17px; margin:0 0 16px; }}
.ds-stats {{ list-style:none; display:flex; flex-wrap:wrap; gap:10px; padding:0; margin:0; }}
.ds-stats li {{ background:rgba(255,255,255,.09); border:1px solid rgba(255,255,255,.18); border-radius:12px;
  padding:8px 14px; min-width:120px; animation:dsrise .6s var(--ds-ease) both; animation-delay:calc(var(--d) * 90ms + 200ms); }}
.ds-stats strong {{ display:block; font-size:22px; color:#fff; }} .ds-stats span {{ font-size:13px; color:#D6E2EC; }}

/* ---------- trust strip */
.ds-trust {{ text-align:center; padding:14px 0 4px; }}
.ds-trust-row {{ display:flex; justify-content:center; align-items:center; gap:34px; flex-wrap:wrap; }}
.ds-trust-logo {{ height:38px; max-width:160px; object-fit:contain; filter:grayscale(1); opacity:.8;
  transition:filter .25s, opacity .25s, transform .25s var(--ds-ease); }}
.ds-trust-logo:hover {{ filter:none; opacity:1; transform:translateY(-2px); }}
.ds-trust-word {{ font-weight:700; color:#555; letter-spacing:.3px; font-size:15px; text-transform:uppercase; }}
.ds-trust p {{ color:var(--ds-muted); font-size:14px; margin:8px 0 0; }}

/* ---------- wizard */
.ds-progress ol {{ display:flex; gap:6px; list-style:none; padding:0; margin:10px 0 0; flex-wrap:wrap; }}
.ds-progress li {{ flex:1; min-width:120px; font-size:14px; color:var(--ds-muted); }}
.ds-progress li span {{ display:inline-block; width:26px; height:26px; border-radius:50%; border:1px solid #9AA3AE;
  text-align:center; line-height:24px; margin-right:6px; background:#fff; transition:all .25s var(--ds-ease); }}
.ds-progress li.ds-on {{ color:{NAVY}; font-weight:600; }}
.ds-progress li.ds-on span {{ border:2px solid {TEAL_UI}; box-shadow:0 0 0 4px rgba(14,159,142,.15); }}
.ds-progress li.ds-done span {{ background:{TEAL_TEXT}; color:#fff; border-color:{TEAL_TEXT}; animation:dspop .3s var(--ds-ease); }}
.ds-progress-track {{ height:6px; background:var(--ds-line); border-radius:3px; overflow:hidden; }}
.ds-progress-track div {{ height:100%; background:linear-gradient(90deg, {TEAL_TEXT}, {TEAL_UI}); transition:width .4s var(--ds-ease); }}
.ds-step {{ animation:dsstep .35s var(--ds-ease) both; }}
.ds-step .block {{ transition:box-shadow .2s, border-color .2s; }}
.ds-step .block:focus-within {{ border-color:{TEAL_UI} !important; box-shadow:0 0 0 3px rgba(14,159,142,.12); }}
@keyframes dsstep {{ from {{ opacity:0; transform:translateX(14px); }} to {{ opacity:1; transform:none; }} }}
@keyframes dsrise {{ from {{ opacity:0; transform:translateY(14px); }} to {{ opacity:1; transform:none; }} }}
@keyframes dspop {{ 0% {{ transform:scale(.6); }} 70% {{ transform:scale(1.15); }} 100% {{ transform:scale(1); }} }}
.ds-err p {{ color:var(--ds-bad); font-size:14px; margin:2px 0 8px; animation:dsrise .2s ease both; }}
.ds-err p::before {{ content:"⚠ "; }}
.ds-reminder {{ font-size:14px; color:var(--ds-muted); }}
.gradio-container button.primary, .gradio-container .ds-primary {{ background:{TEAL_TEXT} !important; color:#fff !important;
  border-color:{TEAL_TEXT} !important; transition:transform .15s, box-shadow .2s, background .2s !important; }}
.gradio-container button.primary:hover {{ background:#09695F !important; transform:translateY(-1px);
  box-shadow:0 6px 16px rgba(11,127,114,.28); }}

/* ---------- status + results */
.ds-status {{ background:#fff; border:1px solid var(--ds-line); border-radius:12px; padding:12px 16px; animation:dsrise .3s ease both; }}
.ds-steps span {{ color:var(--ds-muted); }} .ds-steps .ds-on {{ color:{NAVY}; font-weight:600; }}
.ds-steps .ds-on::after {{ content:""; display:inline-block; width:8px; height:8px; margin-left:6px; border-radius:50%;
  background:{TEAL_UI}; animation:dspulse 1s infinite; vertical-align:middle; }}
.ds-steps .ds-done {{ color:{TEAL_TEXT}; }}
.ds-count {{ font-size:18px; color:{NAVY}; font-weight:600; margin:6px 0 0; }}
.ds-cards {{ display:grid; grid-template-columns:1.12fr 1fr 1fr; gap:18px; align-items:start; }}
.ds-cards.ds-n1 {{ grid-template-columns:minmax(0, 560px); }} .ds-cards.ds-n2 {{ grid-template-columns:1.1fr 1fr; }}
.ds-card {{ position:relative; background:#fff; border:1px solid var(--ds-line); border-radius:14px; padding:18px;
  color:var(--ds-ink); box-shadow:0 1px 2px rgba(15,42,68,.04); transition:transform .2s var(--ds-ease), box-shadow .2s;
  animation:dsrise .55s var(--ds-ease) both; }}
.ds-cards .ds-card:nth-child(2) {{ animation-delay:.12s; }} .ds-cards .ds-card:nth-child(3) {{ animation-delay:.24s; }}
.ds-card:hover {{ transform:translateY(-3px); box-shadow:0 12px 28px rgba(15,42,68,.12); }}
.ds-card.ds-rank1 {{ border:2px solid {TEAL_UI}; box-shadow:0 6px 22px rgba(14,159,142,.16); }}
.ds-card.ds-rank1::before {{ content:""; position:absolute; inset:0 0 auto 0; height:5px; border-radius:12px 12px 0 0;
  background:linear-gradient(90deg, {TEAL_UI}, var(--ds-gold)); }}
.ds-card h3.ds-name {{ font-size:20px; margin:10px 0 2px; color:{NAVY}; }}
.ds-card h4 {{ font-size:13px; text-transform:uppercase; letter-spacing:.5px; color:{NAVY}; margin:14px 0 4px; }}
.ds-card ul {{ margin:0; padding-left:18px; }} .ds-card li {{ margin:3px 0; }}
.ds-reasons li::marker {{ content:"✓  "; color:{TEAL_TEXT}; font-weight:700; }}
.ds-card-top {{ display:flex; justify-content:space-between; align-items:center; min-height:34px; }}
.ds-logo {{ height:32px; max-width:150px; object-fit:contain; }} .ds-logo-text {{ font-weight:700; color:#555; }}
.ds-rank {{ font-size:12px; font-weight:700; color:{NAVY}; background:#F3EAD3; border:1px solid var(--ds-gold);
  border-radius:999px; padding:2px 10px; }}
.ds-card:not(.ds-rank1) .ds-rank {{ background:#EEF1F6; border-color:#CBD3DF; }}
.ds-company, .ds-type {{ margin:0; color:var(--ds-muted); }}
.ds-badges {{ display:flex; flex-wrap:wrap; gap:6px; margin:8px 0; }}
.ds-badge {{ font-size:13px; border-radius:999px; padding:2px 10px; background:#EEF1F6; color:{NAVY}; border:1px solid #CBD3DF; }}
.ds-b-islamic {{ background:#E6F4F1; color:#0B5F56; border-color:#9FD3CA; }}
.ds-b-verify {{ background:#FFF4E5; color:#7A4100; border-color:#F0C27A; }}
.ds-b-risk {{ background:#FDECEC; color:var(--ds-bad); border-color:#F3B5B0; font-weight:600; }}
.ds-b-risk::before {{ content:"⚠ "; }}
.ds-note {{ font-size:13px; color:#7A4100; margin:0 0 6px; }}
.ds-strength-label {{ font-size:14px; }} .ds-muted {{ color:var(--ds-muted); font-size:13px; }}
.ds-bar, .ds-meter {{ position:relative; height:9px; background:var(--ds-line); border-radius:5px; overflow:visible; margin-top:5px; }}
.ds-bar span, .ds-meter span {{ display:block; height:100%; border-radius:5px; transform-origin:left;
  animation:dsgrow .9s var(--ds-ease) both .25s; }}
.ds-bar span {{ background:linear-gradient(90deg, {TEAL_TEXT}, {TEAL_UI}); }}
@keyframes dsgrow {{ from {{ transform:scaleX(0); }} to {{ transform:scaleX(1); }} }}
.ds-pg {{ color:var(--ds-muted); font-size:13px; }} .ds-claim {{ font-size:14px; color:var(--ds-muted); }}
.ds-claimbox {{ margin-top:12px; padding:10px 12px; border-radius:10px; border:1px solid var(--ds-line); background:#FAFAF8; }}
.ds-claim-head {{ display:flex; justify-content:space-between; align-items:baseline; font-size:14px; }}
.ds-claim-head strong {{ font-size:20px; }}
.ds-meter-ind {{ position:absolute; top:-4px; width:2px; height:17px; background:{NAVY}; border-radius:1px; }}
.ds-claim-label {{ font-size:13px; margin:6px 0 0; }}
.ds-c-strong strong, .ds-c-txt-strong {{ color:var(--ds-ok); }} .ds-c-strong .ds-meter span {{ background:#2E9B66; }}
.ds-c-fair strong, .ds-c-txt-fair {{ color:{NAVY}; }} .ds-c-fair .ds-meter span {{ background:#5B8DB8; }}
.ds-c-weak strong, .ds-c-txt-weak {{ color:var(--ds-warn); }} .ds-c-weak .ds-meter span {{ background:#E0A030; }}
.ds-c-weak {{ background:#FFF8EC; border-color:#F0C27A; }}
.ds-c-poor strong, .ds-c-txt-poor {{ color:var(--ds-bad); }} .ds-c-poor .ds-meter span {{ background:#D64545; }}
.ds-c-poor {{ background:#FDF1F0; border-color:#F3B5B0; }}
.ds-c-poor .ds-claim-label, .ds-c-weak .ds-claim-label {{ font-weight:600; }}
.ds-actions {{ display:flex; gap:8px; flex-wrap:wrap; margin-top:14px; }}
.ds-btn {{ display:inline-block; padding:8px 14px; border-radius:8px; background:{TEAL_TEXT}; color:#fff !important;
  text-decoration:none !important; font-weight:600; font-size:15px; transition:transform .15s, box-shadow .2s, background .2s; }}
.ds-btn:hover {{ background:#09695F; transform:translateY(-1px); box-shadow:0 6px 14px rgba(11,127,114,.25); }}
.ds-actions .ds-btn + .ds-btn:not(.ds-btn-off) {{ background:#fff; color:{TEAL_TEXT} !important; border:1.5px solid {TEAL_TEXT}; }}
.ds-actions .ds-btn + .ds-btn:not(.ds-btn-off):hover {{ background:#EAF6F4; }}
.ds-btn-off {{ background:#ECEBE7; color:#4A4A4A !important; font-weight:500; cursor:not-allowed; }}
.ds-btn-off:hover {{ background:#ECEBE7; transform:none; box-shadow:none; }}
.ds-table {{ border-collapse:collapse; width:100%; background:#fff; font-size:14px; }}
.ds-table th, .ds-table td {{ border:1px solid var(--ds-line); padding:7px 9px; text-align:left; vertical-align:top; }}
.ds-table thead th {{ background:#F3F5F8; color:{NAVY}; }}
.ds-table tbody tr:nth-child(even) {{ background:#FBFBFA; }}
.ds-table caption {{ text-align:left; font-weight:600; color:{NAVY}; padding:6px 0; }}
.ds-compare-wrap {{ overflow-x:auto; }} .ds-compare td {{ min-width:180px; }}
.ds-src {{ font-size:12px; color:var(--ds-muted); margin:4px 0 0; }}
.ds-compare details summary {{ color:{TEAL_TEXT}; cursor:pointer; text-decoration:underline; }}
.ds-noresult {{ background:#fff; border:1px solid var(--ds-line); border-left:5px solid #E0A030; border-radius:12px;
  padding:16px 20px; animation:dsrise .4s var(--ds-ease) both; }}
.ds-noresult h3 {{ color:{NAVY}; margin-top:0; }}
.ds-error {{ background:#FFF1F0; border:1px solid #F3B5B0; border-radius:12px; padding:12px 16px; color:#5C0F0C; }}
.ds-howitworks {{ background:#fff; border:1px solid var(--ds-line); border-radius:14px; padding:10px 22px; }}
.ds-howitworks h2 {{ font-size:22px; }}
.ds-footer {{ color:var(--ds-muted); font-size:14px; text-align:center; padding:12px 0 26px; }}
.ds-skel .ds-sk {{ height:14px; border-radius:6px; margin:10px 0;
  background:linear-gradient(90deg, #ECEBE7 0%, #F7F6F3 50%, #ECEBE7 100%); background-size:200% 100%;
  animation:dsshimmer 1.3s linear infinite; }}
.ds-skel .ds-sk-a {{ height:24px; width:60%; }} .ds-skel .ds-sk-b {{ width:80%; }}
@keyframes dsshimmer {{ from {{ background-position:200% 0; }} to {{ background-position:-200% 0; }} }}
@keyframes dspulse {{ 0%,100% {{ opacity:1; }} 50% {{ opacity:.35; }} }}
.gradio-container a {{ color:{TEAL_TEXT}; }}
.gradio-container *:focus-visible {{ outline:3px solid {TEAL_UI} !important; outline-offset:2px; }}
@media (max-width: 640px) {{
  .ds-cards, .ds-cards.ds-n2 {{ grid-template-columns:1fr; }}
  .ds-hero {{ padding:14px 16px 20px; }} .gradio-container .ds-hero-title {{ font-size:26px; }}
  .gradio-container h1, .gradio-container h2 {{ font-size:24px; }} .ds-stats li {{ min-width:calc(50% - 6px); }}
}}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{ animation:none !important; transition:none !important; }}
}}
"""
HEAD = ('<link rel="preconnect" href="https://fonts.googleapis.com">'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&'
        'family=Noto+Sans+Bengali:wght@400;600&display=swap">')


def theme():
    return gr.themes.Base(primary_hue="teal", neutral_hue="stone",
                          font=["Inter", "Noto Sans Bengali", "system-ui", "sans-serif"]).set(
        body_background_fill=BG, block_background_fill="#FFFFFF", block_radius="12px", block_border_width="1px",
        block_border_color="#E3E1DC", input_radius="8px", button_large_radius="8px",
        button_primary_background_fill=TEAL_TEXT, button_primary_background_fill_hover="#09695F",
        button_primary_text_color="#FFFFFF", button_secondary_background_fill="#FFFFFF",
        button_secondary_text_color=NAVY, button_secondary_border_color="#9AA3AE", body_text_color="#1B2430",
        block_title_text_color=NAVY, color_accent=TEAL_UI, border_color_accent=TEAL_UI, link_text_color=TEAL_TEXT,
        checkbox_background_color_selected=TEAL_TEXT, loader_color=TEAL_UI, slider_color=TEAL_UI)


# ============================================================================ the app
def build_app(engine: R.Engine | None = None) -> gr.Blocks:
    engine = engine or R.get_engine()
    blocks_kw = {"title": "DualSurance: find life insurance that fits"}
    if "css" not in inspect.signature(gr.Blocks.launch).parameters:     # Gradio < 6: styling goes to Blocks
        blocks_kw.update(css=CSS, theme=theme(), head=HEAD)
    q01 = next(q["question"] for q in F.QUESTIONNAIRE if q["field"] == "consent")
    comp: dict[str, Any] = {}
    err: dict[str, Any] = {}

    def field(name: str, c):
        comp[name] = c
        err[name] = gr.HTML("", visible=False, elem_classes=["ds-err"])
        return c

    with gr.Blocks(**blocks_kw) as demo:
        gr.HTML(header_html(engine))
        gr.HTML(trust_html(engine))
        step_state = gr.State(1)
        job_state = gr.State(None)
        visitor_state = gr.State(lambda: uuid.uuid4().hex)   # per-browser key for speculative jobs
        progress = gr.HTML(progress_bar(1))
        with gr.Column(visible=True, elem_classes=["ds-step"]) as s1:
            gr.Markdown("## Step 1 · About you")
            field("age", gr.Number(label="Your age (completed years)", precision=0, info=WHY["age"]))
            field("occupation_type", gr.Dropdown(OCCUPATION_LABELS, value=None, label="What best describes your work?",
                                                 info=WHY["occupation_type"]))
            field("tobacco", gr.Radio([("No", "no"), ("Yes", "yes"), ("Prefer not to say", "skip")], value=None,
                                      label="Do you smoke or use tobacco (including jorda or gul)?", info=WHY["tobacco"]))
            field("consent", gr.Checkbox(value=False, label=q01, info=WHY["consent"]))
            with gr.Row():
                next1 = gr.Button("Next", variant="primary")
        with gr.Column(visible=False, elem_classes=["ds-step"]) as s2:
            gr.Markdown("## Step 2 · Family and money")
            field("monthly_income_bdt", gr.Textbox(label="Monthly take-home income (BDT)", placeholder="e.g. 50,000",
                                                   info=WHY["monthly_income_bdt"]))
            field("monthly_family_cost_bdt", gr.Textbox(label="Household spending in a typical month (BDT)",
                                                        placeholder="e.g. 30,000", info=WHY["monthly_family_cost_bdt"]))
            field("num_dependents", gr.Number(value=0, precision=0, label="How many people depend on your income?",
                                              info=WHY["num_dependents"]))
            field("children_ages", gr.Textbox(label="Ages of your children (leave empty if none)",
                                              placeholder="e.g. 5, 9", info=WHY["children_ages"]))
            field("loans_bdt", gr.Textbox(label="Outstanding loans (BDT, optional)", placeholder="e.g. 3,00,000",
                                          info=WHY["loans_bdt"]))
            field("existing_cover_bdt", gr.Textbox(label="Life cover you already have (BDT, optional)",
                                                   placeholder="e.g. 5,00,000", info=WHY["existing_cover_bdt"]))
            with gr.Row():
                back2 = gr.Button("Back")
                next2 = gr.Button("Next", variant="primary")
        with gr.Column(visible=False, elem_classes=["ds-step"]) as s3:
            gr.Markdown("## Step 3 · Goals and health")
            field("purpose_main", gr.Dropdown(PURPOSE_LABELS, value=None, label="Your main goal",
                                              info=WHY["purpose_main"]))
            field("purpose_second", gr.Dropdown([("No second goal", "")] + PURPOSE_LABELS, value="",
                                                label="A second goal (optional)", info=WHY["purpose_second"]))
            field("education_cost_bdt", gr.Textbox(label="Expected cost of your children's higher education "
                                                         "(BDT, today's money, optional)",
                                                   placeholder="e.g. 15,00,000", info=WHY["education_cost_bdt"]))
            field("years_to_education", gr.Textbox(label="Years until that money is needed (optional)",
                                                   placeholder="e.g. 13", info=WHY["years_to_education"]))
            field("monthly_budget_bdt", gr.Textbox(label="What can you pay for insurance each month? (BDT)",
                                                   placeholder="e.g. 3,000", info=WHY["monthly_budget_bdt"]))
            field("preferred_term_yrs", gr.Textbox(label="Policy term you want, in years (optional)",
                                                   placeholder="e.g. 15", info=WHY["preferred_term_yrs"]))
            field("wants_health", gr.Radio([("No", "no"), ("Yes", "yes")], value="no",
                                           label="Do you want health, critical-illness or hospital cover?",
                                           info=WHY["wants_health"]))
            field("ongoing_condition", gr.Radio([("No", "no"), ("Yes", "yes"), ("Prefer not to say", "prefer_not")],
                                                value=None, label="Do you have an ongoing medical condition?",
                                                info=WHY["ongoing_condition"]))
            with gr.Row():
                back3 = gr.Button("Back")
                next3 = gr.Button("Next", variant="primary")
        with gr.Column(visible=False, elem_classes=["ds-step"]) as s4:
            gr.Markdown("## Step 4 · Preferences")
            field("islamic_pref", gr.Radio([("No preference", "any"), ("Islamic (takaful) only", "yes"),
                                            ("Not needed", "no")], value="any",
                                           label="Do you want a Shariah-compliant (Islamic / takaful) plan?",
                                           info=WHY["islamic_pref"]))
            field("payment_mode_pref", gr.Dropdown(MODE_LABELS, value="", label="How would you prefer to pay?",
                                                   info=WHY["payment_mode_pref"]))
            gr.HTML('<p class="ds-reminder">You agreed on step 1: your answers are used only to filter policies, are '
                    'stored without your name or phone number, and this is not financial advice.</p>')
            with gr.Row():
                back4 = gr.Button("Back")
                submit = gr.Button("Show my matches", variant="primary")
        status = gr.HTML("", visible=False)
        results = gr.HTML("", visible=False)
        with gr.Accordion("How we chose", open=False, visible=False) as how_acc:
            how = gr.HTML("")
        with gr.Accordion("Compare these policies", open=False, visible=False) as cmp_acc:
            cmp = gr.HTML("")
        gr.HTML(footer_html(engine))

        inputs = [comp[f] for f in FIELDS]
        cols = [s1, s2, s3, s4]
        err_list = [err[f] for f in FIELDS]

        def err_updates(errs: dict, step: int) -> list:
            return [gr.update(value=f"<p>{_e(errs[f])}</p>", visible=True) if f in errs else
                    (gr.update(value="", visible=False) if STEP_OF[f] <= step else gr.update()) for f in FIELDS]

        def go(target: int):
            return [gr.update(visible=(i + 1 == target)) for i in range(4)] + [progress_bar(target), target]

        def make_next(step: int):
            def handler(*vals):
                raw = dict(zip(FIELDS, vals[:len(FIELDS)]))
                job, visitor = vals[len(FIELDS)], vals[len(FIELDS) + 1]
                try:
                    prof, errs = collect(step, raw)
                    if errs:
                        return go(step) + err_updates(errs, step) + [job]
                    if step == 3:          # consent was given on step 1: start the background job now
                        full, e4 = collect(4, raw)
                        if not e4:
                            job = engine.start_speculative(full, visitor=visitor)
                    return go(step + 1) + err_updates({}, step) + [job]
                except Exception as e:  # noqa: BLE001
                    R.log_app_error(None, f"next{step}", e)
                    return go(step) + err_updates({STEP_FIELDS[step][0]: "Something went wrong. Please try again."},
                                                  step) + [job]
            return handler

        nav_out = cols + [progress, step_state] + err_list + [job_state]
        for step, btn in ((1, next1), (2, next2), (3, next3)):
            btn.click(make_next(step), inputs + [job_state, visitor_state], nav_out, show_progress="hidden")
        for step, btn in ((2, back2), (3, back3), (4, back4)):
            btn.click(lambda s=step: go(s - 1), None, cols + [progress, step_state], show_progress="hidden")

        for f in MONEY:
            def fmt(v, f=f):
                val, e = parse_money(v, f)
                if e:
                    return gr.update(), gr.update(value=f"<p>{_e(e)}</p>", visible=True)
                return gr.update(value=fmt_money(val)), gr.update(value="", visible=False)
            comp[f].blur(fmt, comp[f], [comp[f], err[f]], show_progress="hidden")

        def restart(*vals):
            raw = dict(zip(FIELDS, vals[:len(FIELDS)]))
            job, visitor = vals[len(FIELDS)], vals[len(FIELDS) + 1]
            try:
                full, errs = collect(4, raw)
                if errs:
                    return job
                return engine.start_speculative(full, visitor=visitor, delay=R.SPEC_DEBOUNCE_S) or job
            except Exception as e:  # noqa: BLE001
                R.log_app_error(None, "speculative", e)
                return job
        for f in ("islamic_pref", "payment_mode_pref"):
            comp[f].change(restart, inputs + [job_state, visitor_state], job_state, show_progress="hidden")

        def run_submit(*vals):
            raw = dict(zip(FIELDS, vals[:len(FIELDS)]))
            job = vals[len(FIELDS)]
            hidden = gr.update(visible=False)
            prof, errs = collect(4, raw)
            if errs:
                first = min(STEP_OF[f] for f in errs)
                yield ([gr.update(value=progress_line(0, '<p class="ds-count">Some answers need a fix: go back to '
                                                         f'step {first}.</p>'), visible=True), hidden, hidden, hidden,
                        "", ""] + err_updates(errs, 4))
                return
            keep = [gr.update()] * len(FIELDS)
            sid = None
            try:
                yield [gr.update(value=progress_line(0), visible=True), gr.update(value="", visible=False),
                       hidden, hidden, "", ""] + err_updates({}, 4)
                pv = engine.preview(prof)
                n, m = pv["eligible"] + pv["unverified"], pv["unverified"]
                if pv["no_result"]:
                    result = engine.get_result(prof, job)
                    sid = result.get("session_id")
                    yield [gr.update(value=progress_line(3, '<p class="ds-count">0 policies match your eligibility.'
                                                            '</p>'), visible=True),
                           gr.update(value=no_result_html(result), visible=True), hidden, hidden, "", ""] + keep
                    return
                count = (f'<p class="ds-count">{n} {"policy matches" if n == 1 else "policies match"} your eligibility'
                         f'{f" ({m} need confirmation)" if m else ""}</p>')
                yield [gr.update(value=progress_line(1, count), visible=True),
                       gr.update(value=skeleton_cards(min(3, n)), visible=True), hidden, hidden, "", ""] + keep
                result = engine.get_result(prof, job)
                sid = result.get("session_id")
                yield [gr.update(value=progress_line(3, count), visible=True),
                       gr.update(value=cards_html(result), visible=True), gr.update(visible=True),
                       gr.update(visible=True), how_html(result, prof), compare_html(result)] + keep
            except Exception as e:  # noqa: BLE001 - visitors never see raw errors
                ref = R.log_app_error(sid, "submit", e)
                yield [gr.update(value=error_html(ref), visible=True), gr.update(value="", visible=False),
                       hidden, hidden, "", ""] + keep

        submit.click(run_submit, inputs + [job_state], [status, results, how_acc, cmp_acc, how, cmp] + err_list,
                     show_progress="hidden")
    demo.ds_engine = engine
    return demo


def launch(engine: R.Engine | None = None, *, share: bool = True, server_port: int | None = None,
           block: bool = False) -> str:
    """Build and launch in this process (the Engine loads once). Returns the public (or local) URL."""
    engine = engine or R.get_engine()
    demo = build_app(engine)
    demo.queue(default_concurrency_limit=CONCURRENCY)
    kw = dict(share=share, debug=False, show_error=False, allowed_paths=[str(C.POLICIES_DIR)],
              prevent_thread_lock=True, server_port=server_port, css=CSS, theme=theme(), head=HEAD, quiet=True,
              footer_links=[])
    params = inspect.signature(demo.launch).parameters
    demo.launch(**{k: v for k, v in kw.items() if k in params})
    url = getattr(demo, "share_url", None) or getattr(demo, "local_url", None)
    print(f"[phase5] DualSurance is live: {url}" + ("" if share else " (local only)"))
    print(f"[phase5] Gradio {gr.__version__}; brochure route {R.file_route()}; allowed_paths {C.POLICIES_DIR}")
    if share and not getattr(demo, "share_url", None):
        print("[phase5] WARNING: no public link was created (gradio.live unreachable?). The local URL above only "
              "works inside this runtime.")
    globals()["DEMO"] = demo
    if block:
        demo.block_thread()
    return url


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="run.py app")
    ap.add_argument("--no-share", action="store_true", help="local only (no gradio.live link)")
    ap.add_argument("--port", type=int, default=None)
    a = ap.parse_args(argv or [])
    launch(share=not a.no_share, server_port=a.port, block=True)
    return 0
