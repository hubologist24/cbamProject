"""Glue between the database and the pure calc engine. Every calculation run is audit-logged with
its input hash, output hash and the rule versions applied."""
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .calc import engine as E
from .models import (
    CertificateSimulation, EmissionFactor, EmissionsSubmission, Good, Installation, RegulatoryRule, Supplier,
)
from .pricing import MockPriceFeed


def load_rules(db: Session) -> E.RuleSet:
    rows = db.execute(select(RegulatoryRule)).scalars()
    return E.RuleSet(E.RuleVersion(r.rule_key, r.version, r.effective_from, r.value) for r in rows)


def load_defaults(db: Session) -> list[E.DefaultValue]:
    return [E.DefaultValue(f.id, f.cn_code, f.country, f.direct_see, f.indirect_see, f.version)
            for f in db.execute(select(EmissionFactor)).scalars()]


def to_engine_submission(s: EmissionsSubmission) -> E.Submission:
    precs = tuple(
        E.PrecursorInput(p["cn_code"], p["mass_per_t"], p.get("direct_see"), p.get("indirect_see"),
                         bool(p.get("third_party_verified")), p.get("origin_country"))
        for p in (s.precursors or [])
    )
    return E.Submission(s.id, s.installation_id, s.cn_code, s.period, s.direct_see, s.indirect_see, s.status,
                        s.third_party_verified, precs, s.carbon_price_paid_eur_per_tco2e or 0, s.verifier_name)


def load_inputs(db: Session, periods: list[str] | None = None):
    q = select(Good)
    if periods:
        q = q.where(Good.period.in_(periods))
    goods = db.execute(q).scalars().all()
    lines = [E.GoodsLine(g.id, g.cn_code, g.quantity_t, g.period, g.installation_id, g.origin_country) for g in goods]
    subs = [to_engine_submission(s) for s in db.execute(select(EmissionsSubmission)).scalars()]
    return lines, subs, load_defaults(db), load_rules(db)


def periods(db: Session) -> list[str]:
    return sorted({p for (p,) in db.execute(select(Good.period).distinct())})


def run_calc(db: Session, period_list: list[str] | None = None, actor: str | None = None,
             purpose: str = "view") -> E.CalcResult:
    lines, subs, defaults, rules = load_inputs(db, period_list)
    result = E.calculate(lines, subs, defaults, rules)
    if actor:  # audit only deliberate runs, not every page refresh
        audit.append(db, actor, "calculation.run", "calculation", result.output_hash[:12], {
            "purpose": purpose, "periods": period_list or "all", "engine_version": result.engine_version,
            "input_hash": result.input_hash, "output_hash": result.output_hash,
            "inputs": {"goods_ids": [l.id for l in lines], "submission_ids_approved":
                       [s.id for s in subs if s.status == "approved"], "default_value_ids": [d.id for d in defaults]},
            "rules_applied": sorted({f"{k}@{v}" for l in result.lines for k, v in l.rules_applied.items()}),
            "totals": result.totals,
            "lines": [{"goods_id": l.goods_id, "cn": l.cn_code, "source": l.source,
                       "counted_see": l.counted_see, "counted_t": l.counted_emissions_t} for l in result.lines],
        })
    return result


def context_maps(db: Session):
    inst = {i.id: i for i in db.execute(select(Installation)).scalars()}
    sup = {s.id: s for s in db.execute(select(Supplier)).scalars()}
    goods = {g.id: g for g in db.execute(select(Good)).scalars()}
    return inst, sup, goods


def enrich_lines(db: Session, result: E.CalcResult) -> list[dict]:
    inst, sup, goods = context_maps(db)
    out = []
    for l in result.lines:
        d = E._jsonable(l, num=True)
        i = inst.get(l.installation_id)
        g = goods.get(l.goods_id)
        d["installation_name"] = i.name if i else None
        d["supplier_id"] = i.supplier_id if i else None
        d["supplier_name"] = sup[i.supplier_id].name if i else None
        d["description"] = g.description if g else ""
        out.append(d)
    return out


MISSING_TEXT = {
    "DEFAULT_VALUE_USED": "Verified specific embedded emissions (direct and indirect, tCO2e per tonne) for CN {cn}, "
                          "reporting period {year}, with the accredited verifier's statement",
    "UNVERIFIED_ACTUAL_IGNORED": "Verification statement from an accredited verifier covering CN {cn}, period {year}",
    "INCOMPLETE_SUBMISSION": "Direct specific embedded emissions (tCO2e/t) for CN {cn}, period {year}",
    "INCOMPLETE_COMPLEX_GOOD": "Precursor list (CN codes and tonnes consumed per tonne) for CN {cn}, period {year}",
    "PRECURSOR_DEFAULT_USED": "Verified specific embedded emissions of precursors used for CN {cn} "
                              "(e.g. unwrought aluminium / hot-rolled steel), period {year}, incl. source installation",
    "INDIRECT_DEFAULT_USED": "Indirect emissions (electricity consumption x emission factor) for CN {cn}, period {year}",
}


