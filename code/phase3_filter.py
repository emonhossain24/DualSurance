"""DualSurance - Phase 3 - phase3_filter.py

SYMMETRIC NEED-PRODUCT FILTERING (SNPF)
Every questionnaire answer is turned into a NEED attribute that has a MIRROR attribute on the policy side
(bundle/dualsurance.db). Every rule compares one need attribute with its mirror, with the same three-valued
logic on both sides:
    pass     both sides known and compatible
    fail     both sides known and incompatible
    unknown  EITHER side not stated (policy NULL, or the user skipped / chose 'prefer_not'): never a silent fail
Two tiers:
    mandatory  contractual eligibility (entry age, maturity age, verified, active, child plan needs a child).
               One parameterized SQL query. Never relaxed.
    soft       preferences (payment mode, term, cover size, health, budget, Shariah, purpose). Relaxed one at a
               time, least important first, only while fewer than MIN_RESULTS policies are kept.
Semantic symmetry: need_document(profile) writes the user's IDEAL policy in the same 11-heading format as the
Phase 2 policy summaries, so the BGE-M3 comparison is symmetric semantic search (same format, same length on
both sides) rather than a short query against long documents.

  python run.py phase3                       8 scenario tests + random fuzz + latency benchmark + HANDOFF 3
  python run.py phase3 --fuzz 500 --bench 50

Public API
  UserProfile, normalize(profile), load_db(), hard_filter(profile) -> FilterResult
  premium_estimate(variant_row, age, term, annual_budget=None)
  need_document(profile, normalized=None), semantic_scores(result, profile, embed=None), rank(result, semantic)
  save_session(profile, result) -> session_id, load_session(session_id)
  QUESTIONNAIRE, MANDATORY_RULES_TABLE, SOFT_RULES, design_tables()     (the design tables, as data)

FilterResult: eligible_ids / unverified_ids (disjoint, each sorted by fit_score desc), soft_flags, relaxed_rules,
decision_log (policy_id, variant_id, rule, value, result, reason), fit_scores, uncertainty, variants, best_variant,
premium_estimates, normalized (with need_breakdown, term_candidates, profile_flags), catalogue_version.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
import sqlite3
import statistics
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

import config as C
import handoff

PHASE3 = "phase3"
METHOD = "Symmetric Need-Product Filtering (SNPF)"
DB_PATH = C.BUNDLE_DIR / "dualsurance.db"
CATALOGUE_TXT = C.BUNDLE_DIR / "catalogue_version.txt"
VECTORS_NPY = C.BUNDLE_DIR / "policy_vectors.npy"
VECTOR_IDS_JSON = C.BUNDLE_DIR / "policy_ids.json"
MANIFEST_JSON = C.BUNDLE_DIR / "bundle_manifest.json"
TARGET_MS = 50.0
MIN_RESULTS = 3
LOG_FIELDS = ["policy_id", "variant_id", "rule", "value", "result", "reason"]
NOT_STATED = getattr(C, "SUMMARY_NOT_STATED", "Not stated in the reviewed source.")

# ============================================================================================ 1. constants
# Every number here has a source or a stated reason (see the notebook, section "Constants and sources").
AGE_MIN, AGE_MAX = 18, 75             # adult applicants; 75 > every max_entry_age so older users get a clear "none"
CHILD_AGE_MAX = 25
MONEY_MAX = 100_000_000               # BDT per month (10 crore): typo guard
LUMP_MAX = 10_000_000_000             # BDT lump sums
RETIREMENT_AGE_GOVT = 59              # public servants (Bangladesh)
RETIREMENT_AGE_OTHER = 60             # Bangladesh Labour Act workers
UNIVERSITY_ENTRY_AGE = 18             # after HSC
INDEPENDENCE_AGE = 23                 # 4-year bachelor finished ~22-23
CHILD_PLAN_MAX_CHILD_AGE = 17         # a child plan needs a beneficiary child under 18 (brochures: e.g. 6 m - 15 y)
TERM_MIN, TERM_MAX = 5, 30            # shortest / longest terms seen in local brochures
MATURITY_CAP = 70                     # suggested term never runs past age 70
SAVINGS_TERM = 10                     # medium-term savings horizon
HEALTH_TERM = 10
NO_DEPENDENT_PROTECTION_TERM = 10
DEFAULT_TERM = 15
REAL_DISCOUNT_RATE = 0.0              # Bangladesh Bank: real return on new deposits ~0 (deposit rate ~ inflation)
EMERGENCY_MONTHS = 6                  # final expenses + 6 months of household costs during the transition
INCOME_MULTIPLE_CHECK = 10            # "10 x annual income" rule of thumb: reported as a cross-check only
PREMIUM_INCOME_CAP = 0.10             # premium above 10% of income -> lapse-risk flag (underwriting guideline)
NEED_ROUND_TO = 10_000

PURPOSES = ("protection", "education", "savings", "retirement", "health")
PAYMENT_MODES = ("monthly", "quarterly", "half_yearly", "yearly", "single")
OCCUPATIONS = ("government", "private_salaried", "business", "self_employed", "professional", "daily_wage",
               "homemaker", "student", "retired", "other")

# ============================================================================================ 2. design tables (data)
QUESTIONNAIRE: list[dict] = [
    dict(qid="Q01", field="consent", required="yes", type="bool", allowed="must be true",
         question="I agree that my answers are used only to filter policies, are stored without my name or phone "
                  "number, and that this is not financial advice.",
         used_by="gate", mirror="-"),
    dict(qid="Q02", field="age", required="yes", type="int", allowed=f"{AGE_MIN}-{AGE_MAX}",
         question="How old are you (completed years)?",
         used_by="M3, M4, M5, term rule, rate lookup", mirror="min_entry_age, max_entry_age, max_maturity_age, rates.age"),
    dict(qid="Q03", field="monthly_income_bdt", required="yes", type="BDT", allowed="0 - 10 crore",
         question="What is your monthly take-home income (BDT)?",
         used_by="need formula (income cap), budget sanity, 10x cross-check", mirror="(affordability)"),
    dict(qid="Q04", field="monthly_family_cost_bdt", required="yes", type="BDT", allowed="0 - 10 crore",
         question="How much does your household spend in a typical month (BDT)?",
         used_by="need formula (income replacement, emergency fund)", mirror="min_sum_assured_bdt / max_sum_assured_bdt (via need)"),
    dict(qid="Q05", field="num_dependents", required="yes", type="int", allowed="0-15",
         question="How many people depend on your income (spouse, children, parents)?",
         used_by="need formula, term rule", mirror="death_benefit (via need)"),
    dict(qid="Q06", field="children_ages", required="yes (may be empty)", type="list[int]", allowed=f"each 0-{CHILD_AGE_MAX}; count <= Q05",
         question="Ages of your children (leave empty if none).",
         used_by="M6, term rule, need formula", mirror="policy_type (child plans), has_child_education"),
    dict(qid="Q07", field="monthly_budget_bdt", required="yes", type="BDT", allowed="> 0 and <= Q03 when Q03 > 0",
         question="How much can you comfortably pay for insurance each month (BDT)?",
         used_by="S5 budget, lapse-risk flag", mirror="rates.rate_per_1000_sa x min_sum_assured_bdt, min_annual_premium_bdt"),
    dict(qid="Q08", field="purposes", required="yes", type="1-2 of list", allowed="|".join(PURPOSES),
         question="What should this policy do for you? Pick 1 or 2, most important first.",
         used_by="S7 purpose, term rule, need document", mirror="policy_type, death_benefit, maturity_benefit, has_child_education, has_pension, health flags"),
    dict(qid="Q09", field="occupation_type", required="no", type="enum", allowed="|".join(OCCUPATIONS),
         question="What best describes your work?",
         used_by="term rule (retirement age 59 for government, else 60)", mirror="-"),
    dict(qid="Q10", field="tobacco", required="no", type="bool", allowed="true|false|skip",
         question="Do you smoke or use tobacco (including jorda or gul)?",
         used_by="profile flag (real premium likely higher)", mirror="- (not in the brochures)"),
    dict(qid="Q11", field="loans_bdt", required="no", type="BDT", allowed="0 - 1,000 crore",
         question="Total outstanding loans (BDT)?", used_by="need formula", mirror="(via need)"),
    dict(qid="Q12", field="existing_cover_bdt", required="no", type="BDT", allowed="0 - 1,000 crore",
         question="Total life cover you already have (sum assured, BDT)?", used_by="need formula", mirror="(via need)"),
    dict(qid="Q13", field="education_cost_bdt", required="no", type="BDT", allowed="0 - 1,000 crore",
         question="Expected total cost of your children's higher education, in today's taka?",
         used_by="need formula", mirror="(via need)"),
    dict(qid="Q14", field="years_to_education", required="no", type="int", allowed=f"0-{CHILD_AGE_MAX}",
         question="In how many years will that education money be needed?", used_by="term rule",
         mirror="min_term_yrs, max_term_yrs"),
    dict(qid="Q15", field="preferred_term_yrs", required="no", type="int", allowed="1-40",
         question="Do you already know the policy term you want (years)?", used_by="term rule (overrides), S2",
         mirror="min_term_yrs, max_term_yrs, allowed_terms"),
    dict(qid="Q16", field="wants_health", required="no", type="bool", allowed="default false",
         question="Do you want health, critical-illness or hospital cover with this policy?", used_by="S4 health",
         mirror="has_health_cover, has_critical_illness, has_hospitalization, riders.covers"),
    dict(qid="Q17", field="ongoing_condition", required="no", type="enum", allowed="yes|no|prefer_not",
         question="Do you have an ongoing medical condition? (never used to exclude a policy)",
         used_by="info flags only", mirror="pre_existing_rule, medical_exam_required, waiting_period_months"),
    dict(qid="Q18", field="islamic_pref", required="no", type="enum", allowed="yes|no|any (default any)",
         question="Do you want a Shariah-compliant (Islamic / takaful) plan?", used_by="S6 islamic", mirror="is_islamic"),
    dict(qid="Q19", field="payment_mode_pref", required="no", type="enum", allowed="|".join(PAYMENT_MODES),
         question="How would you prefer to pay premiums?", used_by="S1 payment_mode", mirror="payment_modes"),
]

MANDATORY_RULES = ("verified", "active", "min_entry_age", "max_entry_age", "maturity_at_min_term",
                   "child_plan_needs_child")
MANDATORY_RULES_TABLE: list[dict] = [
    dict(id="M1", rule="verified", need_side="-", policy_side="verification_status",
         test="verification_status = 'verified'", null="fail (unverified rows are never shown)"),
    dict(id="M2", rule="active", need_side="-", policy_side="is_active",
         test="is_active <> 0", null="unknown"),
    dict(id="M3", rule="min_entry_age", need_side="age", policy_side="min_entry_age",
         test="age >= min_entry_age", null="unknown"),
    dict(id="M4", rule="max_entry_age", need_side="age", policy_side="max_entry_age",
         test="age <= max_entry_age", null="unknown"),
    dict(id="M5", rule="maturity_at_min_term", need_side="age", policy_side="max_maturity_age, min_term_yrs",
         test="age + min_term_yrs <= max_maturity_age", null="unknown (fail if even age + 1 exceeds it)"),
    dict(id="M6", rule="child_plan_needs_child", need_side="children_ages", policy_side="policy_type",
         test=f"child plan -> a child aged <= {CHILD_PLAN_MAX_CHILD_AGE}", null="n/a when not a child plan"),
]

# Mandatory SQL: one row per variant; r_<rule> = 'pass' | 'fail' | 'unknown' | 'n/a'. Parameters: :age,
# :n_children, :youngest_child (999 when there are no children). Never relaxed.
MANDATORY_SQL = f"""
SELECT p.variant_id, p.policy_id,
       p.verification_status, p.is_active, p.min_entry_age, p.max_entry_age, p.max_maturity_age, p.min_term_yrs,
       p.policy_type,
       CASE WHEN LOWER(TRIM(COALESCE(p.verification_status, ''))) = 'verified' THEN 'pass' ELSE 'fail' END
            AS r_verified,
       CASE WHEN p.is_active IS NULL THEN 'unknown' WHEN p.is_active = 0 THEN 'fail' ELSE 'pass' END
            AS r_active,
       CASE WHEN p.min_entry_age IS NULL THEN 'unknown' WHEN :age >= p.min_entry_age THEN 'pass' ELSE 'fail' END
            AS r_min_entry_age,
       CASE WHEN p.max_entry_age IS NULL THEN 'unknown' WHEN :age <= p.max_entry_age THEN 'pass' ELSE 'fail' END
            AS r_max_entry_age,
       CASE WHEN p.max_maturity_age IS NULL THEN 'unknown'
            WHEN :age + COALESCE(p.min_term_yrs, 1) > p.max_maturity_age THEN 'fail'
            WHEN p.min_term_yrs IS NULL THEN 'unknown'
            ELSE 'pass' END
            AS r_maturity_at_min_term,
       CASE WHEN LOWER(COALESCE(p.policy_type, '')) NOT LIKE '%child%' THEN 'n/a'
            WHEN :n_children > 0 AND :youngest_child <= {CHILD_PLAN_MAX_CHILD_AGE} THEN 'pass'
            ELSE 'fail' END
            AS r_child_plan_needs_child
