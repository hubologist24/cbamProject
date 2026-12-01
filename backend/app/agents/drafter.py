"""REPORT-DRAFTER agent - compiles the quarterly compliance package straight from calc-engine output.

No LLM: every number and narrative sentence is generated deterministically from the engine result,
with per-field provenance. The package is frozen (sha256) at draft time; sign-off by an admin binds
that hash into the audit chain.
"""
import hashlib
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, services
from ..calc import engine as E
from ..models import AgentTask, EmissionsSubmission, Importer, Supplier

AGENT = "report_drafter"


def _n(x, nd=1) -> str:
    return f"{float(x):,.{nd}f}"


def _narrative(period: str, res: E.CalcResult, by_supplier: dict, ob: dict) -> list[str]:
    t = res.totals
    s = [
        f"In {period} the importer brought {_n(t['quantity_t'])} t of CBAM goods into the EU with total counted "
        f"embedded emissions of {_n(t['counted_emissions_t'])} tCO2e.",
        f"{t['share_actual_pct']}% of counted emissions are based on verified supplier actual data; the "
        f"remainder uses EU default values (with the applicable mark-up) or mixed actual/default values.",
    ]
    for name, rags in sorted(by_supplier.items()):
        worst = "red" if "red" in rags else "yellow" if "yellow" in rags else "green"
        txt = {"green": "complete verified data", "yellow": "partial data (default values for some inputs)",
               "red": "no usable data - default values applied"}[worst]
        s.append(f"Supplier {name}: {txt}.")
    s.append(f"Indicative {ob['year']} certificate requirement to date: {_n(ob['certificates_gross'])} certificates "
             f"(phase-in {ob['phase_in_pct']}% of counted emissions; "
             f"{'below' if ob['de_minimis_exempt'] else 'above'} the de minimis threshold of "
             f"{_n(ob['de_minimis_threshold_t'], 0)} t/year).")
    if t["error_count"]:
        s.append(f"{t['error_count']} blocking data error(s) must be resolved before sign-off.")
    return s


def draft(db: Session, period: str, actor: str) -> AgentTask:
    res = services.run_calc(db, [period], actor=f"agent:{AGENT}", purpose=f"report draft {period}")
    calc_entry_seq = db.execute(select(services.audit.AuditLog.seq).order_by(
        services.audit.AuditLog.seq.desc()).limit(1)).scalar_one()
    year = E.period_year(period)
    ytd_periods = [p for p in services.periods(db) if E.period_year(p) == year and p <= period]
    ytd = services.run_calc(db, ytd_periods)
    ob = E.annual_obligation(ytd.lines, services.load_rules(db), year)
    lines = services.enrich_lines(db, res)
    by_supplier: dict[str, list[str]] = {}
    for l in lines:
        by_supplier.setdefault(l["supplier_name"], []).append(l["rag"])
    imp = db.get(Importer, 1)
    pending = db.execute(select(EmissionsSubmission).where(EmissionsSubmission.status == "pending_review")).scalars().all()
    awaiting = db.execute(select(AgentTask).where(AgentTask.status == "awaiting_approval")).scalars().all()
    non_resp = db.execute(select(AgentTask).where(AgentTask.task_type == "flag_non_responsive",
                                                  AgentTask.status == "acknowledged")).scalars().all()
    sup_names = {s.id: s.name for s in db.execute(select(Supplier)).scalars()}
    head = db.execute(select(services.audit.AuditLog).order_by(services.audit.AuditLog.seq.desc()).limit(1)).scalar_one()

    package = {
        "package_type": "CBAM quarterly compliance package (internal, pre-declaration)",
        "schema_version": "1.0",
        "importer": {"name": imp.name, "eori": imp.eori, "city": imp.city, "country": imp.country,
                     "authorised_declarant_status": imp.declarant_status, "declarant_ref": imp.declarant_ref},
        "period": period,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generated_by": f"agent:{AGENT} (deterministic, no LLM)",
        "requested_by": actor,
        "engine": {"version": res.engine_version, "input_hash": res.input_hash, "output_hash": res.output_hash},
        "rules_applied": sorted({f"{k}@{v}" for l in res.lines for k, v in l.rules_applied.items()}),
        "summary": E._jsonable(res.totals, num=True),
        "obligation_indicative_ytd": E._jsonable(ob, num=True),
        "by_cn": E._jsonable(res.by_cn, num=True),
        "lines": lines,
        "narrative": _narrative(period, res, by_supplier, ob),
        "open_items": {
            "submissions_pending_review": [{"id": p.id, "cn_code": p.cn_code, "confidence": p.extraction_confidence}
                                           for p in pending],
            "agent_actions_awaiting_approval": [{"id": a.id, "title": a.title} for a in awaiting],
            "suppliers_flagged_non_responsive": sorted({sup_names.get(t.supplier_id) for t in non_resp}),
        },
        "audit": {"calculation_audit_seq": calc_entry_seq, "chain_head_seq_at_draft": head.seq,
                  "chain_head_hash_at_draft": head.hash},
        "disclaimer": ("Internal compliance working package generated from configurable rules "
                       "(VERIFY against current CBAM legislation). Certificate figures are indicative; "
                       "certificate prices are MOCK data. Not a filed CBAM declaration."),
    }
    package = E._jsonable(package, num=True)
    digest = hashlib.sha256(audit.canonical(package).encode()).hexdigest()
    task = AgentTask(agent=AGENT, task_type="report_signoff", status="awaiting_approval", period=period,
                     title=f"Sign off {period} CBAM compliance package",
                     payload={"package": package, "package_sha256": digest})
    db.add(task)
    db.flush()
    audit.append(db, f"agent:{AGENT}", "report.drafted", "agent_task", task.id,
                 {"period": period, "package_sha256": digest, "calc_output_hash": res.output_hash})
    return task


def sign_off(db: Session, task: AgentTask, user_id: int, signer: str, note: str = "") -> AgentTask:
    now = datetime.now(timezone.utc)
    task.status = "signed"
    task.decided_by, task.decided_at = user_id, now
    task.result = {"signed_by": signer, "signed_at": now.isoformat(), "note": note,
                   "package_sha256": task.payload["package_sha256"]}
    entry = audit.append(db, signer, "report.signed_off", "agent_task", task.id, task.result)
    task.result = {**task.result, "audit_seq": entry.seq, "audit_hash": entry.hash}
    return task
