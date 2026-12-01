"""FastAPI app: REST API under /api, React build served at /."""
import base64
import hashlib
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import audit, services
from .agents import chaser, drafter, extractor
from .auth import actor, check_password, current_user, make_token, require
from .calc import engine as E
from .db import get_db
from .fixtures import FIXTURES
from .llm import llm
from .models import (
    AgentTask, AuditLog, EmissionFactor, EmissionsSubmission, Good, Importer, Installation, RegulatoryRule, Supplier,
    User,
)
from .pdf import render

app = FastAPI(title="CBAM Compliance Agent", version="0.1.0")
PUBLIC_BASE = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000")


def j(o):
    return E._jsonable(o, num=True)


# ---------------------------------------------------------------------------------------------
# auth
# ---------------------------------------------------------------------------------------------
class LoginIn(BaseModel):
    email: str
    password: str


def user_dict(u: User):
    return {"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role}


@app.post("/api/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    u = db.execute(select(User).where(User.email == body.email.strip().lower())).scalar_one_or_none()
    if not u or not check_password(body.password, u.password_hash):
        raise HTTPException(401, "Invalid credentials")
    audit.append(db, actor(u), "user.login", "user", u.id, {})
    db.commit()
    return {"token": make_token(u.id), "user": user_dict(u)}


@app.get("/api/me")
def me(u: User = Depends(current_user), db: Session = Depends(get_db)):
    imp = db.get(Importer, u.importer_id)
    return {"user": user_dict(u), "importer": {"name": imp.name, "eori": imp.eori, "city": imp.city,
                                                "declarant_status": imp.declarant_status,
                                                "declarant_ref": imp.declarant_ref},
            "modes": {"llm": "enabled" if llm.enabled else "offline (deterministic templates)",
                      "email": os.getenv("EMAIL_MODE", "simulated"), "prices": "MOCK"}}


# ---------------------------------------------------------------------------------------------
# dashboard / calc
# ---------------------------------------------------------------------------------------------
@app.get("/api/periods")
def get_periods(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.periods(db)


@app.get("/api/dashboard")
def dashboard(u: User = Depends(current_user), db: Session = Depends(get_db)):
    ps = services.periods(db)
    latest = ps[-1]
    res = services.run_calc(db, [latest])
    lines = services.enrich_lines(db, res)
    at_risk = [{"goods_id": l["goods_id"], "cn_code": l["cn_code"], "description": l["description"],
                "supplier": l["supplier_name"], "supplier_id": l["supplier_id"], "origin": l["origin_country"],
                "quantity_t": l["quantity_t"], "rag": l["rag"], "source": l["source"],
                "counted_emissions_t": l["counted_emissions_t"],
                "issues": [f["message"] for f in l["flags"] if f["severity"] != "info"]} for l in lines]
    order = {"red": 0, "yellow": 1, "green": 2, "grey": 3}
    at_risk.sort(key=lambda x: (order[x["rag"]], x["cn_code"]))
    sim = services.simulate(db)
    queue = len(approval_items(db))
    return {"period": latest, "timeline": services.timeline(db), "goods": at_risk, "totals": res.totals,
            "suppliers": services.supplier_overview(db),
            "simulation": {k: sim[k] for k in ("annual_counted_tco2e_actual_path", "annual_counted_tco2e_default_path",
                                               "projection_actual", "projection_default_only", "monthly_prices",
                                               "savings_from_supplier_data_base", "price_label", "is_mock",
                                               "quarters_available", "obligation_ytd")},
            "approval_queue_count": queue}


@app.get("/api/calc")
def calc(period: str, u: User = Depends(current_user), db: Session = Depends(get_db)):
    res = services.run_calc(db, [period])
    return {"period": period, "engine_version": res.engine_version, "input_hash": res.input_hash,
            "output_hash": res.output_hash, "totals": j(res.totals), "by_cn": j(res.by_cn),
            "lines": services.enrich_lines(db, res)}


class PeriodIn(BaseModel):
    period: str


@app.post("/api/calc/run")
def calc_run(body: PeriodIn, u: User = Depends(require("analyst")), db: Session = Depends(get_db)):
    res = services.run_calc(db, [body.period], actor=actor(u), purpose="quarterly calculation")
    head = db.execute(select(AuditLog).order_by(AuditLog.seq.desc()).limit(1)).scalar_one()
    db.commit()
    return {"period": body.period, "engine_version": res.engine_version, "input_hash": res.input_hash,
            "output_hash": res.output_hash, "totals": j(res.totals), "by_cn": j(res.by_cn),
            "lines": services.enrich_lines(db, res), "audit_seq": head.seq, "audit_hash": head.hash}


@app.get("/api/simulation")
def simulation(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.simulate(db)


@app.post("/api/simulation/run")
def simulation_run(u: User = Depends(require("analyst")), db: Session = Depends(get_db)):
    out = services.simulate(db, actor=actor(u))
    db.commit()
    return out


@app.get("/api/timeline")
def get_timeline(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.timeline(db)


# ---------------------------------------------------------------------------------------------
# suppliers
# ---------------------------------------------------------------------------------------------
def sub_dict(s: EmissionsSubmission, inst: dict | None = None):
    d = {c: getattr(s, c) for c in ("id", "installation_id", "cn_code", "period", "direct_see", "indirect_see",
                                    "precursors", "third_party_verified", "verifier_name", "verification_ref",
                                    "carbon_price_paid_eur_per_tco2e", "status", "source", "source_task_id",
                                    "extraction_confidence", "field_confidence", "review_note", "reviewed_at",
                                    "created_at")}
    if inst:
        i = inst.get(s.installation_id)
        d["installation_name"] = i.name if i else None
    return j(d)


def task_dict(t: AgentTask, sup: dict | None = None):
    d = {c: getattr(t, c) for c in ("id", "agent", "task_type", "status", "supplier_id", "period", "title",
                                    "escalation_level", "payload", "result", "llm_used", "parent_task_id",
                                    "decided_at", "created_at", "updated_at")}
    if t.task_type == "report_signoff":  # keep listings light
        d["payload"] = {"package_sha256": t.payload.get("package_sha256"),
                        "summary": t.payload.get("package", {}).get("summary"),
                        "narrative": t.payload.get("package", {}).get("narrative")}
    if sup is not None:
        d["supplier_name"] = sup.get(t.supplier_id)
    return j(d)


@app.get("/api/suppliers")
def suppliers(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.supplier_overview(db)


@app.get("/api/suppliers/{sid}")
def supplier_detail(sid: int, u: User = Depends(current_user), db: Session = Depends(get_db)):
    s = db.get(Supplier, sid)
    if not s:
        raise HTTPException(404)
    ov = next(x for x in services.supplier_overview(db) if x["id"] == sid)
    inst = {i.id: i for i in s.installations}
    subs = db.execute(select(EmissionsSubmission).where(EmissionsSubmission.installation_id.in_(list(inst)))
                      .order_by(EmissionsSubmission.id.desc())).scalars()
    tasks = db.execute(select(AgentTask).where(AgentTask.supplier_id == sid).order_by(AgentTask.created_at)).scalars()
    names = {sid: s.name}
    return {**ov, "notes": s.notes, "language": s.language,
            "submissions": [sub_dict(x, inst) for x in subs], "tasks": [task_dict(t, names) for t in tasks]}


# ---------------------------------------------------------------------------------------------
# agents & approval queue
# ---------------------------------------------------------------------------------------------
@app.post("/api/agents/chaser/run")
def run_chaser(u: User = Depends(require("analyst")), db: Session = Depends(get_db)):
    out = chaser.run(db, actor(u), PUBLIC_BASE)
    db.commit()
    return out


def approval_items(db: Session) -> list[dict]:
    sup = {s.id: s.name for s in db.execute(select(Supplier)).scalars()}
    inst = {i.id: i for i in db.execute(select(Installation)).scalars()}
    items = []
    for t in db.execute(select(AgentTask).where(AgentTask.status == "awaiting_approval")
                        .order_by(AgentTask.created_at)).scalars():
        kind = {"report_signoff": "report_signoff", "flag_non_responsive": "escalation"}.get(t.task_type, "email")
        items.append({"kind": kind, "task": task_dict(t, sup), "created_at": j(t.created_at)})
    for s in db.execute(select(EmissionsSubmission).where(EmissionsSubmission.status == "pending_review")
                        .order_by(EmissionsSubmission.id)).scalars():
        t = db.get(AgentTask, s.source_task_id) if s.source_task_id else None
        i = inst.get(s.installation_id)
        items.append({"kind": "data_review", "submission": sub_dict(s, inst),
                      "supplier_name": sup.get(i.supplier_id) if i else None,
                      "extraction": j(t.result) if t else None,
                      "message": j(t.payload) if t else None, "created_at": j(s.created_at)})
    return items


@app.get("/api/approvals")
def approvals(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return approval_items(db)


@app.get("/api/tasks")
def tasks(agent: str | None = None, u: User = Depends(current_user), db: Session = Depends(get_db)):
    sup = {s.id: s.name for s in db.execute(select(Supplier)).scalars()}
    q = select(AgentTask).order_by(AgentTask.created_at.desc())
    if agent:
        q = q.where(AgentTask.agent == agent)
    return [task_dict(t, sup) for t in db.execute(q).scalars()]


class ApproveIn(BaseModel):
    subject: str | None = None
    body: str | None = None
    note: str = ""


@app.post("/api/tasks/{tid}/approve")
def approve_task(tid: int, body: ApproveIn, u: User = Depends(require("analyst")), db: Session = Depends(get_db)):
    t = db.get(AgentTask, tid)
    if not t or t.status != "awaiting_approval":
        raise HTTPException(409, "Task is not awaiting approval")
    now = datetime.now(timezone.utc)
    if t.task_type == "report_signoff":
        if u.role != "admin":
            raise HTTPException(403, "Report sign-off requires the admin role")
        drafter.sign_off(db, t, u.id, actor(u), body.note)
    else:
        if body.body is not None and (body.body != t.payload.get("body") or body.subject != t.payload.get("subject")):
            orig = hashlib.sha256(t.payload.get("body", "").encode()).hexdigest()
            t.payload = {**t.payload, "subject": body.subject or t.payload["subject"], "body": body.body,
                         "human_edited": True, "original_body_sha256": orig}
            audit.append(db, actor(u), "agent.draft_edited", "agent_task", t.id, {"original_body_sha256": orig})
        t.decided_by, t.decided_at = u.id, now
        audit.append(db, actor(u), "agent.approved", "agent_task", t.id, {"task_type": t.task_type, "note": body.note})
        chaser.execute_approved(db, t, actor(u))
    db.commit()
    return task_dict(t)


class RejectIn(BaseModel):
    reason: str = ""


@app.post("/api/tasks/{tid}/reject")
def reject_task(tid: int, body: RejectIn, u: User = Depends(require("analyst")), db: Session = Depends(get_db)):
    t = db.get(AgentTask, tid)
    if not t or t.status != "awaiting_approval":
        raise HTTPException(409, "Task is not awaiting approval")
    t.status, t.decided_by, t.decided_at = "rejected", u.id, datetime.now(timezone.utc)
    t.result = {**t.result, "rejected_reason": body.reason}
    audit.append(db, actor(u), "agent.rejected", "agent_task", t.id, {"reason": body.reason})
    db.commit()
    return task_dict(t)


@app.post("/api/inbox/poll")
def inbox_poll(u: User = Depends(require("analyst")), db: Session = Depends(get_db)):
    """Simulated inbox: delivers seeded replies for suppliers that have been sent a request."""
    delivered = []
    sent = db.execute(select(AgentTask).where(AgentTask.agent == chaser.AGENT, AgentTask.status == "sent")
                      .order_by(AgentTask.created_at.desc())).scalars().all()
    seen = set()
    for t in sent:
        if t.supplier_id in seen:
            continue
        seen.add(t.supplier_id)
        s = db.get(Supplier, t.supplier_id)
        fx = FIXTURES.get(s.country)
        if not fx:
            continue
        msg = fx(u.full_name.split()[0])
        t.status = "replied"
        t.result = {**t.result, "reply_received_at": datetime.now(timezone.utc).isoformat()}
        audit.append(db, "system:inbox (simulated)", "email.received", "agent_task", t.id,
                     {"from": msg["from"], "subject": msg["subject"],
                      "attachments": [a["filename"] for a in msg["attachments"]],
                      "message_sha256": hashlib.sha256(json.dumps(msg, sort_keys=True).encode()).hexdigest()})
        ex = extractor.process_inbound(db, s, msg, actor(u), parent_task=t)
        delivered.append({"supplier": s.name, "extraction_task_id": ex.id, "status": ex.status,
                          "submission_id": ex.result.get("submission_id"),
                          "overall_confidence": ex.result.get("overall_confidence")})
    db.commit()
    return {"delivered": delivered,
            "note": "No new replies" if not delivered else f"{len(delivered)} reply(ies) received and parsed"}


@app.post("/api/suppliers/{sid}/upload")
async def upload_reply(sid: int, file: UploadFile | None = File(default=None), text: str = Form(default=""),
                       u: User = Depends(require("analyst")), db: Session = Depends(get_db)):
    """Manual path: drop a supplier PDF/XLSX/CSV or paste email text -> DATA-EXTRACTOR."""
    s = db.get(Supplier, sid)
    if not s:
        raise HTTPException(404)
    atts = []
    if file is not None:
        atts.append({"filename": file.filename, "content_b64": base64.b64encode(await file.read()).decode()})
    msg = {"from": s.contact_email, "subject": "Manual upload", "body": text, "attachments": atts}
    audit.append(db, actor(u), "document.uploaded", "supplier", s.id,
                 {"filenames": [a["filename"] for a in atts], "text_chars": len(text)})
    ex = extractor.process_inbound(db, s, msg, actor(u))
    db.commit()
    return task_dict(ex)


class ReviewIn(BaseModel):
    approve: bool
    corrections: dict = {}
    note: str = ""


@app.post("/api/submissions/{sid}/review")
def review_submission(sid: int, body: ReviewIn, u: User = Depends(require("analyst")), db: Session = Depends(get_db)):
    s = db.get(EmissionsSubmission, sid)
    if not s or s.status != "pending_review":
        raise HTTPException(409, "Submission is not pending review")
    extractor.review(db, s, body.approve, u.id, actor(u), body.corrections, body.note)
    db.commit()
    return sub_dict(s)


# ---------------------------------------------------------------------------------------------
# reports
# ---------------------------------------------------------------------------------------------
@app.post("/api/reports/draft")
def draft_report(body: PeriodIn, u: User = Depends(require("analyst")), db: Session = Depends(get_db)):
    t = drafter.draft(db, body.period, actor(u))
    db.commit()
    return task_dict(t)


@app.get("/api/reports")
def reports(u: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(AgentTask).where(AgentTask.task_type == "report_signoff")
                      .order_by(AgentTask.created_at.desc())).scalars()
    return [task_dict(t) for t in rows]


def _report(db, tid):
    t = db.get(AgentTask, tid)
    if not t or t.task_type != "report_signoff":
        raise HTTPException(404)
    return t


@app.get("/api/reports/{tid}/json")
def report_json(tid: int, u: User = Depends(current_user), db: Session = Depends(get_db)):
    t = _report(db, tid)
    body = {"package": t.payload["package"], "package_sha256": t.payload["package_sha256"],
            "status": t.status, "sign_off": t.result if t.status == "signed" else None}
    return JSONResponse(body, headers={"Content-Disposition":
                                       f'attachment; filename="cbam-package-{t.period}-{t.id}.json"'})


@app.get("/api/reports/{tid}/pdf")
def report_pdf(tid: int, u: User = Depends(current_user), db: Session = Depends(get_db)):
    t = _report(db, tid)
    pdf = render(t.payload["package"], t.payload["package_sha256"], t.result if t.status == "signed" else None)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="cbam-package-{t.period}-{t.id}.pdf"'})


# ---------------------------------------------------------------------------------------------
# audit
# ---------------------------------------------------------------------------------------------
@app.get("/api/audit")
def audit_list(limit: int = 50, offset: int = 0, u: User = Depends(current_user), db: Session = Depends(get_db)):
    total = db.execute(select(func.count()).select_from(AuditLog)).scalar()
    rows = db.execute(select(AuditLog).order_by(AuditLog.seq.desc()).offset(offset).limit(min(limit, 200))).scalars()
    return {"total": total, "entries": [
        {"seq": r.seq, "ts": r.ts, "actor": r.actor, "action": r.action, "entity_type": r.entity_type,
         "entity_id": r.entity_id, "payload": json.loads(r.payload_json), "prev_hash": r.prev_hash, "hash": r.hash}
        for r in rows]}


@app.get("/api/audit/verify")
def audit_verify(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return audit.verify_chain(db)


# ---------------------------------------------------------------------------------------------
# rules-as-config
# ---------------------------------------------------------------------------------------------
@app.get("/api/rules")
def rules(u: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(RegulatoryRule).order_by(RegulatoryRule.rule_key, RegulatoryRule.effective_from,
                                                      RegulatoryRule.version)).scalars()
    rs = services.load_rules(db)
    today = date.today()
    out = []
    for r in rows:
        active = rs.get_optional(r.rule_key, today)
        out.append(j({"id": r.id, "rule_key": r.rule_key, "version": r.version, "effective_from": r.effective_from,
                      "value": r.value, "description": r.description, "legal_ref": r.legal_ref,
                      "verify_note": r.verify_note, "created_by": r.created_by, "created_at": r.created_at,
                      "active_today": bool(active and active.version == r.version)}))
    return out


class RuleIn(BaseModel):
    rule_key: str
    version: str
    effective_from: date
    value: dict
    description: str = ""
    legal_ref: str = ""
    verify_note: str = ""


@app.post("/api/rules")
def add_rule(body: RuleIn, u: User = Depends(require("admin")), db: Session = Depends(get_db)):
    if db.execute(select(RegulatoryRule).where(RegulatoryRule.rule_key == body.rule_key,
                                               RegulatoryRule.version == body.version)).first():
        raise HTTPException(409, "Version already exists - rules are never edited in place; add a new version")
    r = RegulatoryRule(**body.model_dump(), created_by=actor(u))
    db.add(r)
    db.flush()
    audit.append(db, actor(u), "rule.version_added", "regulatory_rule", r.id,
                 {"rule_key": r.rule_key, "version": r.version, "effective_from": body.effective_from, "value": r.value})
    db.commit()
    return {"id": r.id}


@app.get("/api/emission-factors")
def factors(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return [j({c: getattr(f, c) for c in ("id", "cn_code", "country", "direct_see", "indirect_see", "version", "source")})
            for f in db.execute(select(EmissionFactor).order_by(EmissionFactor.cn_code)).scalars()]


# ---------------------------------------------------------------------------------------------
# P1: supplier-facing read-only portal (no login; unguessable token per supplier)
# ---------------------------------------------------------------------------------------------
@app.get("/api/portal/{token}")
def portal(token: str, db: Session = Depends(get_db)):
    s = db.execute(select(Supplier).where(Supplier.portal_token == token)).scalar_one_or_none()
    if not s:
        raise HTTPException(404)
    imp = db.get(Importer, s.importer_id)
    ov = next(x for x in services.supplier_overview(db) if x["id"] == s.id)
    cns = sorted({(g.cn_code, g.description) for g in db.execute(select(Good).where(
        Good.installation_id.in_([i.id for i in s.installations]))).scalars()})
    return {"supplier": s.name, "contact": s.contact_name, "importer": imp.name, "status": ov["rag"],
            "requested_items": ov["missing_items"], "installations": ov["installations"],
            "goods": [{"cn_code": c, "description": d} for c, d in cns],
            "accepted_formats": ["EU CBAM communication template (XLSX)", "Verification statement (PDF)",
                                 "Plain email with values"]}


@app.get("/api/health")
def health():
    return {"ok": True}


# ---------------------------------------------------------------------------------------------
# static frontend
# ---------------------------------------------------------------------------------------------
STATIC = Path(os.getenv("STATIC_DIR", Path(__file__).resolve().parents[1] / "static"))
if STATIC.exists():
    app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str, request: Request):
        if path.startswith("api/"):
            raise HTTPException(404)
        f = STATIC / path
        return FileResponse(f if path and f.is_file() else STATIC / "index.html")