FROM policies AS p
ORDER BY p.policy_id, p.variant_id
"""
MANDATORY_DESC = {r["rule"]: r["test"] for r in MANDATORY_RULES_TABLE}
MANDATORY_VALUE_COLS = {
    "verified": ("verification_status",), "active": ("is_active",), "min_entry_age": ("min_entry_age",),
    "max_entry_age": ("max_entry_age",), "maturity_at_min_term": ("max_maturity_age", "min_term_yrs"),
    "child_plan_needs_child": ("policy_type",),
}

# Soft rules in the fixed relaxation order (order 1 is relaxed first = least important). Weights sum to 1 and
# feed fit_score = sum(w * s) / sum(w over active rules), s = 1 pass, 0.5 unknown, 0 fail (relaxed).
SOFT_RULES: list[dict] = [
    dict(order=1, rule="payment_mode", weight=0.03, active_when="Q19 answered",
         need_side="payment_mode_pref", policy_side="payment_modes",
         passes="preferred mode offered", fails="mode not offered", unknown="payment_modes NULL",
         why="convenience only; mode can usually be changed at a premium due date"),
    dict(order=2, rule="term", weight=0.10, active_when="always",
         need_side="suggested_term (term rule)", policy_side="min_term_yrs, max_term_yrs, allowed_terms, max_maturity_age",
         passes="term inside the range and age + term <= max maturity", fails="outside range or matures too late",
         unknown="range not stated", why="a nearby term is usually acceptable"),
    dict(order=3, rule="cover_capacity", weight=0.07, active_when="protection chosen and need > 0",
         need_side="protection_need_bdt", policy_side="max_sum_assured_bdt",
         passes="max sum assured >= need", fails="max sum assured < need", unknown="max not stated",
         why="a smaller cover still helps; a second policy can close the gap"),
    dict(order=4, rule="health", weight=0.15, active_when="Q16 = yes",
         need_side="wants_health", policy_side="has_health_cover, has_critical_illness, has_hospitalization, riders",
         passes="any health benefit or health rider", fails="all three flags 0 and no health rider",
         unknown="flags NULL", why="health cover can also be bought as a separate health policy"),
    dict(order=5, rule="budget", weight=0.20, active_when="always",
         need_side="12 x monthly_budget_bdt", policy_side="rate table x min SA, else min_annual_premium_bdt",
         passes="estimated minimum annual premium <= annual budget", fails="estimate above budget",
         unknown="no rate row and no stated minimum", why="affordability drives lapse; relaxed late"),
    dict(order=6, rule="islamic", weight=0.15, active_when="Q18 = yes",
         need_side="islamic_pref", policy_side="is_islamic",
         passes="is_islamic = 1", fails="is_islamic = 0", unknown="is_islamic NULL",
         why="a values-based choice: relaxed only after budget"),
    dict(order=7, rule="purpose", weight=0.30, active_when="always",
         need_side="purposes (primary weighted 2:1)", policy_side="policy_type + benefit flags/text",
         passes="the policy serves a chosen purpose", fails="known type serves none",
         unknown="policy_type NULL", why="the core of the recommendation: relaxed last"),
]
SOFT_RULE_ORDER = tuple(r["rule"] for r in SOFT_RULES)
SOFT_WEIGHTS = {r["rule"]: r["weight"] for r in SOFT_RULES}
assert abs(sum(SOFT_WEIGHTS.values()) - 1.0) < 1e-9

# purpose -> (policy_type keywords, 0/1 flag columns, text columns): any hit = serves the purpose
PURPOSE_MATCH = {
    "protection": (("term", "protect", "whole_life", "endowment", "child"), (), ("death_benefit",)),
    "education": (("child", "education"), ("has_child_education",), ()),
    "savings": (("endowment", "saving", "money_back", "deposit", "dps", "child"), (),
                ("maturity_benefit", "survival_benefit_schedule")),
    "retirement": (("pension", "retire", "annuity"), ("has_pension",), ()),
    "health": (("health",), ("has_health_cover", "has_critical_illness", "has_hospitalization"), ()),
}
HEALTH_FLAGS = ("has_health_cover", "has_critical_illness", "has_hospitalization")
HEALTH_RIDER_RX = re.compile(r"health|hospital|critical|illness|medical|surgery|cancer", re.I)


def design_tables() -> dict[str, list[dict]]:
    """The design as data, for the notebook and the report."""
    return {"questionnaire": QUESTIONNAIRE, "mandatory": MANDATORY_RULES_TABLE, "soft": SOFT_RULES}


# ============================================================================================ 3. profile
class UserProfile(BaseModel):
    """Questionnaire answers. extra='forbid': a name, phone or email field is rejected, so it is never stored."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    age: int = Field(..., ge=AGE_MIN, le=AGE_MAX)
    monthly_income_bdt: float = Field(..., ge=0, le=MONEY_MAX)
    monthly_family_cost_bdt: float = Field(..., ge=0, le=MONEY_MAX)
    num_dependents: int = Field(..., ge=0, le=15)
    children_ages: list[int] = Field(..., max_length=15)
    monthly_budget_bdt: float = Field(..., gt=0, le=MONEY_MAX)
    purposes: list[Literal["protection", "education", "savings", "retirement", "health"]] = Field(
        ..., min_length=1, max_length=2)
    occupation_type: Literal["government", "private_salaried", "business", "self_employed", "professional",
                             "daily_wage", "homemaker", "student", "retired", "other"] | None = None
    tobacco: bool | None = None
    loans_bdt: float | None = Field(None, ge=0, le=LUMP_MAX)
    existing_cover_bdt: float | None = Field(None, ge=0, le=LUMP_MAX)
    education_cost_bdt: float | None = Field(None, ge=0, le=LUMP_MAX)
    years_to_education: int | None = Field(None, ge=0, le=CHILD_AGE_MAX)
    preferred_term_yrs: int | None = Field(None, ge=1, le=40)
    wants_health: bool = False
    ongoing_condition: Literal["yes", "no", "prefer_not"] | None = None
    islamic_pref: Literal["yes", "no", "any"] = "any"
    payment_mode_pref: Literal["monthly", "quarterly", "half_yearly", "yearly", "single"] | None = None
    consent: bool

    @field_validator("children_ages")
    @classmethod
    def _children(cls, v: list[int]) -> list[int]:
        bad = [a for a in v if not 0 <= a <= CHILD_AGE_MAX]
        if bad:
            raise ValueError(f"children_ages must be 0-{CHILD_AGE_MAX}, got {bad}")
        return sorted(v)

    @field_validator("purposes")
    @classmethod
    def _purposes(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("purposes must not repeat")
        return v

    @field_validator("payment_mode_pref", "occupation_type", mode="before")
    @classmethod
    def _enum_text(cls, v: Any) -> Any:
        return _norm_mode(v) if isinstance(v, str) else v

    @field_validator("consent")
    @classmethod
    def _consent(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("consent must be True")
        return v

    @model_validator(mode="after")
    def _cross(self) -> "UserProfile":
        if len(self.children_ages) > self.num_dependents:
            raise ValueError(f"{len(self.children_ages)} children_ages but num_dependents={self.num_dependents}")
        if self.children_ages and max(self.children_ages) > self.age - 14:
            raise ValueError("a child's age is not plausible for the applicant's age")
        if self.monthly_income_bdt > 0 and self.monthly_budget_bdt > self.monthly_income_bdt:
            raise ValueError("monthly_budget_bdt is above monthly_income_bdt")
        return self


# ============================================================================================ 4. term rule + need
def retirement_age(p: UserProfile) -> int:
    return RETIREMENT_AGE_GOVT if p.occupation_type == "government" else RETIREMENT_AGE_OTHER


def term_candidates(p: UserProfile) -> dict[str, int | None]:
    """Raw (unclamped) term in years for each purpose; None = the purpose gives no horizon for this user."""
    youngest = min(p.children_ages) if p.children_ages else None
    if youngest is not None:
        protection = INDEPENDENCE_AGE - youngest
    elif p.num_dependents > 0:
        protection = retirement_age(p) - p.age
    else:
        protection = NO_DEPENDENT_PROTECTION_TERM
    if p.years_to_education:
        education = p.years_to_education
    elif youngest is not None:
        education = UNIVERSITY_ENTRY_AGE - youngest
    else:
        education = None
    return {"protection": protection, "education": education, "savings": SAVINGS_TERM,
            "retirement": retirement_age(p) - p.age, "health": HEALTH_TERM}


def clamp_term(t: int, age: int) -> int:
    t = max(TERM_MIN, min(TERM_MAX, t))
    return max(TERM_MIN, min(t, MATURITY_CAP - age))


def suggested_term(p: UserProfile) -> tuple[int, str, dict]:
    """TERM RULE. preferred_term_yrs wins; else the PRIMARY purpose's horizon (next purpose if it has none);
    clamped to [TERM_MIN, TERM_MAX] and so that age + term <= MATURITY_CAP (never below TERM_MIN)."""
    cands = term_candidates(p)
    if p.preferred_term_yrs:
        raw, why = p.preferred_term_yrs, "your preferred term"
    else:
        raw, why = None, ""
        for purpose in p.purposes:
            if cands[purpose] is not None and cands[purpose] > 0:
                raw, why = cands[purpose], f"{purpose} horizon"
                break
        if raw is None:
            raw, why = DEFAULT_TERM, "default (no horizon from your purposes)"
    t = clamp_term(raw, p.age)
    if t != raw:
        why += f" ({raw} adjusted to {t}: limits {TERM_MIN}-{TERM_MAX} years, maturity by {MATURITY_CAP})"
    return t, why, cands


def annuity_factor(n: float, r: float = REAL_DISCOUNT_RATE) -> float:
    """Present value of 1 taka a year for n years at real rate r (r = 0 -> n)."""
    if n <= 0:
        return 0.0
    return float(n) if abs(r) < 1e-12 else (1 - (1 + r) ** -n) / r


def protection_need(p: UserProfile) -> dict:
    """PROTECTION-NEED FORMULA (needs analysis, all amounts in today's taka):
        need = income_replacement + emergency_fund + education_fund + debts - existing_cover   (floored at 0)
        income_replacement = 12 x min(family cost, income) x annuity_factor(support_years, real rate)
        support_years      = years until the youngest child is independent (age 23); with dependents but no
                             children, years until retirement; 0 without dependents
        emergency_fund     = 6 x monthly family cost (final expenses + transition), only with dependents
    Rounded UP to the next 10,000. A 10 x annual income figure is reported as a cross-check, never used."""
    dep = p.num_dependents > 0
    if not dep:
        years = 0
    elif p.children_ages:
        years = max(0, INDEPENDENCE_AGE - min(p.children_ages))
    else:
        years = max(0, retirement_age(p) - p.age)
    annual_support = 12 * min(p.monthly_family_cost_bdt, p.monthly_income_bdt)
    parts = {
        "income_replacement": annual_support * annuity_factor(years),
        "emergency_fund": EMERGENCY_MONTHS * p.monthly_family_cost_bdt if dep else 0.0,
        "education_fund": float(p.education_cost_bdt or 0),
        "debts": float(p.loans_bdt or 0),
    }
    gross = sum(parts.values())
    existing = float(p.existing_cover_bdt or 0)
    need = max(0.0, gross - existing)
    need = int(math.ceil(need / NEED_ROUND_TO) * NEED_ROUND_TO) if need > 0 else 0
    return {"need_bdt": need, "support_years": years, "annual_support_bdt": round(annual_support, 2),
            "real_discount_rate": REAL_DISCOUNT_RATE, **{k: round(v, 2) for k, v in parts.items()},
            "gross_bdt": round(gross, 2), "existing_cover_bdt": existing,
            "income_multiple_check_bdt": round(INCOME_MULTIPLE_CHECK * 12 * p.monthly_income_bdt, 2)}


def profile_flags(p: UserProfile, need: dict, ratio: float | None) -> list[str]:
    out = []
    if ratio is not None and ratio > PREMIUM_INCOME_CAP:
        out.append(f"budget is {ratio:.0%} of income, above the {PREMIUM_INCOME_CAP:.0%} guide: higher lapse risk")
    if p.monthly_income_bdt == 0:
        out.append("no own income: income replacement in the protection need is 0")
    elif p.monthly_family_cost_bdt > p.monthly_income_bdt:
        out.append("household spending is above your income: income replacement is capped at your income")
    if p.tobacco:
        out.append("tobacco use: real premiums are usually higher than these estimates")
    if p.num_dependents > 0 and "protection" not in p.purposes and need["need_bdt"] > 0:
        out.append(f"you have dependents but did not choose protection; your protection need is "
                   f"{need['need_bdt']:,} BDT")
    if "education" in p.purposes and not p.children_ages:
        out.append("education plans are child plans and need a child under 18: none can be offered yet")
    if p.ongoing_condition == "yes":
        out.append("ongoing condition: policies are not excluded for it; check waiting periods and exclusions")
    return out


def normalize(profile: UserProfile) -> dict:
    term, why, cands = suggested_term(profile)
    need = protection_need(profile)
    inc = profile.monthly_income_bdt
    ratio = round(profile.monthly_budget_bdt / inc, 4) if inc > 0 else None
    return {**profile.model_dump(mode="json"),
            "suggested_term": term, "suggested_term_rule": why, "term_candidates": cands,
            "retirement_age": retirement_age(profile),
            "protection_need_bdt": need["need_bdt"], "need_breakdown": need,
            "budget_ratio": ratio, "annual_budget_bdt": round(profile.monthly_budget_bdt * 12, 2),
            "profile_flags": profile_flags(profile, need, ratio)}


# ============================================================================================ 5. database
_DB: sqlite3.Connection | None = None
_CACHE: dict | None = None
_LOCK = threading.Lock()
REQUIRED_POLICY_COLS = ("variant_id", "policy_id", "verification_status", "is_active", "min_entry_age",
                        "max_entry_age", "max_maturity_age", "min_term_yrs", "max_term_yrs", "allowed_terms",
                        "payment_modes", "policy_type", "is_islamic", "min_annual_premium_bdt",
                        "min_sum_assured_bdt", "max_sum_assured_bdt", *HEALTH_FLAGS, "has_child_education",
                        "has_pension")


def _rows(con: sqlite3.Connection, sql: str, params: Any = ()) -> list[dict]:
    with _LOCK:
        return [dict(r) for r in con.execute(sql, params)]


def load_db(path: Path | None = None, reload: bool = False) -> sqlite3.Connection:
    """Copy bundle/dualsurance.db (opened read-only) into an in-memory DB, once per process."""
    global _DB, _CACHE
    if _DB is not None and not reload:
        return _DB
    path = Path(path or DB_PATH)
    if not path.exists():
        raise FileNotFoundError(f"{path} not found: WORKER {C.INTEGRATOR} must run `python run.py bundle` first")
    src = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    mem = sqlite3.connect(":memory:", check_same_thread=False)
    try:
        src.backup(mem)
    finally:
        src.close()
    mem.row_factory = sqlite3.Row
    tables = {r[0] for r in mem.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "policies" not in tables:
        raise RuntimeError(f"{path}: no 'policies' table (tables: {sorted(tables)})")
    cols = {r[1] for r in mem.execute("PRAGMA table_info(policies)")}
    missing = [c for c in REQUIRED_POLICY_COLS if c not in cols]
    if missing:
        raise RuntimeError(f"{path}: policies table lacks columns {missing}")
    if "rates" in tables:
        mem.execute("CREATE INDEX IF NOT EXISTS ix_rates_variant ON rates(variant_id, age)")  # memory copy only
    _DB, _CACHE = mem, _build_cache(mem, tables, path)
    return mem


def _build_cache(con: sqlite3.Connection, tables: set[str], path: Path) -> dict:
    variants = {r["variant_id"]: r for r in _rows(con, "SELECT * FROM policies ORDER BY policy_id, variant_id")}
    rates_v: dict[str, list[dict]] = {}
    rates_p: dict[str, list[dict]] = {}
    if "rates" in tables:
        for r in _rows(con, "SELECT * FROM rates"):
            rates_v.setdefault((r.get("variant_id") or "").strip(), []).append(r)
            rates_p.setdefault((r.get("policy_id") or "").strip(), []).append(r)
    riders: dict[str, list[dict]] = {}
    if "riders" in tables:
        for r in _rows(con, "SELECT * FROM riders"):
            riders.setdefault((r.get("policy_id") or "").strip(), []).append(r)
    cat = CATALOGUE_TXT.read_text(encoding="utf-8").strip() if CATALOGUE_TXT.exists() else None
    return {"variants": variants, "rates_by_variant": rates_v, "rates_by_policy": rates_p, "riders": riders,
            "catalogue_version": cat, "tables": sorted(tables), "path": str(path),
            "policy_ids": sorted({v["policy_id"] for v in variants.values()})}


def db_cache() -> dict:
    load_db()
    return _CACHE  # type: ignore[return-value]


# ============================================================================================ 6. helpers
def _norm_mode(s: str) -> str:
    return re.sub(r"[\s\-]+", "_", s.strip().lower())


def _json_list(v: Any) -> list | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, list):
        return v
    try:
        x = json.loads(v)
    except (TypeError, ValueError):
        return [s.strip() for s in str(v).split(",") if s.strip()]
    if x is None:
        return None
    return x if isinstance(x, list) else [x]


def _fmt(x: Any) -> str:
    if x is None:
        return "NULL"
    if isinstance(x, float):
        return str(int(x)) if x.is_integer() else f"{x:.2f}"
    return str(x)


def _bdt(x: float) -> str:
    return f"{x:,.0f}"


# ============================================================================================ 7. premium
def premium_estimate(v: dict, age: int, term: int, annual_budget: float | None = None) -> dict:
    """Estimated minimum annual premium (BDT) of the smallest policy the brochure allows:
    rates table (yearly rate per 1,000 SA x min_sum_assured_bdt) -> min_annual_premium_bdt -> unknown.
    With a rate and a budget it also reports affordable_sa_bdt = budget / rate x 1,000."""
    cache = db_cache()
    notes = []
    rates = cache["rates_by_variant"].get(v["variant_id"]) or [
        r for r in cache["rates_by_policy"].get(v["policy_id"], []) if not (r.get("variant_id") or "").strip()]
    if rates:
        sa = v.get("min_sum_assured_bdt")
        yearly = [r for r in rates if _norm_mode(str(r.get("mode") or "")).startswith("yearly")
                  and r.get("age") == age and r.get("rate_per_1000_sa") is not None]
        if not sa:
            notes.append("rate table present but min_sum_assured_bdt not stated")
        elif not yearly:
            notes.append(f"rate table has no yearly row for age {age}")
        else:
            terms = sorted({r["term_yrs"] for r in yearly if r.get("term_yrs") is not None})
            t = min(terms, key=lambda x: (abs(x - term), x)) if terms else None
            rate = min(r["rate_per_1000_sa"] for r in yearly if r.get("term_yrs") == t)
            out = {"annual_bdt": round(rate * sa / 1000, 2), "basis": "rate_table", "rate_per_1000_sa": rate,
                   "detail": f"{rate}/1,000 SA x min SA {_bdt(sa)} (age {age}, term {t}; gender not asked: "
                             f"lower of the yearly male/female rates)"}
            if annual_budget and rate > 0:
                out["affordable_sa_bdt"] = int(annual_budget / rate * 1000)
            return out
    mp = v.get("min_annual_premium_bdt")
    if mp is not None:
        return {"annual_bdt": float(mp), "basis": "stated_minimum",
                "detail": "; ".join(notes + ["stated minimum annual premium"])}
    return {"annual_bdt": None, "basis": "unknown",
            "detail": "; ".join(notes + [f"no rate row or stated minimum (premium_source="
                                         f"{v.get('premium_source') or 'NULL'})"])}


# ============================================================================================ 8. soft rules
# each returns (result, value, reason, score) ; result pass|fail|unknown|n/a ; score in [0, 1] (None for n/a)
def _soft_payment_mode(v, p, n):
    if not p.payment_mode_pref:
        return "n/a", "", "no payment mode preference", None
    modes = _json_list(v.get("payment_modes"))
    if modes is None:
        return "unknown", f"pref={p.payment_mode_pref}; payment_modes=NULL", "payment modes not stated", 0.5
    modes = [_norm_mode(str(m)) for m in modes]
    ok = p.payment_mode_pref in modes
    return ("pass" if ok else "fail"), f"pref={p.payment_mode_pref}; payment_modes={modes}", \
        ("preferred mode offered" if ok else f"{p.payment_mode_pref} not offered"), float(ok)


def _soft_term(v, p, n):
    t, age = n["suggested_term"], p.age
    lo, hi, mm = v.get("min_term_yrs"), v.get("max_term_yrs"), v.get("max_maturity_age")
    allowed = _json_list(v.get("allowed_terms"))
    val = f"term={t}; min={_fmt(lo)} max={_fmt(hi)} allowed={allowed or 'NULL'} max_maturity={_fmt(mm)}"
    if mm is not None and age + t > mm:
        return "fail", val, f"age {age} + term {t} > max maturity age {mm}", 0.0
    nums = []
    for a in allowed or []:
        try:
            nums.append(int(float(a)))
        except (TypeError, ValueError):
            pass
    if nums:
        return ("pass", val, f"term {t} is an allowed term", 1.0) if t in nums else \
            ("fail", val, f"term {t} not in allowed terms {nums}", 0.0)
    if lo is not None and t < lo:
        return "fail", val, f"term {t} < min term {lo}", 0.0
    if hi is not None and t > hi:
        return "fail", val, f"term {t} > max term {hi}", 0.0
    if lo is not None and (hi is not None or mm is not None):
        return "pass", val, "term within the stated range", 1.0
    return "unknown", val, "term range not fully stated", 0.5


def _soft_cover_capacity(v, p, n):
    need = n["protection_need_bdt"]
    if "protection" not in p.purposes or need <= 0:
        return "n/a", "", "protection not chosen or no protection need", None
    mx = v.get("max_sum_assured_bdt")
    val = f"need={_bdt(need)}; max_sum_assured={_fmt(mx)}"
    if mx is None:
        return "unknown", val, "maximum sum assured not stated", 0.5
    ok = mx >= need
    return ("pass" if ok else "fail"), val, \
        ("can cover the full need" if ok else f"max cover {_bdt(mx)} < need {_bdt(need)}"), float(ok)


def _soft_health(v, p, n):
    if not p.wants_health:
        return "n/a", "", "health cover not requested", None
    flags = {k: v.get(k) for k in HEALTH_FLAGS}
    riders = [r.get("name") or "" for r in db_cache()["riders"].get(v["policy_id"], [])
              if HEALTH_RIDER_RX.search(f"{r.get('name') or ''} {r.get('covers') or ''}")
              and (r.get("variant_id") or "").strip() in ("", v["variant_id"])]
    val = "; ".join(f"{k}={_fmt(x)}" for k, x in flags.items()) + (f"; health riders={riders}" if riders else "")
    if any(x == 1 for x in flags.values()) or riders:
        return "pass", val, "health / critical illness / hospital cover in the plan or a rider", 1.0
    if all(x == 0 for x in flags.values()):
        return "fail", val, "no health, critical illness or hospital cover", 0.0
    return "unknown", val, "health cover not stated", 0.5


def _soft_budget(v, p, n):
    annual = n["annual_budget_bdt"]
    est = premium_estimate(v, p.age, n["suggested_term"], annual)
    if est["annual_bdt"] is None:
        return "unknown", f"est=unknown; budget={_bdt(annual)}/yr", est["detail"], 0.5
    val = f"est={_bdt(est['annual_bdt'])}/yr ({est['basis']}); budget={_bdt(annual)}/yr"
    ok = est["annual_bdt"] <= annual
    return ("pass" if ok else "fail"), val, ("within budget: " if ok else "over budget: ") + est["detail"], float(ok)


def _soft_islamic(v, p, n):
    if p.islamic_pref != "yes":
        return "n/a", "", f"islamic_pref={p.islamic_pref}", None
    x = v.get("is_islamic")
    if x is None:
        return "unknown", "is_islamic=NULL", "Shariah status not stated", 0.5
    return ("pass" if x == 1 else "fail"), f"is_islamic={x}", \
        ("Islamic (takaful) plan" if x == 1 else "not an Islamic plan"), float(x == 1)


def _purpose_one(v: dict, purpose: str) -> str:
    ptype = (v.get("policy_type") or "").lower()
    kws, flags, texts = PURPOSE_MATCH[purpose]
    if (ptype and any(k in ptype for k in kws)) or any(v.get(f) == 1 for f in flags) \
            or any((v.get(t) or "").strip() for t in texts):
        return "pass"
    if not ptype:  # a NULL flag with a known, non-matching policy_type = not offered (brochure silent)
        return "unknown"
    return "fail"


def _soft_purpose(v, p, n):
    res = {purpose: _purpose_one(v, purpose) for purpose in p.purposes}
    s = {"pass": 1.0, "unknown": 0.5, "fail": 0.0}
    w = [2.0, 1.0][:len(p.purposes)]  # primary purpose counts double
    score = sum(wi * s[res[pp]] for wi, pp in zip(w, p.purposes)) / sum(w)
    val = f"policy_type={v.get('policy_type') or 'NULL'}; " + ", ".join(f"{k}:{r}" for k, r in res.items())
    if "pass" in res.values():
        return "pass", val, f"serves {[k for k, r in res.items() if r == 'pass']}", score
    if "unknown" in res.values():
        return "unknown", val, "purpose match could not be confirmed (policy_type not stated)", score
    return "fail", val, f"serves none of {list(p.purposes)}", score


SOFT_FUNCS = {"payment_mode": _soft_payment_mode, "term": _soft_term, "cover_capacity": _soft_cover_capacity,
              "health": _soft_health, "budget": _soft_budget, "islamic": _soft_islamic, "purpose": _soft_purpose}
assert tuple(SOFT_FUNCS) == SOFT_RULE_ORDER


def _info_flags(v: dict, p: UserProfile) -> list[str]:
    out = []
    if v.get("medical_exam_required") == 1:
        out.append("info: medical exam required")
    if p.ongoing_condition == "yes" and (v.get("pre_existing_rule") or "").strip():
        out.append(f"info: pre-existing condition rule: {v['pre_existing_rule'].strip()[:100]}")
    if v.get("waiting_period_months"):
        out.append(f"info: waiting period {v['waiting_period_months']} months")
    if v.get("tax_benefit") == 1:
        out.append("info: premiums qualify for an income-tax rebate")
    return out


# ============================================================================================ 9. filter
class FilterResult(BaseModel):
    eligible_ids: list[str]                 # sorted by fit_score desc
    unverified_ids: list[str]               # sorted by fit_score desc; disjoint from eligible_ids
    soft_flags: dict[str, list[str]]
    relaxed_rules: list[str]
    decision_log: list[dict]
    fit_scores: dict[str, float]            # 0-1, weighted soft-rule agreement of the best variant
    uncertainty: dict[str, float]           # share of active soft-rule weight that was 'unknown'
    variants: dict[str, list[str]]
    best_variant: dict[str, str]
    premium_estimates: dict[str, dict]
    normalized: dict
    catalogue_version: str | None
    n_mandatory_pass: int
    method: str = METHOD
    elapsed_ms: float


def hard_filter(profile: UserProfile) -> FilterResult:
    t0 = time.perf_counter()
    con = load_db()
    cache = _CACHE
    n = normalize(profile)
    log: list[dict] = []

    def add(pid, vid, rule, value, result, reason):
        log.append({"policy_id": pid, "variant_id": vid, "rule": rule, "value": value, "result": result,
                    "reason": reason})

    # 1. mandatory tier (one parameterized SQL query)
    params = {"age": profile.age, "n_children": len(profile.children_ages),
              "youngest_child": min(profile.children_ages) if profile.children_ages else 999}
    mand: dict[str, dict] = {}
    for r in _rows(con, MANDATORY_SQL, params):
        vid, pid = r["variant_id"], r["policy_id"]
        mand[vid] = {k: r[f"r_{k}"] for k in MANDATORY_RULES}
        for rule in MANDATORY_RULES:
            res = mand[vid][rule]
            val = "; ".join(f"{c}={_fmt(r[c])}" for c in MANDATORY_VALUE_COLS[rule])
            if rule == "child_plan_needs_child":
                val += f"; children={list(profile.children_ages)}"
            elif rule not in ("verified", "active"):
                val += f"; age={profile.age}"
            reason = {"pass": "meets ", "fail": "fails ", "unknown": "not stated (NULL), cannot check ",
                      "n/a": "not applicable: "}[res] + MANDATORY_DESC[rule]
            add(pid, vid, rule, val, res, reason)
    candidates = [vid for vid, m in mand.items() if "fail" not in m.values()]

    # 2. soft tier on mandatory-pass variants
    soft: dict[str, dict[str, tuple]] = {
        vid: {rule: SOFT_FUNCS[rule](cache["variants"][vid], profile, n) for rule in SOFT_RULE_ORDER}
        for vid in candidates}

    def kept(relaxed: list[str]) -> list[str]:
        return [vid for vid in candidates if all(soft[vid][r][0] != "fail" for r in SOFT_RULE_ORDER
                                                 if r not in relaxed)]

    def n_pol(vids: list[str]) -> int:
        return len({cache["variants"][x]["policy_id"] for x in vids})

    # 3. relax soft rules one at a time, fixed order, only while fewer than MIN_RESULTS policies are kept
    relaxed: list[str] = []
    for rule in SOFT_RULE_ORDER:
        before = n_pol(kept(relaxed))
        if before >= MIN_RESULTS:
            break
        blocked = [vid for vid in candidates if soft[vid][rule][0] == "fail"]
        if not blocked:
            continue
        relaxed.append(rule)
        add("*", "", f"relax:{rule}", f"kept_before={before}; min={MIN_RESULTS}", "relaxed",
            f"fewer than {MIN_RESULTS} policies kept; {rule} blocked {len(blocked)} variant(s); "
            f"kept after={n_pol(kept(relaxed))}")
    final = set(kept(relaxed))

    # 4. per-variant log, fit score, per-policy decision
    def fit(vid: str) -> tuple[float, float]:
        num = den = unk = 0.0
        for rule, (res, _, _, score) in soft[vid].items():
            if score is None:
                continue
            w = SOFT_WEIGHTS[rule]
            num, den = num + w * score, den + w
            unk += w if res == "unknown" else 0.0
        return (round(num / den, 4), round(unk / den, 4)) if den else (1.0, 0.0)

    by_pol: dict[str, list[str]] = {}
    for vid in mand:
        pid = cache["variants"][vid]["policy_id"]
        if vid in soft:
            for rule in SOFT_RULE_ORDER:
                res, val, reason, _ = soft[vid][rule]
                if res == "fail" and rule in relaxed:
                    res, reason = "relaxed", f"fails but rule relaxed: {reason}"
                add(pid, vid, rule, val, res, reason)
        if vid in final:
            by_pol.setdefault(pid, []).append(vid)
            add(pid, vid, "decision", f"fit={fit(vid)[0]}", "kept", "passes mandatory rules and every active soft rule")
        else:
            why = ([k for k, x in mand[vid].items() if x == "fail"] if vid not in soft else
                   [r for r in SOFT_RULE_ORDER if soft[vid][r][0] == "fail" and r not in relaxed])
            add(pid, vid, "decision", "", "excluded", f"fails {why}")

    def rank_key(vid: str) -> tuple:
        return ("unknown" in mand[vid].values(), -fit(vid)[0], vid)

    eligible, unverified, flags, best, prem, variants, fits, unc = [], [], {}, {}, {}, {}, {}, {}
    for pid in cache["policy_ids"]:
        vids = sorted(by_pol.get(pid, []), key=rank_key)
        if not vids:
            add(pid, "", "policy_decision", "", "excluded", "no variant kept")
            continue
        b = vids[0]
        v = cache["variants"][b]
        confirmed = "unknown" not in mand[b].values()
        (eligible if confirmed else unverified).append(pid)
        fl = [f"unverified:{k} ({MANDATORY_DESC[k]}: not stated)" for k, x in mand[b].items() if x == "unknown"]
        for rule in SOFT_RULE_ORDER:
            res, _, reason, _ = soft[b][rule]
            if res == "fail":
                fl.append(f"relaxed:{rule} ({reason})")
            elif res == "unknown":
                fl.append(f"unknown:{rule} ({reason})")
        flags[pid] = fl + _info_flags(v, profile)
        best[pid], variants[pid] = b, vids
        fits[pid], unc[pid] = fit(b)
        prem[pid] = premium_estimate(v, profile.age, n["suggested_term"], n["annual_budget_bdt"])
        add(pid, b, "policy_decision", f"kept variants={vids}; fit={fits[pid]}",
            "eligible" if confirmed else "unverified",
            "all mandatory fields stated" if confirmed else "a mandatory field is not stated: confirm with insurer")
    order = lambda ids: sorted(ids, key=lambda x: (-fits[x], x))  # noqa: E731
    return FilterResult(
        eligible_ids=order(eligible), unverified_ids=order(unverified), soft_flags=flags, relaxed_rules=relaxed,
        decision_log=log, fit_scores=fits, uncertainty=unc, variants=variants, best_variant=best,
        premium_estimates=prem, normalized=n, catalogue_version=cache["catalogue_version"],
        n_mandatory_pass=len({cache["variants"][x]["policy_id"] for x in candidates}),
        elapsed_ms=round((time.perf_counter() - t0) * 1000, 3))


# ============================================================================================ 10. semantic symmetry
DEFAULT_HEADINGS = ("1. Purpose and best suited for", "2. Eligibility", "3. Premium and payment",
                    "4. Coverage and death benefit", "5. Savings, maturity and returns",
                    "6. Health and critical illness coverage", "7. Child education and retirement features",
                    "8. Riders and extra benefits", "9. Exclusions", "10. Conditions and limitations",
                    "11. Ideal customer profile")
_HEADING_STYLES = (r"^#{1,6}\s+\S.*$", r"^\d{1,2}\s*[.)]\s+\S.*$", r"^\*\*[^*]+\*\*:?$")


def summary_headings() -> list[str]:
    """The 11 heading lines exactly as in the summary template Phase 2 used (falls back to the known list)."""
    for path in (Path(C.SUMMARY_TEMPLATE_MD), C.TEMPLATES_DIR / "summary_template.txt"):
        if not path.exists():
            continue
        lines = [ln.strip() for ln in path.read_text(encoding="utf-8-sig").splitlines()]
        for pat in ([C.SUMMARY_HEADING_REGEX] if getattr(C, "SUMMARY_HEADING_REGEX", None) else _HEADING_STYLES):
            hs = [ln for ln in lines if re.match(pat, ln)]
            if len(hs) == 11:
                return hs
    return list(DEFAULT_HEADINGS)


def need_document(profile: UserProfile, normalized: dict | None = None) -> str:
    """The user's IDEAL policy written in the same 11-heading format as the policy summaries (deterministic, no
    LLM). Embedding it gives symmetric semantic search against bundle/policy_vectors.npy. Phase 4 may replace it
    with a HyDE text and fall back to this one on timeout."""
    p, n = profile, normalized or normalize(profile)
    term, need, yr = n["suggested_term"], n["protection_need_bdt"], n["annual_budget_bdt"]
    kids = p.children_ages
    goal = {"protection": "financial protection for the family if the insured dies",
            "education": "a fund for the children's education", "savings": "disciplined long-term savings",
            "retirement": "a pension or retirement income", "health": "cover for illness and hospital costs"}
    life = ("a parent with children aged " + ", ".join(map(str, kids)) if kids else
            f"an earner with {p.num_dependents} dependent(s)" if p.num_dependents else "a single person without dependents")
    body = [
        f"A plan whose main purpose is {goal[p.purposes[0]]}" + (f", and also {goal[p.purposes[1]]}" if len(p.purposes) > 1 else "")
        + f". It suits {life}.",
        f"The applicant is {p.age} years old, so the plan must accept entry at age {p.age} and allow maturity at age "
        f"{p.age + term}.",
        f"Annual premium of about {_bdt(yr)} BDT or less" + (f", paid {p.payment_mode_pref.replace('_', '-')}" if p.payment_mode_pref else "")
        + f", over a policy term of about {term} years.",
        (f"A death benefit or sum assured of about {_bdt(need)} BDT paid to the nominee." if need > 0 and "protection" in p.purposes
         else "A death benefit paid to the nominee." if need > 0 else "A modest death benefit is enough; protection is not the main goal."),
        ("A maturity benefit with bonus or profit at the end of the term." if {"savings", "retirement", "education"} & set(p.purposes)
         else "Maturity returns are not a priority."),
        ("Health, critical illness or hospitalization cover is wanted." if p.wants_health or "health" in p.purposes
         else "Health and critical illness cover is not required."),
        ("Education stipend or a lump sum when the child reaches university age; premium waiver if the payor dies." if "education" in p.purposes
         else f"Pension income after age {n['retirement_age']}." if "retirement" in p.purposes
         else "Child education and pension features are not required."),
        ("Riders for critical illness or hospital cover." if p.wants_health else "Accidental death or premium waiver riders are useful."),
        "Few exclusions and a short waiting period.",
        ("A Shariah-compliant (Islamic, takaful) plan without interest." if p.islamic_pref == "yes" else
         "Flexible conditions: grace period, surrender and policy loan after a few years."),
        f"Best for {life}, age {p.age}, budget about {_bdt(p.monthly_budget_bdt)} BDT per month, seeking "
        + " and ".join(goal[x] for x in p.purposes) + ".",
    ]
    return "\n\n".join(f"{h}\n{b}" for h, b in zip(summary_headings(), body)) + "\n"


_VECTORS: tuple | None = None


def load_vectors() -> tuple:
    """(policy_ids list, float32 (n, 1024) unit vectors) from the bundle."""
    global _VECTORS
    if _VECTORS is None:
        import numpy as np
        ids = json.loads(VECTOR_IDS_JSON.read_text(encoding="utf-8"))
        vecs = np.load(VECTORS_NPY).astype("float32")
        if len(ids) != vecs.shape[0]:
            raise RuntimeError(f"policy_ids.json has {len(ids)} ids but policy_vectors.npy has {vecs.shape[0]} rows")
        _VECTORS = (ids, vecs)
    return _VECTORS


def semantic_scores(result: FilterResult, profile: UserProfile, embed=None) -> dict[str, float]:
    """Cosine similarity between need_document(profile) and each KEPT policy summary vector.
    embed(texts) -> unit vectors; default phase2_index.embed_texts (BGE-M3 at the bundle's pinned revision)."""
    import numpy as np
    ids, vecs = load_vectors()
    if embed is None:
        import phase2_index
        embed = phase2_index.embed_texts
        if MANIFEST_JSON.exists():
            want = json.loads(MANIFEST_JSON.read_text(encoding="utf-8")).get("models", {}).get("embed_revision")
            got = phase2_index.embed_revision()
            if want and got != want:
                raise RuntimeError(f"embedder revision {got} != bundle revision {want}: vectors not comparable")
    q = np.asarray(embed([need_document(profile, result.normalized)]), dtype="float32")[0]
    sims = vecs @ q
    kept = set(result.eligible_ids) | set(result.unverified_ids)
    return {pid: round(float(sims[i]), 4) for i, pid in enumerate(ids) if pid in kept}


def rank(result: FilterResult, semantic: dict[str, float] | None = None, alpha: float = 0.6) -> list[dict]:
    """Eligible first, then unverified; inside each group by score = alpha*fit + (1-alpha)*semantic (min-max
    scaled over the kept set). Without semantic scores, score = fit."""
    sem_scaled = {}
    if semantic:
        lo, hi = min(semantic.values()), max(semantic.values())
        sem_scaled = {k: (x - lo) / (hi - lo) if hi > lo else 1.0 for k, x in semantic.items()}
    rows = []
    for group, ids in (("eligible", result.eligible_ids), ("unverified", result.unverified_ids)):
        for pid in ids:
            f = result.fit_scores[pid]
            s = alpha * f + (1 - alpha) * sem_scaled[pid] if pid in sem_scaled else f
            rows.append({"policy_id": pid, "status": group, "fit": f, "semantic": (semantic or {}).get(pid),
                         "score": round(s, 4), "uncertainty": result.uncertainty[pid],
                         "premium_est_bdt": result.premium_estimates[pid]["annual_bdt"],
                         "flags": len(result.soft_flags[pid])})
    return sorted(rows, key=lambda r: (r["status"] != "eligible", -r["score"], r["policy_id"]))


# ============================================================================================ 11. sessions
_UUID_RX = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
_PHONE_RX = re.compile(r"(?<!\d)(?:\+?88)?01[3-9]\d{8}(?!\d)")
_EMAIL_RX = re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.I)


def _contact_leaks(obj: Any, path: str = "") -> list[str]:
    if isinstance(obj, dict):
        return [x for k, v in obj.items() for x in _contact_leaks(v, f"{path}.{k}")]
    if isinstance(obj, list):
        return [x for i, v in enumerate(obj) for x in _contact_leaks(v, f"{path}[{i}]")]
    if isinstance(obj, str) and (_PHONE_RX.search(obj) or _EMAIL_RX.search(obj)):
        return [path or "<root>"]
    return []


def save_session(profile: UserProfile, result: FilterResult, root: Path | None = None) -> str:
    """sessions/<WORKER>/<uuid4>/: profile.json, filter_log.csv, filter_result.json. No names/phones stored."""
    root = Path(root or C.SESSIONS_DIR)
    sid = str(uuid.uuid4())
    d = root / sid
    prof = {"session_id": sid, "created_at": C.now_iso(), "worker": C.WORKER, "method": METHOD,
            "catalogue_version": result.catalogue_version, "profile": profile.model_dump(mode="json"),
            "normalized": result.normalized}
    leaks = _contact_leaks(prof)
    if leaks:
        raise ValueError(f"refusing to save: contact details (phone/email) found at {leaks}")
    C.atomic_write_json(d / "profile.json", prof)
    C.atomic_write_csv(d / "filter_log.csv", result.decision_log, LOG_FIELDS)
    C.atomic_write_json(d / "filter_result.json", result.model_dump(mode="json", exclude={"decision_log",
                                                                                          "normalized"}))
    return sid


def load_session(session_id: str, root: Path | None = None) -> dict:
    if not _UUID_RX.match(session_id or ""):
        raise ValueError(f"not a session id (uuid4): {session_id!r}")
    d = Path(root or C.SESSIONS_DIR) / session_id
    if not d.is_dir():
        raise FileNotFoundError(f"session {session_id} not found in {d.parent}")
    prof = json.loads((d / "profile.json").read_text(encoding="utf-8"))
    res = json.loads((d / "filter_result.json").read_text(encoding="utf-8"))
    log = C.read_csv(d / "filter_log.csv")
    profile = UserProfile.model_validate(prof["profile"])
    result = FilterResult.model_validate({**res, "decision_log": log, "normalized": prof["normalized"]})
    return {"profile": profile, "normalized": prof["normalized"], "result": result,
            "meta": {k: prof.get(k) for k in ("session_id", "created_at", "worker", "method", "catalogue_version")}}


# ============================================================================================ 12. self-test
def mandatory_violations(profile: UserProfile, res: FilterResult) -> list[str]:
    """Independent re-check in plain Python on the raw rows (not the SQL): must be empty."""
    V, age, out = db_cache()["variants"], profile.age, []
    out += [f"mandatory rule relaxed: {r}" for r in set(res.relaxed_rules) & set(MANDATORY_RULES)]
    out += [f"{p} is both eligible and unverified" for p in set(res.eligible_ids) & set(res.unverified_ids)]
    kids_ok = bool(profile.children_ages) and min(profile.children_ages) <= CHILD_PLAN_MAX_CHILD_AGE
    for pid in res.eligible_ids + res.unverified_ids:
        for vid in res.variants.get(pid, []):
            v = V[vid]
            if (v.get("verification_status") or "").strip().lower() != "verified":
                out.append(f"{vid}: not verified")
            if v.get("is_active") == 0:
                out.append(f"{vid}: inactive")
            if v.get("min_entry_age") is not None and age < v["min_entry_age"]:
                out.append(f"{vid}: age {age} < min_entry_age {v['min_entry_age']}")
            if v.get("max_entry_age") is not None and age > v["max_entry_age"]:
                out.append(f"{vid}: age {age} > max_entry_age {v['max_entry_age']}")
            if v.get("max_maturity_age") is not None and age + (v.get("min_term_yrs") or 1) > v["max_maturity_age"]:
                out.append(f"{vid}: age {age} + min term > max_maturity_age {v['max_maturity_age']}")
            if "child" in (v.get("policy_type") or "").lower() and not kids_ok:
                out.append(f"{vid}: child plan kept without an eligible child")
    for pid in res.eligible_ids:
        v = V[res.best_variant[pid]]
        nulls = [c for c in ("is_active", "min_entry_age", "max_entry_age", "max_maturity_age", "min_term_yrs")
                 if v.get(c) is None]
        if nulls:
            out.append(f"{pid}: eligible but {nulls} not stated")
    return out


def log_violations(res: FilterResult) -> list[str]:
    """Audit the decision log: kept variants never fail a non-relaxed soft rule; relaxation only below MIN;
    fixed order; scores in range."""
    out, kept = [], {v for vs in res.variants.values() for v in vs}
    for r in res.decision_log:
        if r["variant_id"] in kept and r["rule"] in SOFT_RULE_ORDER and r["result"] == "fail":
            out.append(f"{r['variant_id']} kept but fails {r['rule']}")
        if r["rule"].startswith("relax:"):
            before = int(re.search(r"kept_before=(\d+)", r["value"]).group(1))
            if before >= MIN_RESULTS:
                out.append(f"{r['rule']} with {before} >= {MIN_RESULTS} kept")
    if res.relaxed_rules != sorted(res.relaxed_rules, key=SOFT_RULE_ORDER.index):
        out.append(f"relaxed out of order: {res.relaxed_rules}")
    bad = {k: v for k, v in res.fit_scores.items() if not 0 <= v <= 1}
    if bad:
        out.append(f"fit scores out of [0,1]: {bad}")
    for ids in (res.eligible_ids, res.unverified_ids):
        if [res.fit_scores[i] for i in ids] != sorted((res.fit_scores[i] for i in ids), reverse=True):
            out.append("ids not sorted by fit_score")
    return out


def _base(**kw) -> dict:
    d = dict(age=30, monthly_income_bdt=40000, monthly_family_cost_bdt=20000, num_dependents=0, children_ages=[],
             monthly_budget_bdt=3000, purposes=["protection", "savings"], consent=True)
    d.update(kw)
    return d


def _below_all_premiums_profile() -> tuple[UserProfile, str]:
    """Budget strictly below every known premium estimate for this profile's age and term."""
    probe = UserProfile(**_base(age=30, monthly_income_bdt=25000, monthly_budget_bdt=20000))
    term = normalize(probe)["suggested_term"]
    known = [e["annual_bdt"] for v in db_cache()["variants"].values()
             if (e := premium_estimate(v, probe.age, term))["annual_bdt"] is not None]
    if not known:
        return probe, "no known premium in the catalogue: budget test is vacuous"
    monthly = max(1, math.floor((min(known) - 1) / 12))
    p = UserProfile.model_validate({**probe.model_dump(), "monthly_budget_bdt": monthly})
    return p, f"monthly budget {monthly} BDT (= {monthly * 12}/yr) < lowest known premium {_bdt(min(known))}/yr"


def scenario_tests() -> list[tuple[str, UserProfile, Any, str]]:
    """(name, profile, extra check -> list of problems, note). The first 6 are the required ones."""
    budget_p, budget_note = _below_all_premiums_profile()
    V = db_cache()["variants"]

    def chk_parent(p, r):
        out = [] if r.normalized["suggested_term"] == p.years_to_education else \
            [f"suggested_term {r.normalized['suggested_term']} != years_to_education {p.years_to_education}"]
        if r.normalized["protection_need_bdt"] <= 0:
            out.append("parent of 2 has zero protection need")
        return out

    def chk_58(p, r):
        return [f"{pid} kept with max_entry_age < 58" for pid in r.eligible_ids + r.unverified_ids
                if (V[r.best_variant[pid]].get("max_entry_age") or 99) < 58]

    def chk_66(p, r):
        return [f"age 66 expected 0 eligible, got {r.eligible_ids}"] if r.eligible_ids else []

    def chk_health(p, r):
        return [f"{pid} kept without health cover while health not relaxed" for pid in r.eligible_ids + r.unverified_ids
                if "health" not in r.relaxed_rules and any(f.startswith("relaxed:health") for f in r.soft_flags[pid])]

    def chk_budget(p, r):
        bad = [pid for pid in r.eligible_ids + r.unverified_ids
               if not any(f.startswith(("relaxed:budget", "unknown:budget")) for f in r.soft_flags[pid])]
        return [f"policies pass a budget below every premium: {bad}"] if bad else []

    def chk_single(p, r):
        return [] if r.normalized["need_breakdown"]["income_replacement"] == 0 else ["single person got income replacement"]

    def chk_nochild(p, r):
        return [f"child plan {pid} kept without a child" for pid in r.eligible_ids + r.unverified_ids
                if "child" in (V[r.best_variant[pid]].get("policy_type") or "").lower()]

    def chk_islamic(p, r):
        return [f"{pid}: non-Islamic kept while islamic not relaxed" for pid in r.eligible_ids + r.unverified_ids
                if "islamic" not in r.relaxed_rules and V[r.best_variant[pid]].get("is_islamic") == 0]

    return [
        ("young single", UserProfile(**_base(age=24, monthly_income_bdt=35000, monthly_family_cost_bdt=12000,
                                             monthly_budget_bdt=2500, occupation_type="private_salaried",
                                             tobacco=False, payment_mode_pref="yearly")), chk_single, ""),
        ("parent of 2", UserProfile(**_base(age=36, monthly_income_bdt=80000, monthly_family_cost_bdt=50000,
                                            num_dependents=3, children_ages=[5, 9], monthly_budget_bdt=6000,
                                            purposes=["education", "protection"], education_cost_bdt=1_500_000,
                                            years_to_education=13, loans_bdt=300_000,
                                            existing_cover_bdt=500_000)), chk_parent, ""),
        ("age 58", UserProfile(**_base(age=58, monthly_income_bdt=60000, monthly_family_cost_bdt=30000,
                                       num_dependents=1, monthly_budget_bdt=5000, occupation_type="government",
                                       purposes=["retirement", "savings"])), chk_58, ""),
        ("age 66 (expect 0)", UserProfile(**_base(age=66, monthly_income_bdt=30000, monthly_family_cost_bdt=20000,
                                                  num_dependents=1, monthly_budget_bdt=2500,
                                                  purposes=["savings", "health"])), chk_66, ""),
        ("health-interested", UserProfile(**_base(age=42, monthly_income_bdt=70000, monthly_family_cost_bdt=35000,
                                                  num_dependents=2, children_ages=[12], monthly_budget_bdt=5000,
                                                  purposes=["health", "protection"], wants_health=True,
                                                  ongoing_condition="yes")), chk_health, ""),
        ("budget below all premiums", budget_p, chk_budget, budget_note),
        ("extra: no child, education", UserProfile(**_base(age=28, num_dependents=1, purposes=["education"],
                                                           monthly_budget_bdt=3000)), chk_nochild, ""),
        ("extra: Islamic only", UserProfile(**_base(age=33, num_dependents=2, children_ages=[3],
                                                    monthly_income_bdt=60000, monthly_budget_bdt=5000,
                                                    islamic_pref="yes")), chk_islamic, ""),
    ]


def random_profile(rng: random.Random) -> UserProfile:
    """A random VALID profile (for fuzzing)."""
    age = rng.randint(AGE_MIN, AGE_MAX)
    income = rng.choice([0, rng.randint(8_000, 400_000)])
    deps = rng.randint(0, 5)
    max_child = min(CHILD_AGE_MAX, age - 14)
    kids = sorted(rng.randint(0, max_child) for _ in range(rng.randint(0, deps))) if max_child >= 0 else []
    budget = rng.randint(50, max(60, income // 4)) if income else rng.randint(50, 20_000)
    purposes = rng.sample(PURPOSES, rng.randint(1, 2))
    return UserProfile(
        age=age, monthly_income_bdt=income, monthly_family_cost_bdt=rng.randint(0, 300_000), num_dependents=deps,
        children_ages=kids, monthly_budget_bdt=budget, purposes=purposes, consent=True,
        occupation_type=rng.choice([None, *OCCUPATIONS]), tobacco=rng.choice([None, True, False]),
        loans_bdt=rng.choice([None, rng.randint(0, 5_000_000)]),
        existing_cover_bdt=rng.choice([None, rng.randint(0, 5_000_000)]),
        education_cost_bdt=rng.choice([None, rng.randint(0, 3_000_000)]),
        years_to_education=rng.choice([None, rng.randint(0, 20)]),
        preferred_term_yrs=rng.choice([None, None, rng.randint(1, 40)]),
        wants_health=rng.random() < 0.3, ongoing_condition=rng.choice([None, "yes", "no", "prefer_not"]),
        islamic_pref=rng.choice(["yes", "no", "any"]), payment_mode_pref=rng.choice([None, *PAYMENT_MODES]))


def fuzz(n: int, seed: int = 42) -> dict:
    rng = random.Random(seed)
    problems, kept_counts, relaxed = [], [], 0
    for i in range(n):
        p = random_profile(rng)
        r = hard_filter(p)
        probs = mandatory_violations(p, r) + log_violations(r)
        problems += [f"fuzz#{i} age={p.age}: {x}" for x in probs]
        kept_counts.append(len(r.eligible_ids) + len(r.unverified_ids))
        relaxed += bool(r.relaxed_rules)
    return {"profiles": n, "seed": seed, "problems": problems[:20], "n_problems": len(problems),
            "relaxation_rate": round(relaxed / n, 3) if n else 0,
            "kept_mean": round(statistics.mean(kept_counts), 2) if kept_counts else 0,
            "zero_result_rate": round(sum(k == 0 for k in kept_counts) / n, 3) if n else 0}


def _parse(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="run.py phase3")
    ap.add_argument("--bench", type=int, default=30, help="hard_filter repetitions per scenario profile")
    ap.add_argument("--fuzz", type=int, default=300, help="random valid profiles to check (0 = skip)")
    ap.add_argument("--seed", type=int, default=42)
    return ap.parse_args(argv if argv is not None else [])


def main(argv: list[str] | None = None) -> int:
    """Scenario tests + fuzz + latency + session round trip. 0 = PASS, 1 = FAIL, 78 = no bundle DB."""
    args = _parse(argv)
    W = C.WORKER
    if not DB_PATH.exists():
        print(f"{DB_PATH} not found: WORKER {C.INTEGRATOR} must run `python run.py bundle` first")
        return 78
    t0 = time.perf_counter()
    load_db()
    load_ms = (time.perf_counter() - t0) * 1000
    cache = _CACHE
    V = cache["variants"]
    print(f"[phase3] {METHOD} | WORKER {W}: {len(V)} variants / {len(cache['policy_ids'])} policies in memory "
          f"({load_ms:.0f} ms), catalogue {str(cache['catalogue_version'])[:12]}")

    tests, problems_all, rows = scenario_tests(), [], []
    for name, prof, extra, note in tests:
        res = hard_filter(prof)
        probs = mandatory_violations(prof, res) + log_violations(res) + extra(prof, res)
        problems_all += [f"{name}: {p}" for p in probs]
        rows.append({"test": name, "age": prof.age, "purposes": prof.purposes,
                     "suggested_term": res.normalized["suggested_term"],
                     "protection_need_bdt": res.normalized["protection_need_bdt"],
                     "mandatory_pass": res.n_mandatory_pass, "eligible": res.eligible_ids,
                     "unverified": res.unverified_ids, "relaxed": res.relaxed_rules,
                     "mandatory_violations": len(mandatory_violations(prof, res)),
                     "result": "PASS" if not probs else "FAIL", "problems": probs, "note": note})
        print(f"[phase3] {name:<28} {'PASS' if not probs else 'FAIL'}  mand-pass {res.n_mandatory_pass:>2}  "
              f"eligible {len(res.eligible_ids):>2}  unverified {len(res.unverified_ids):>2}  "
              f"term {res.normalized['suggested_term']:>2}  need {res.normalized['protection_need_bdt']:>11,}  "
              f"relaxed {res.relaxed_rules or '-'}")
        for p in probs:
            print(f"           ! {p}")
        if note:
            print(f"           note: {note}")

    fz = fuzz(args.fuzz, args.seed) if args.fuzz > 0 else None
    if fz:
        problems_all += fz["problems"]
        print(f"[phase3] fuzz: {fz['profiles']} random profiles, {fz['n_problems']} problems, "
              f"relaxation rate {fz['relaxation_rate']:.0%}, zero-result rate {fz['zero_result_rate']:.0%}, "
              f"mean kept {fz['kept_mean']}: {'PASS' if not fz['n_problems'] else 'FAIL'}")

    times = sorted(hard_filter(prof).elapsed_ms for _, prof, _, _ in tests for _ in range(max(1, args.bench)))
    p50, p95, mx = statistics.median(times), times[int(0.95 * (len(times) - 1))], times[-1]
    bench_ok = p95 < TARGET_MS
    if not bench_ok:
        problems_all.append(f"latency p95 {p95:.1f} ms >= {TARGET_MS} ms")
    print(f"[phase3] hard_filter latency over {len(times)} runs: p50 {p50:.2f} ms, p95 {p95:.2f} ms, "
          f"max {mx:.2f} ms (target < {TARGET_MS:.0f} ms): {'PASS' if bench_ok else 'FAIL'}")

    sess_root = C.LOCAL_DIR / "phase3_selftest_sessions"
    prof0 = tests[1][1]
    res0 = hard_filter(prof0)
    sid = save_session(prof0, res0, root=sess_root)
    back = load_session(sid, root=sess_root)
    rt_ok = (back["profile"] == prof0 and back["result"].eligible_ids == res0.eligible_ids
             and back["result"].relaxed_rules == res0.relaxed_rules
             and len(back["result"].decision_log) == len(res0.decision_log))
    leak_ok = False
    try:
        UserProfile(**_base(name="x", phone="01711111111"))
    except ValueError:
        leak_ok = True
    if not rt_ok:
        problems_all.append("save_session/load_session round trip differs")
    if not leak_ok:
        problems_all.append("UserProfile accepted name/phone fields")
    print(f"[phase3] session round trip {sid[:8]}: {'PASS' if rt_ok else 'FAIL'}; "
          f"name/phone fields rejected: {'PASS' if leak_ok else 'FAIL'}")

    status = "PASS" if not problems_all else "FAIL"
    nulls = {c: sorted({v['policy_id'] for v in V.values() if v.get(c) is None})
             for c in ("min_entry_age", "max_entry_age", "max_maturity_age", "min_term_yrs", "is_islamic",
                       "payment_modes", "max_sum_assured_bdt", "policy_type")}
    no_premium = sorted({v["policy_id"] for v in V.values()
                         if premium_estimate(v, 30, DEFAULT_TERM)["basis"] == "unknown"})
    report = {"worker": W, "profile": C.PROFILE, "status": status, "method": METHOD,
              "catalogue_version": cache["catalogue_version"], "tests": rows, "fuzz": fz,
              "latency_ms": {"runs": len(times), "p50": round(p50, 3), "p95": round(p95, 3), "max": round(mx, 3),
                             "target": TARGET_MS, "db_load_ms": round(load_ms, 1)},
              "session_roundtrip": rt_ok, "null_policy_ids": nulls, "premium_unknown_at_age30": no_premium,
              "problems": problems_all, "created_at": C.now_iso()}
    out = C.MY_WORKER_DIR / PHASE3 / "selftest.json"
    C.atomic_write_json(out, report)

    rel = lambda p: str(Path(p).relative_to(C.ROOT)) if str(p).startswith(str(C.ROOT)) else str(p)  # noqa: E731
    known = [
        "gender is not asked: rate-table premiums use the lower of the male/female yearly rate",
        f"premium unknown (no rate row, no stated minimum) at age 30: {no_premium or 'none'}",
        f"is_islamic NULL: {nulls['is_islamic'] or 'none'} (islamic_pref=yes keeps them as unknown:islamic)",
        f"max_entry_age NULL: {nulls['max_entry_age'] or 'none'} -> can only ever be unverified_ids",
        f"max_sum_assured_bdt NULL: {len(nulls['max_sum_assured_bdt'])} policies -> cover_capacity mostly unknown",
        "constants (retirement age, independence age, real rate, 10% premium guide) are documented assumptions",
    ] + [f"age 66: {r['unverified']} kept as unverified (age limits not stated)" for r in rows
         if r["test"].startswith("age 66") and r["unverified"]]
    C.print_handoff("PHASE 3", status,
                    outputs={"selftest": rel(out), "sessions": f"{rel(C.SESSIONS_DIR)}/<uuid4>/"},
                    counts={t["test"]: f"{t['result']} eligible={len(t['eligible'])} "
                                       f"unverified={len(t['unverified'])} relaxed={t['relaxed'] or '-'}"
                            for t in rows} | {"fuzz problems": fz["n_problems"] if fz else "skipped",
                                              "latency p95 ms": f"{p95:.2f}"},
                    notes=problems_all[:10] or None,
                    next_step="" if status == "PASS" else "fix the problems above, then rerun: python run.py phase3")
    handoff.write_handoff(3, {
        "Status": f"{status} (profile {C.PROFILE}; method {METHOD})",
        "Schema version": f"catalogue_version {cache['catalogue_version']}; reads {rel(DB_PATH)} (in-memory copy)",
        "Files written": [rel(out), f"{rel(C.SESSIONS_DIR)}/<uuid4>/profile.json, filter_log.csv, "
                                    f"filter_result.json (by save_session)"],
        "Functions exposed": ["phase3_filter.UserProfile (Pydantic v2, extra=forbid)",
                              "phase3_filter.normalize(profile) -> dict (term rule, need breakdown, flags)",
                              "phase3_filter.hard_filter(profile) -> FilterResult (fit_scores, decision_log)",
                              "phase3_filter.need_document(profile) -> 11-heading ideal-policy text",
                              "phase3_filter.semantic_scores(result, profile), rank(result, semantic)",
                              "phase3_filter.save_session(profile, result) -> session_id; load_session(id)"],
        "Counts": {t["test"]: {"eligible": len(t["eligible"]), "unverified": len(t["unverified"]),
                               "relaxed": t["relaxed"], "mandatory violations": t["mandatory_violations"]}
                   for t in rows} | ({"fuzz": {k: fz[k] for k in ("profiles", "n_problems", "relaxation_rate",
                                                                  "zero_result_rate", "kept_mean")}} if fz else {}),
        "Model IDs": {"llm": "none (Phase 3 makes no Gemini calls)",
                      "embed (optional semantic_scores)": "BAAI/bge-m3 at the bundle revision"},
        "Tests": [f"{t['test']}: {t['result']}" for t in rows]
                 + [f"zero mandatory violations (scenarios): "
                    f"{'PASS' if all(t['mandatory_violations'] == 0 for t in rows) else 'FAIL'}",
                    f"fuzz {fz['profiles']} profiles: {'PASS' if not fz['n_problems'] else 'FAIL'}" if fz else "fuzz: skipped",
                    f"latency p50 {p50:.2f} / p95 {p95:.2f} / max {mx:.2f} ms < {TARGET_MS:.0f}: "
                    f"{'PASS' if bench_ok else 'FAIL'}",
                    f"session round trip: {'PASS' if rt_ok else 'FAIL'}"],
        "Known unknowns": known + problems_all[:10],
        "Next phase must not assume": [
            "unverified_ids are confirmed eligible: a mandatory field is NULL, show 'confirm with insurer'",
            "a premium_estimate is a quote: it is the cheapest allowed policy (min SA), or the stated minimum",
            "relaxed_rules empty means every preference matched: check soft_flags 'unknown:' entries too",
            "fit_score is a filter-agreement score, not a suitability judgement by an expert",
            "need_document is deterministic; if Phase 4 uses HyDE, embed both with the same model and revision",
        ],
    }, worker=W)
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
