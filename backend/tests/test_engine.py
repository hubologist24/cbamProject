"""Unit tests for the deterministic CBAM calculation engine.

Rules are loaded from the SAME seed file the database uses (seed_data/rules.json), so these tests
also guard the shipped configuration. Default values are defined inline for exact arithmetic.
"""
import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from app.calc.engine import (
    DefaultValue, GoodsLine, PrecursorInput, RuleSet, RuleVersion, Submission,
    annual_obligation, calculate, calculate_line, classify, find_default, simulate_costs,
)

RULES_FILE = Path(__file__).resolve().parents[1] / "seed_data" / "rules.json"


def load_rules(extra: list[RuleVersion] | None = None) -> RuleSet:
    raw = json.loads(RULES_FILE.read_text())["rules"]
    rv = [RuleVersion(r["rule_key"], r["version"], date.fromisoformat(r["effective_from"]), r["value"]) for r in raw]
    return RuleSet(rv + (extra or []))


RULES = load_rules()
DEFAULTS = [
    DefaultValue(1, "7208", None, D("2.00"), D("0.30"), "t1"),
    DefaultValue(2, "7208", "CN", D("2.40"), D("0.50"), "t1"),
    DefaultValue(3, "7306", None, D("2.20"), D("0.40"), "t1"),
    DefaultValue(4, "7601", None, D("1.80"), D("10.00"), "t1"),
    DefaultValue(5, "7604", None, D("2.00"), D("11.00"), "t1"),
    DefaultValue(6, "2523", None, D("0.80"), D("0.10"), "t1"),
    DefaultValue(7, "3102", None, D("2.50"), D("0.20"), "t1"),
]


def line(id=1, cn="72085120", qty="1000", period="2026-Q2", inst=10, country="TR"):
    return GoodsLine(id, cn, D(qty), period, inst, country)


def sub(id=100, inst=10, cn="72085120", period="2026", direct="1.50", indirect="0.25",
        status="approved", verified=True, precursors=(), carbon_price="0"):
    return Submission(id, inst, cn, period, None if direct is None else D(direct),
                      None if indirect is None else D(indirect), status, verified, tuple(precursors), D(carbon_price),
                      "TÜV Demo Verifier")


def codes(res):
    return {f.code for f in res.flags}


# ---- 1. simple good, verified actual data ------------------------------------------------------
def test_simple_good_verified_actual():
    r = calculate_line(line(), [sub()], DEFAULTS, RULES)
    assert r.source == "actual" and r.rag == "green"
    assert r.direct_see == D("1.5000")
    # definitive regime: steel indirect tracked but NOT counted
    assert r.indirect_in_scope is False
    assert r.counted_see == D("1.5000")
    assert r.counted_emissions_t == D("1500.0000")
    assert r.embedded_indirect_t == D("250.0000")
    assert r.provenance["direct_see_own_process"]["ref"] == "emissions_submissions#100"


# ---- 2. missing data -> default value with 2026 markup (10%) -----------------------------------
def test_missing_data_falls_back_to_default_with_markup():
    r = calculate_line(line(), [], DEFAULTS, RULES)
    assert r.source == "default" and r.rag == "red"
    assert r.direct_see == D("2.2000")  # 2.00 * 1.10
    assert "DEFAULT_VALUE_USED" in codes(r)
    assert "+10% markup" in r.provenance["direct_see"]["ref"]


# ---- 3. markup increases by year ---------------------------------------------------------------
def test_default_markup_progresses_by_year_and_persists_after_last_year():
    r27 = calculate_line(line(period="2027-Q1"), [], DEFAULTS, RULES)
    r30 = calculate_line(line(period="2030-Q1"), [], DEFAULTS, RULES)
    assert r27.direct_see == D("2.4000")  # +20%
    assert r30.direct_see == D("2.6000")  # last listed (+30%) persists


# ---- 4. unverified actual data is ignored in the definitive regime -----------------------------
def test_unverified_actual_ignored_in_definitive_regime():
    r = calculate_line(line(), [sub(verified=False)], DEFAULTS, RULES)
    assert r.source == "default"
    assert "UNVERIFIED_ACTUAL_IGNORED" in codes(r)


# ---- 5. transitional period: unverified accepted, indirect counted, no markup -------------------
def test_transitional_period_rules_apply_by_date():
    r = calculate_line(line(period="2025-Q3"), [sub(period="2025", verified=False)], DEFAULTS, RULES)
    assert r.source == "actual"
    assert r.indirect_in_scope is True
    assert r.counted_see == D("1.7500")
    assert r.rules_applied["cbam.actual_data_requirements"] == "2023.1"
    rd = calculate_line(line(period="2025-Q3"), [], DEFAULTS, RULES)
    assert rd.direct_see == D("2.0000")  # no markup in transitional


# ---- 6. data awaiting human review never enters the calculation ---------------------------------
def test_pending_review_submission_is_not_used():
    r = calculate_line(line(), [sub(status="pending_review")], DEFAULTS, RULES)
    assert r.source == "default"
    assert "PENDING_REVIEW_IGNORED" in codes(r)


