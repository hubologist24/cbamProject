"""
Deterministic CBAM embedded-emissions calculation engine.

PURE MODULE: no database, no network, no LLM, no clock. Same inputs -> byte-identical outputs.
All regulatory parameters come in through `RuleSet` (loaded by the caller from the versioned
`regulatory_rules` table) and `DefaultValue` rows (from `emission_factors`). Nothing legal is
hardcoded here; the engine only encodes the *shape* of the CBAM calculation method:

    SEE(good) = own attributed direct emissions/t + sum(precursor mass/t * SEE(precursor))
    counted SEE = direct SEE + (indirect SEE if the sector's indirect emissions are in scope)
    embedded emissions = counted SEE * quantity

VERIFY against current CBAM Regulation (EU) 2023/956 (as amended by Reg. (EU) 2025/2083) and
Implementing Regulation on calculation methods / default values before any demo or pilot.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Iterable

ZERO = Decimal("0")
HUNDRED = Decimal("100")


# --------------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------------
def dec(x: Any) -> Decimal | None:
    if x is None or x == "":
        return None
    if isinstance(x, Decimal):
        return x
    return Decimal(str(x))


def q4(x: Decimal | None) -> Decimal | None:
    return None if x is None else x.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def q2(x: Decimal | None) -> Decimal | None:
    return None if x is None else x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def norm_cn(cn: str) -> str:
    return "".join(ch for ch in str(cn) if ch.isdigit())


def period_start(period: str) -> date:
    """'2026-Q2' -> 2026-04-01, '2026' -> 2026-01-01."""
    p = period.strip().upper()
    if "-Q" in p:
        y, qn = p.split("-Q")
        return date(int(y), (int(qn) - 1) * 3 + 1, 1)
    return date(int(p[:4]), 1, 1)


def period_year(period: str) -> int:
    return int(period.strip()[:4])


def _jsonable(o: Any, num: bool = False) -> Any:
    """num=False: Decimals as exact strings (used for hashing). num=True: JSON numbers (API/presentation)."""
    if isinstance(o, Decimal):
        if num:
            return float(o)
        return format(o.normalize(), "f") if o == o.to_integral() else str(o)
    if isinstance(o, date):
        return o.isoformat()
    if isinstance(o, (list, tuple)):
        return [_jsonable(i, num) for i in o]
    if isinstance(o, dict):
        return {str(k): _jsonable(v, num) for k, v in o.items()}
    if hasattr(o, "__dataclass_fields__"):
        return {k: _jsonable(getattr(o, k), num) for k in o.__dataclass_fields__}
    return o


def canonical_hash(obj: Any) -> str:
    blob = json.dumps(_jsonable(obj), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


# --------------------------------------------------------------------------------------------
# inputs
# --------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class RuleVersion:
    key: str
    version: str
    effective_from: date
    value: dict


class MissingRule(Exception):
    pass


class RuleSet:
    """Effective-dated rule lookup. For a given date, the latest version whose effective_from
    is on/before that date wins. This is how transitional vs definitive regimes coexist."""

    def __init__(self, rules: Iterable[RuleVersion]):
        self._rules: dict[str, list[RuleVersion]] = {}
        for r in rules:
            self._rules.setdefault(r.key, []).append(r)
        for k in self._rules:
            self._rules[k].sort(key=lambda r: (r.effective_from, r.version))

    def get(self, key: str, on: date) -> RuleVersion:
        candidates = [r for r in self._rules.get(key, []) if r.effective_from <= on]
        if not candidates:
            raise MissingRule(f"No rule '{key}' effective on {on.isoformat()}")
        return candidates[-1]

    def get_optional(self, key: str, on: date) -> RuleVersion | None:
        try:
            return self.get(key, on)
        except MissingRule:
            return None


@dataclass(frozen=True)
class GoodsLine:
    id: int
    cn_code: str
    quantity_t: Decimal
    period: str
    installation_id: int | None
    origin_country: str

    def __post_init__(self):
        object.__setattr__(self, "quantity_t", dec(self.quantity_t))


@dataclass(frozen=True)
class PrecursorInput:
    cn_code: str
    mass_per_t: Decimal  # tonnes of precursor consumed per tonne of the complex good
    direct_see: Decimal | None = None
    indirect_see: Decimal | None = None
    third_party_verified: bool = False
    origin_country: str | None = None

    def __post_init__(self):
        for f in ("mass_per_t", "direct_see", "indirect_see"):
            object.__setattr__(self, f, dec(getattr(self, f)))


@dataclass(frozen=True)
class Submission:
    id: int
    installation_id: int
    cn_code: str
    period: str  # quarter ('2026-Q2') or reporting year ('2026')
    direct_see: Decimal | None  # attributed own direct emissions, tCO2e / t good (excl. precursors)
    indirect_see: Decimal | None
    status: str  # 'approved' | 'pending_review' | 'rejected'
    third_party_verified: bool
    precursors: tuple[PrecursorInput, ...] = ()
    carbon_price_paid_eur_per_tco2e: Decimal = ZERO
    verifier: str | None = None

    def __post_init__(self):
        for f in ("direct_see", "indirect_see", "carbon_price_paid_eur_per_tco2e"):
            object.__setattr__(self, f, dec(getattr(self, f)))
        object.__setattr__(self, "precursors", tuple(self.precursors))


@dataclass(frozen=True)
class DefaultValue:
    id: int
    cn_code: str  # prefix
    country: str | None  # None = applies to any origin
    direct_see: Decimal
    indirect_see: Decimal
    version: str

    def __post_init__(self):
        object.__setattr__(self, "direct_see", dec(self.direct_see))
        object.__setattr__(self, "indirect_see", dec(self.indirect_see))


# --------------------------------------------------------------------------------------------
# outputs
# --------------------------------------------------------------------------------------------
@dataclass
class Flag:
    code: str
    severity: str  # 'info' | 'warning' | 'error'
    message: str


@dataclass
class LineResult:
    goods_id: int
    period: str
    cn_code: str
    sector: str | None
    quantity_t: Decimal
    installation_id: int | None
    origin_country: str
    source: str  # 'actual' | 'mixed' | 'default' | 'not_covered' | 'error'
    rag: str  # 'green' | 'yellow' | 'red' | 'grey'
    direct_see: Decimal | None = None
    indirect_see: Decimal | None = None
    indirect_in_scope: bool = False
    counted_see: Decimal | None = None
    embedded_direct_t: Decimal = ZERO
    embedded_indirect_t: Decimal = ZERO
    counted_emissions_t: Decimal = ZERO
    carbon_price_paid_eur: Decimal = ZERO
    flags: list[Flag] = field(default_factory=list)
    provenance: dict = field(default_factory=dict)
    rules_applied: dict = field(default_factory=dict)


@dataclass
class CalcResult:
    engine_version: str
    lines: list[LineResult]
    by_cn: list[dict]
    totals: dict
    input_hash: str
    output_hash: str = ""

    def to_dict(self) -> dict:
        return _jsonable(self, num=True)


ENGINE_VERSION = "cbam-calc-1.0.0"
_SEVERITY_RANK = {"info": 0, "warning": 1, "error": 2}


# --------------------------------------------------------------------------------------------
# rule interpretation
# --------------------------------------------------------------------------------------------
def classify(cn_code: str, covered: dict) -> str | None:
    """Longest-prefix match over Annex I includes; a longer exclusion prefix wins over an include."""
    cn = norm_cn(cn_code)
    best_sector, best_len = None, -1
    for sector, spec in covered.get("sectors", {}).items():
        for inc in spec.get("include", []):
            p = norm_cn(inc)
            if cn.startswith(p) and len(p) > best_len:
                excluded = any(
                    cn.startswith(norm_cn(ex)) and len(norm_cn(ex)) >= len(p)
                    for ex in spec.get("exclude", [])
                )
                if not excluded:
                    best_sector, best_len = sector, len(p)
    return best_sector


def find_default(cn_code: str, country: str | None, defaults: Iterable[DefaultValue]) -> DefaultValue | None:
    """Country-specific value beats global; then longest CN prefix; then latest version."""
    cn = norm_cn(cn_code)
    best, best_key = None, None
    for d in defaults:
        p = norm_cn(d.cn_code)
        if not cn.startswith(p):
            continue
        if d.country is not None and d.country != country:
            continue
        key = (1 if d.country is not None else 0, len(p), d.version)
        if best_key is None or key > best_key:
            best, best_key = d, key
    return best


def markup_pct(markup_rule: dict, sector: str, year: int) -> Decimal:
    y = str(year)
    sector_over = markup_rule.get("sector_overrides", {}).get(sector, {})
    if y in sector_over:
        return dec(sector_over[y])
    by_year = markup_rule.get("by_year", {})
    if y in by_year:
        return dec(by_year[y])
    if by_year:  # beyond the last listed year, the last listed value persists
        last = max(by_year, key=int)
        if year > int(last):
            return dec(by_year[last])
    return dec(markup_rule.get("default_pct", 0))


def _match_submission(line: GoodsLine, subs: list[Submission], status: str) -> Submission | None:
    """Exact quarter match beats a reporting-year submission. Latest id wins ties."""
    cn = norm_cn(line.cn_code)
    year = str(period_year(line.period))
    cands = [
        s for s in subs
        if s.status == status and s.installation_id == line.installation_id and norm_cn(s.cn_code) == cn
        and (s.period == line.period or s.period == year)
    ]
    if not cands:
        return None
    cands.sort(key=lambda s: (1 if s.period == line.period else 0, s.id))
    return cands[-1]


# --------------------------------------------------------------------------------------------
# core calculation
# --------------------------------------------------------------------------------------------
def calculate_line(
    line: GoodsLine,
    submissions: list[Submission],
    defaults: list[DefaultValue],
    rules: RuleSet,
) -> LineResult:
    on = period_start(line.period)
    year = period_year(line.period)
    qty = dec(line.quantity_t) or ZERO

    covered_r = rules.get("cbam.covered_goods", on)
    applied = {covered_r.key: covered_r.version}
    sector = classify(line.cn_code, covered_r.value)
    res = LineResult(
        goods_id=line.id, period=line.period, cn_code=line.cn_code, sector=sector, quantity_t=qty,
        installation_id=line.installation_id, origin_country=line.origin_country,
        source="not_covered", rag="grey",
    )
    res.rules_applied = applied
    if sector is None:
        res.flags.append(Flag("NOT_COVERED", "info", f"CN {line.cn_code} is not an Annex I CBAM good"))
        return res

    scope_r = rules.get("cbam.indirect_emissions_scope", on)
    req_r = rules.get("cbam.actual_data_requirements", on)
    markup_r = rules.get("cbam.default_value_markup", on)
    complex_r = rules.get("cbam.complex_goods", on)
    plaus_r = rules.get_optional("cbam.plausibility", on)
    for r in (scope_r, req_r, markup_r, complex_r) + ((plaus_r,) if plaus_r else ()):
        applied[r.key] = r.version

    indirect_in_scope = bool(scope_r.value.get(sector, False))
    require_verif = bool(req_r.value.get("require_third_party_verification", False))
    mk = markup_pct(markup_r.value, sector, year)
    mk_factor = Decimal(1) + mk / HUNDRED
    res.indirect_in_scope = indirect_in_scope

    if qty == ZERO:
        res.flags.append(Flag("ZERO_QUANTITY", "info", "Zero quantity imported in period; no embedded emissions"))

    if _match_submission(line, submissions, "pending_review"):
        res.flags.append(Flag("PENDING_REVIEW_IGNORED", "warning",
                              "Supplier data awaiting human verification is NOT used in calculations"))

    default = find_default(line.cn_code, line.origin_country, defaults)

    def use_default(reason_flag: Flag | None) -> LineResult:
        if reason_flag:
            res.flags.append(reason_flag)
        if default is None:
            res.source, res.rag = "error", "red"
            res.flags.append(Flag("NO_DEFAULT_VALUE", "error",
                                  f"No actual data and no default value configured for CN {line.cn_code}"))
            return res
        res.direct_see = default.direct_see * mk_factor
        res.indirect_see = default.indirect_see * mk_factor
        res.source, res.rag = "default", "red"
        ref = f"emission_factors#{default.id} v{default.version}" + (f" (+{mk}% markup)" if mk else "")
        res.provenance = {
            "direct_see": {"source": "default", "ref": ref},
            "indirect_see": {"source": "default", "ref": ref},
        }
        res.flags.append(Flag("DEFAULT_VALUE_USED", "warning",
                              f"Default value used{f' with {mk}% markup' if mk else ''} - supplier actual data needed"))
        return res

    sub = _match_submission(line, submissions, "approved")
    if sub is None:
        _finish(use_default(None), qty)
        return res
    if require_verif and not sub.third_party_verified:
        _finish(use_default(Flag("UNVERIFIED_ACTUAL_IGNORED", "warning",
                                 f"Submission #{sub.id} lacks accredited-verifier verification; "
                                 "definitive regime requires verified actual data")), qty)
        return res
    if sub.direct_see is None:
        _finish(use_default(Flag("INCOMPLETE_SUBMISSION", "warning",
                                 f"Submission #{sub.id} has no direct emissions value")), qty)
        return res

    # complex goods: every expected precursor must be declared, else the own-process SEE is meaningless
    expected = []
    cn = norm_cn(line.cn_code)
    for prefix, spec in complex_r.value.items():
        if cn.startswith(norm_cn(prefix)):
            expected = [norm_cn(p) for p in spec.get("precursors", [])]
    declared = {norm_cn(p.cn_code): p for p in sub.precursors}
    missing = [p for p in expected if not any(d.startswith(p) for d in declared)]
    if missing:
        _finish(use_default(Flag("INCOMPLETE_COMPLEX_GOOD", "warning",
                                 f"Complex good: precursor(s) {', '.join(missing)} not declared in submission "
                                 f"#{sub.id}; whole-good default applied")), qty)
        return res

    direct = sub.direct_see
    prov = {"direct_see_own_process": {"source": "actual", "ref": f"emissions_submissions#{sub.id}",
                                       "verifier": sub.verifier}}
    any_default = False
    if sub.indirect_see is not None:
        indirect = sub.indirect_see
        prov["indirect_see_own_process"] = {"source": "actual", "ref": f"emissions_submissions#{sub.id}"}
    else:
        dv = default
        indirect = (dv.indirect_see * mk_factor) if dv else ZERO
        if indirect_in_scope:
            any_default = True
            res.flags.append(Flag("INDIRECT_DEFAULT_USED", "warning",
                                  "Indirect emissions not reported; default indirect value applied"))
        prov["indirect_see_own_process"] = {
            "source": "default" if dv else "missing",
            "ref": f"emission_factors#{dv.id} v{dv.version}" if dv else None,
        }

    prec_prov = []
    for p in sub.precursors:
        p_country = p.origin_country or line.origin_country
        p_ok = p.direct_see is not None and (p.third_party_verified or not require_verif)
        if p_ok:
            p_dir = p.direct_see
            p_ind = p.indirect_see if p.indirect_see is not None else ZERO
            src, ref = "actual", f"emissions_submissions#{sub.id}/precursor:{p.cn_code}"
        else:
            p_def = find_default(p.cn_code, p_country, defaults)
            p_sector = classify(p.cn_code, covered_r.value) or sector
            p_mk = Decimal(1) + markup_pct(markup_r.value, p_sector, year) / HUNDRED
            if p_def is None:
                res.flags.append(Flag("NO_DEFAULT_VALUE", "error", f"No default value for precursor {p.cn_code}"))
                res.source, res.rag = "error", "red"
                return res
            p_dir, p_ind = p_def.direct_see * p_mk, p_def.indirect_see * p_mk
            src, ref = "default", f"emission_factors#{p_def.id} v{p_def.version}"
            any_default = True
            why = "not reported" if p.direct_see is None else "not third-party verified"
            res.flags.append(Flag("PRECURSOR_DEFAULT_USED", "warning",
                                  f"Precursor {p.cn_code} SEE {why}; default value applied"))
        direct += p.mass_per_t * p_dir
        indirect += p.mass_per_t * p_ind
        prec_prov.append({"cn_code": p.cn_code, "mass_per_t": p.mass_per_t, "direct_see": q4(p_dir),
                          "indirect_see": q4(p_ind), "source": src, "ref": ref})
    if prec_prov:
        prov["precursors"] = prec_prov

    res.direct_see, res.indirect_see = direct, indirect
    res.source = "mixed" if any_default else "actual"
    res.rag = "yellow" if any_default else "green"
    res.provenance = prov
    res.carbon_price_paid_eur = q2(dec(sub.carbon_price_paid_eur_per_tco2e) * direct * qty)

    if plaus_r and default is not None and default.direct_see > ZERO:
        max_dev = dec(plaus_r.value.get("max_deviation_from_default_pct", 0))
        dev = abs(direct - default.direct_see) / default.direct_see * HUNDRED
        if max_dev and dev > max_dev:
            res.flags.append(Flag("PLAUSIBILITY_DEVIATION", "warning",
                                  f"Actual direct SEE deviates {q2(dev)}% from default (threshold {max_dev}%) - "
                                  "check before sign-off"))
    _finish(res, qty)
    return res


def _finish(res: LineResult, qty: Decimal) -> None:
    if res.direct_see is None:
        return
    counted_indirect = (res.indirect_see or ZERO) if res.indirect_in_scope else ZERO
    res.counted_see = res.direct_see + counted_indirect
    res.embedded_direct_t = res.direct_see * qty
    res.embedded_indirect_t = (res.indirect_see or ZERO) * qty
    res.counted_emissions_t = res.counted_see * qty
    if res.rag == "green" and any(f.code == "PENDING_REVIEW_IGNORED" for f in res.flags):
        res.rag = "yellow"
    # round for presentation only after all arithmetic is done
    res.direct_see, res.indirect_see, res.counted_see = q4(res.direct_see), q4(res.indirect_see), q4(res.counted_see)
    res.embedded_direct_t = q4(res.embedded_direct_t)
    res.embedded_indirect_t = q4(res.embedded_indirect_t)
    res.counted_emissions_t = q4(res.counted_emissions_t)


def _aggregate(lines: list[LineResult]) -> list[dict]:
    groups: dict[tuple[str, str], list[LineResult]] = {}
    for l in lines:
        groups.setdefault((l.period, norm_cn(l.cn_code)), []).append(l)
    out = []
    rag_rank = {"grey": 0, "green": 1, "yellow": 2, "red": 3}
    for (period, cn), ls in sorted(groups.items()):
        qty = sum((l.quantity_t for l in ls), ZERO)
        counted = sum((l.counted_emissions_t for l in ls), ZERO)
        sources = {l.source for l in ls}
        source = sources.pop() if len(sources) == 1 else "mixed"
        out.append({
            "period": period, "cn_code": ls[0].cn_code, "sector": ls[0].sector,
            "quantity_t": q4(qty), "counted_emissions_t": q4(counted),
            "weighted_see": q4(counted / qty) if qty else ZERO,
            "embedded_direct_t": q4(sum((l.embedded_direct_t for l in ls), ZERO)),
            "embedded_indirect_t": q4(sum((l.embedded_indirect_t for l in ls), ZERO)),
            "source": source, "rag": max((l.rag for l in ls), key=lambda r: rag_rank[r]),
            "line_count": len(ls),
        })
    return out


def calculate(
    lines: list[GoodsLine],
    submissions: list[Submission],
    defaults: list[DefaultValue],
    rules: RuleSet,
) -> CalcResult:
    lines = sorted(lines, key=lambda l: (l.period, norm_cn(l.cn_code), l.id))
    subs = sorted(submissions, key=lambda s: s.id)
    defs = sorted(defaults, key=lambda d: d.id)
    input_hash = canonical_hash({"lines": lines, "submissions": subs, "defaults": defs,
                                 "rules": sorted(((r.key, r.version) for rs in rules._rules.values() for r in rs)),
                                 "engine": ENGINE_VERSION})
    results = [calculate_line(l, subs, defs, rules) for l in lines]
    by_cn = _aggregate(results)
    covered = [r for r in results if r.source != "not_covered"]
    rag_counts = {k: sum(1 for r in results if r.rag == k) for k in ("green", "yellow", "red", "grey")}
    totals = {
        "quantity_t": q4(sum((r.quantity_t for r in covered), ZERO)),
        "counted_emissions_t": q4(sum((r.counted_emissions_t for r in covered), ZERO)),
        "embedded_direct_t": q4(sum((r.embedded_direct_t for r in covered), ZERO)),
        "embedded_indirect_t": q4(sum((r.embedded_indirect_t for r in covered), ZERO)),
        "share_actual_pct": q2(
            sum((r.counted_emissions_t for r in covered if r.source == "actual"), ZERO)
            / sum((r.counted_emissions_t for r in covered), ZERO) * HUNDRED
        ) if any(r.counted_emissions_t for r in covered) else ZERO,
        "rag_counts": rag_counts,
        "error_count": sum(1 for r in results for f in r.flags if f.severity == "error"),
    }
    out = CalcResult(ENGINE_VERSION, results, by_cn, totals, input_hash)
    out.output_hash = canonical_hash({"lines": results, "by_cn": by_cn, "totals": totals})
    return out


# --------------------------------------------------------------------------------------------
# certificate obligation & cost simulation (still deterministic; price series is an input)
# --------------------------------------------------------------------------------------------
def annual_obligation(lines: list[LineResult], rules: RuleSet, year: int) -> dict:
    """Indicative certificate obligation for one calendar year of imports.

    certificates_gross = counted emissions * phase-in % (proxy for the free-allocation
    adjustment of Art. 31; VERIFY: the legal adjustment uses product benchmarks x CBAM factor).
    De minimis: importers below the annual mass threshold have no obligation.
    """
    on = date(year, 1, 1)
    yl = [l for l in lines if period_year(l.period) == year and l.source != "not_covered"]
    dm_r = rules.get_optional("cbam.de_minimis", on)
    ph_r = rules.get("cbam.obligation_phase_in", on)
    applied = {ph_r.key: ph_r.version}
    excluded = set()
    threshold = None
    if dm_r:
        applied[dm_r.key] = dm_r.version
        threshold = dec(dm_r.value.get("annual_mass_threshold_t"))
        excluded = set(dm_r.value.get("excluded_sectors", []))
    mass = sum((l.quantity_t for l in yl if l.sector not in excluded), ZERO)
    counted = sum((l.counted_emissions_t for l in yl), ZERO)
    phase = dec(ph_r.value.get("by_year", {}).get(str(year), 100))
    exempt = threshold is not None and mass < threshold
    gross = ZERO if exempt else counted * phase / HUNDRED
    paid = ZERO if exempt else sum((l.carbon_price_paid_eur for l in yl), ZERO) * phase / HUNDRED
    return {
        "year": year, "annual_mass_t": q4(mass), "de_minimis_threshold_t": threshold,
        "de_minimis_exempt": exempt, "counted_emissions_t": q4(counted), "phase_in_pct": phase,
        "certificates_gross": q4(gross), "carbon_price_paid_deduction_eur": q2(paid),
        "rules_applied": applied,
    }


def simulate_costs(
    annual_counted_tco2e: Decimal,
    carbon_price_paid_eur: Decimal,
    price_by_year: dict[int, Decimal],
    rules: RuleSet,
    years: list[int],
    price_multipliers: dict[str, Decimal] | None = None,
) -> list[dict]:
    """Project certificate cost per year assuming constant import volumes/intensity.
    certificates_net = gross - (carbon price paid abroad, scaled by phase-in) / certificate price."""
    price_multipliers = price_multipliers or {"base": Decimal(1)}
    rows = []
    for y in years:
        ph_r = rules.get("cbam.obligation_phase_in", date(y, 1, 1))
        phase = dec(ph_r.value.get("by_year", {}).get(str(y), 100))
        gross = dec(annual_counted_tco2e) * phase / HUNDRED
        row = {"year": y, "phase_in_pct": phase, "certificates_gross": q2(gross)}
        for name, m in price_multipliers.items():
            price = dec(price_by_year[y]) * m
            deduction = (dec(carbon_price_paid_eur) * phase / HUNDRED / price) if price else ZERO
            net = max(gross - deduction, ZERO)
            row[name] = {"price_eur": q2(price), "certificates_net": q2(net), "cost_eur": q2(net * price)}
        rows.append(row)
    return rows