def missing_data_by_supplier(db: Session, result: E.CalcResult | None = None) -> dict[int, dict]:
    """The chaser's observation step: which suppliers owe which data items (derived from engine flags)."""
    result = result or run_calc(db)
    inst, sup, goods = context_maps(db)
    out: dict[int, dict] = {}
    for l in result.lines:
        i = inst.get(l.installation_id)
        if not i:
            continue
        entry = out.setdefault(i.supplier_id, {"items": [], "goods_ids": [], "cn_codes": set(), "rag": "green",
                                               "periods": set()})
        rank = {"grey": 0, "green": 1, "yellow": 2, "red": 3}
        if rank[l.rag] > rank[entry["rag"]]:
            entry["rag"] = l.rag
        for f in l.flags:
            tpl = MISSING_TEXT.get(f.code)
            if tpl:
                txt = tpl.format(cn=l.cn_code, year=E.period_year(l.period))
                if txt not in entry["items"]:
                    entry["items"].append(txt)
                entry["goods_ids"].append(l.goods_id)
                entry["cn_codes"].add(l.cn_code)
                entry["periods"].add(l.period)
    for e in out.values():
        e["cn_codes"], e["periods"] = sorted(e["cn_codes"]), sorted(e["periods"])
    return out


def simulate(db: Session, actor: str | None = None, year: int = 2026) -> dict:
    """Certificate cost simulation: actual-data path vs all-default path, annualised from available quarters."""
    lines, subs, defaults, rules = load_inputs(db)
    yl = [l for l in lines if E.period_year(l.period) == year]
    n_q = len({l.period for l in yl}) or 1
    factor = Decimal(4) / Decimal(n_q)
    feed = MockPriceFeed(rules)
    prices = feed.annual_forecast()
    years = list(range(year, 2035))

    def path(submissions):
        res = E.calculate(yl, submissions, defaults, rules)
        ob = E.annual_obligation(res.lines, rules, year)
        annual = ob["counted_emissions_t"] * factor
        paid = ob["carbon_price_paid_deduction_eur"] / (ob["phase_in_pct"] / 100) * factor if ob["phase_in_pct"] else 0
        return res, ob, annual, E.simulate_costs(annual, paid, prices, rules, years, feed.scenarios())

    res_a, ob_a, annual_a, rows_a = path(subs)
    _, _, annual_d, rows_d = path([])
    results = {
        "year": year, "quarters_available": n_q, "annualisation_factor": factor,
        "annual_counted_tco2e_actual_path": E.q2(annual_a), "annual_counted_tco2e_default_path": E.q2(annual_d),
        "obligation_ytd": ob_a, "projection_actual": rows_a, "projection_default_only": rows_d,
        "savings_from_supplier_data_base": [
            {"year": a["year"], "eur": E.q2(d["base"]["cost_eur"] - a["base"]["cost_eur"])}
            for a, d in zip(rows_a, rows_d)
        ],
        "monthly_prices": [{"month": k, "eur": v} for k, v in feed.monthly().items()],
        "price_label": feed.label, "is_mock": True, "calc_output_hash": res_a.output_hash,
    }
    results = E._jsonable(results, num=True)
    if actor:
        sim = CertificateSimulation(importer_id=1, created_by=actor, price_series_label=feed.label,
                                    inputs={"year": year, "years": years, "calc_input_hash": res_a.input_hash},
                                    results=results)
        db.add(sim)
        db.flush()
        audit.append(db, actor, "simulation.run", "certificate_simulation", sim.id,
                     {"calc_output_hash": res_a.output_hash, "annual_tco2e": results["annual_counted_tco2e_actual_path"],
                      "cost_2026_base": rows_a[0]["base"]["cost_eur"], "price_series": feed.label})
        results["simulation_id"] = sim.id
    return results


def timeline(db: Session, today: date | None = None) -> dict:
    today = today or date.today()
    rules = load_rules(db)
    ms = rules.get("cbam.timeline", today).value["milestones"]
    items = []
    for m in ms:
        d = date.fromisoformat(m["date"])
        items.append({**m, "days_from_today": (d - today).days, "past": d < today})
    upcoming = [i for i in items if not i["past"]]
    return {"today": today.isoformat(), "milestones": items, "next": upcoming[0] if upcoming else None,
            "next_regulatory": next((i for i in upcoming if i["kind"] != "internal"), None)}


def supplier_overview(db: Session, result: E.CalcResult | None = None) -> list[dict]:
    result = result or run_calc(db)
    missing = missing_data_by_supplier(db, result)
    out = []
    for s in db.execute(select(Supplier).order_by(Supplier.id)).scalars():
        m = missing.get(s.id, {"items": [], "rag": "green", "cn_codes": []})
        out.append({"id": s.id, "name": s.name, "country": s.country, "contact_name": s.contact_name,
                    "contact_email": s.contact_email, "rag": m["rag"], "missing_items": m["items"],
                    "installations": [{"id": i.id, "name": i.name, "code": i.installation_code,
                                       "route": i.production_route} for i in s.installations],
                    "portal_token": s.portal_token})
    return out


def group_by(items, key):
    d = defaultdict(list)
    for i in items:
        d[key(i)].append(i)
    return d