def test_pending_review_alongside_approved_downgrades_to_yellow():
    r = calculate_line(line(), [sub(), sub(id=101, status="pending_review")], DEFAULTS, RULES)
    assert r.source == "actual" and r.rag == "yellow"


# ---- 7. complex good with full actual precursor data -------------------------------------------
def test_complex_good_with_actual_precursors():
    p = PrecursorInput("72085120", D("1.05"), D("1.40"), D("0.30"), True)
    r = calculate_line(line(cn="73063077"), [sub(cn="73063077", direct="0.10", indirect="0.05", precursors=[p])],
                       DEFAULTS, RULES)
    assert r.source == "actual" and r.rag == "green"
    # 0.10 + 1.05*1.40 = 1.57
    assert r.direct_see == D("1.5700")
    assert r.provenance["precursors"][0]["source"] == "actual"


# ---- 8. complex good, precursor SEE missing -> precursor default, mixed -------------------------
def test_complex_good_precursor_missing_uses_default_mixed():
    p = PrecursorInput("76011000", D("1.02"), None, None, False)
    r = calculate_line(line(cn="76042910", inst=20, country="UA"),
                       [sub(inst=20, cn="76042910", direct="0.20", indirect="0.80", precursors=[p])],
                       DEFAULTS, RULES)
    assert r.source == "mixed" and r.rag == "yellow"
    # 0.20 + 1.02 * (1.80 * 1.10) = 0.20 + 2.0196 = 2.2196
    assert r.direct_see == D("2.2196")
    assert "PRECURSOR_DEFAULT_USED" in codes(r)


# ---- 9. complex good with an undeclared precursor -> whole-good default -------------------------
def test_complex_good_without_declared_precursor_falls_back_entirely():
    r = calculate_line(line(cn="76042910", inst=20, country="UA"),
                       [sub(inst=20, cn="76042910", direct="0.20", precursors=[])], DEFAULTS, RULES)
    assert r.source == "default"
    assert "INCOMPLETE_COMPLEX_GOOD" in codes(r)
    assert r.direct_see == D("2.2000")


# ---- 10. sector-dependent indirect scope (cement counts indirect in definitive regime) ----------
def test_indirect_counted_for_cement_not_for_aluminium():
    cem = calculate_line(line(cn="25231000", country="TR"), [sub(cn="25231000", direct="0.80", indirect="0.10")],
                         DEFAULTS, RULES)
    alu = calculate_line(line(cn="76011000"), [sub(cn="76011000", direct="1.60", indirect="9.00")], DEFAULTS, RULES)
    assert cem.indirect_in_scope and cem.counted_see == D("0.9000")
    assert not alu.indirect_in_scope and alu.counted_see == D("1.6000")


# ---- 11. zero-quantity period -------------------------------------------------------------------
def test_zero_quantity_period():
    r = calculate_line(line(qty="0"), [sub()], DEFAULTS, RULES)
    assert r.counted_emissions_t == D("0")
    assert "ZERO_QUANTITY" in codes(r)
    res = calculate([line(qty="0")], [sub()], DEFAULTS, RULES)
    assert res.by_cn[0]["weighted_see"] == D("0")  # no division by zero


# ---- 12. scope classification incl. exclusions --------------------------------------------------
def test_classification_and_exclusions():
    cov = RULES.get("cbam.covered_goods", date(2026, 1, 1)).value
    assert classify("7208 51 20", cov) == "iron_steel"
    assert classify("7604 29 10", cov) == "aluminium"
    assert classify("7204 49 00", cov) is None  # ferrous scrap excluded
    assert classify("3105 60 00", cov) is None  # excluded fertiliser
    assert classify("3105 20 10", cov) == "fertilisers"
    assert classify("8471 30 00", cov) is None  # laptops


def test_non_covered_good_has_no_emissions():
    r = calculate_line(line(cn="84713000"), [], DEFAULTS, RULES)
    assert r.source == "not_covered" and r.counted_emissions_t == D("0")


# ---- 13. no default configured -> explicit error, never a silent zero ---------------------------
def test_missing_default_value_is_an_error():
    r = calculate_line(line(cn="76071111"), [], DEFAULTS, RULES)
    assert r.source == "error"
    assert "NO_DEFAULT_VALUE" in codes(r)
    res = calculate([line(cn="76071111")], [], DEFAULTS, RULES)
    assert res.totals["error_count"] == 1


# ---- 14. country-specific default beats global --------------------------------------------------
def test_country_specific_default_preferred():
    assert find_default("72085120", "CN", DEFAULTS).id == 2
    assert find_default("72085120", "TR", DEFAULTS).id == 1


# ---- 15. mixed actual/default lines aggregate per CN code ---------------------------------------
def test_mixed_actual_and_default_aggregate_per_cn():
    lines = [line(id=1, inst=10), line(id=2, inst=11, qty="500")]
    res = calculate(lines, [sub(inst=10)], DEFAULTS, RULES)
    agg = res.by_cn[0]
    assert agg["source"] == "mixed" and agg["rag"] == "red"
    # 1000*1.5 + 500*2.2 = 2600
    assert agg["counted_emissions_t"] == D("2600.0000")
    assert agg["weighted_see"] == D("1.7333")
    assert res.totals["share_actual_pct"] == D("57.69")


# ---- 16. quarter-specific submission beats annual ----------------------------------------------
def test_quarter_submission_beats_year_submission():
    r = calculate_line(line(), [sub(id=1, period="2026", direct="1.50"), sub(id=2, period="2026-Q2", direct="1.30")],
                       DEFAULTS, RULES)
    assert r.direct_see == D("1.3000")


# ---- 17. plausibility check flags but does not block --------------------------------------------
def test_plausibility_deviation_flagged():
    r = calculate_line(line(), [sub(direct="0.50")], DEFAULTS, RULES)  # 75% below default
    assert r.source == "actual"
    assert "PLAUSIBILITY_DEVIATION" in codes(r)


# ---- 18. obligation: phase-in factor and de minimis --------------------------------------------
def test_annual_obligation_phase_in_2026():
    res = calculate([line(qty="1000")], [sub()], DEFAULTS, RULES)
    ob = annual_obligation(res.lines, RULES, 2026)
    assert ob["phase_in_pct"] == D("2.5")
    assert ob["certificates_gross"] == D("37.5000")  # 1500 * 2.5%
    assert ob["de_minimis_exempt"] is False


def test_de_minimis_low_volume_importer_exempt():
    res = calculate([line(qty="30"), line(id=2, cn="76011000", qty="15")], [], DEFAULTS, RULES)
    ob = annual_obligation(res.lines, RULES, 2026)
    assert ob["annual_mass_t"] == D("45.0000")
    assert ob["de_minimis_exempt"] is True and ob["certificates_gross"] == D("0")


# ---- 19. carbon price paid in country of origin reduces certificates ---------------------------
def test_carbon_price_paid_deduction():
    res = calculate([line()], [sub(carbon_price="10")], DEFAULTS, RULES)
    l = res.lines[0]
    assert l.carbon_price_paid_eur == D("15000.00")  # 10 EUR * 1.5 t/t * 1000 t
    sim = simulate_costs(D("1500"), l.carbon_price_paid_eur, {2034: D("100")}, RULES, [2034])
    # 2034 = 100% phase-in: 1500 certs - 15000/100 = 1350
    assert sim[0]["base"]["certificates_net"] == D("1350.00")
    assert sim[0]["base"]["cost_eur"] == D("135000.00")


# ---- 20. rules-as-config: a new rule version changes the outcome without code changes ----------
def test_new_rule_version_takes_effect_without_code_change():
    amended = RuleVersion("cbam.default_value_markup", "2026.2", date(2026, 7, 1), {"by_year": {"2026": 25}})
    rules = load_rules([amended])
    q2 = calculate_line(line(period="2026-Q2"), [], DEFAULTS, rules)
    q3 = calculate_line(line(period="2026-Q3"), [], DEFAULTS, rules)
    assert q2.direct_see == D("2.2000") and q2.rules_applied["cbam.default_value_markup"] == "2026.1"
    assert q3.direct_see == D("2.5000") and q3.rules_applied["cbam.default_value_markup"] == "2026.2"


# ---- 21. fertiliser sector markup override -----------------------------------------------------
def test_fertiliser_markup_override():
    r = calculate_line(line(cn="31021010"), [], DEFAULTS, RULES)
    assert r.direct_see == D("2.5250")  # 2.50 * 1.01
    assert r.indirect_in_scope is True


# ---- 22. determinism: identical inputs -> identical hashes, independent of input order ----------
def test_determinism_and_order_independence():
    lines = [line(id=1), line(id=2, cn="76011000", inst=30, country="CN")]
    a = calculate(lines, [sub()], DEFAULTS, RULES)
    b = calculate(list(reversed(lines)), [sub()], list(reversed(DEFAULTS)), RULES)
    assert a.input_hash == b.input_hash and a.output_hash == b.output_hash
    c = calculate(lines, [sub(direct="1.51")], DEFAULTS, RULES)
    assert c.output_hash != a.output_hash


# ---- 23. incomplete submission (no direct value) -----------------------------------------------
def test_submission_without_direct_value_falls_back():
    r = calculate_line(line(), [sub(direct=None)], DEFAULTS, RULES)
    assert r.source == "default" and "INCOMPLETE_SUBMISSION" in codes(r)


# ---- 24. missing rule is a hard failure, never a guess -----------------------------------------
def test_missing_rule_raises():
    from app.calc.engine import MissingRule
    with pytest.raises(MissingRule):
        calculate_line(line(period="2020-Q1"), [], DEFAULTS, RULES)
