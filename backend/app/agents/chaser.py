"""SUPPLIER-CHASER agent - explicit, bounded loop. No framework.

    observe  : calc-engine flags -> missing data items per supplier            (deterministic)
    decide   : escalation state machine from `agent.chaser_policy` rule       (deterministic)
    draft    : template fill (+ optional LLM wording refinement)              (LLM bounded)
    guard    : refined text must still contain every required item verbatim  (deterministic)
    propose  : agent_task in status 'awaiting_approval'                       (HUMAN gate)

Nothing is ever sent without a human approval (see api: POST /tasks/{id}/approve).
"""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, email_service, services
from ..llm import llm
from ..models import AgentTask, Importer, Supplier

AGENT = "supplier_chaser"
STEPS = ["initial_request", "reminder", "final_reminder", "flag_non_responsive"]
OPEN_SENT = {"sent"}
CLOSED = {"replied", "acknowledged"}

TEMPLATES = {
    "initial_request": {
        "subject": "CBAM emissions data request - {importer} / {supplier} ({periods})",
        "body": (
            "Dear {contact},\n\n"
            "{importer} imports goods from {supplier} into the EU. Under the EU Carbon Border Adjustment "
            "Mechanism (definitive regime since 1 January 2026) we must report the embedded emissions of "
            "these goods using verified installation-level data. Where verified data is missing, EU default "
            "values with a mark-up apply - which typically overstates your product's carbon footprint.\n\n"
            "Please provide the following:\n{items}\n\n"
            "You can reply to this email with an Excel/PDF file, or view the exact request in our supplier "
            "portal: {portal}\n\n"
            "We would appreciate the data by {deadline}.\n\n"
            "Kind regards,\n{importer} - CBAM compliance desk"
        ),
    },
    "reminder": {
        "subject": "Reminder: CBAM emissions data request - {importer} ({periods})",
        "body": (
            "Dear {contact},\n\n"
            "We have not yet received the CBAM emissions data requested on {first_sent}. As a reminder, "
            "we need:\n{items}\n\n"
            "Portal link: {portal}\n\n"
            "Could you confirm by {deadline} whether you can provide it, or tell us who at your company "
            "is responsible for CBAM data?\n\n"
            "Kind regards,\n{importer} - CBAM compliance desk"
        ),
    },
    "final_reminder": {
        "subject": "FINAL REMINDER: CBAM data needed by {deadline} - default values will apply",
        "body": (
            "Dear {contact},\n\n"
            "This is our final request for the CBAM emissions data first requested on {first_sent}:\n{items}\n\n"
            "If we do not receive verified data by {deadline}, we are required to use EU default values "
            "including a regulatory mark-up for goods from {supplier}. This increases the CBAM cost "
            "attached to your products and will be considered in our future sourcing decisions.\n\n"
            "Portal link: {portal}\n\n"
            "Kind regards,\n{importer} - CBAM compliance desk"
        ),
    },
}


def _now():
    return datetime.now(timezone.utc)


def _cycle(db: Session, supplier_id: int) -> list[AgentTask]:
    """Tasks of the current (unclosed) chase cycle for a supplier, oldest first."""
    tasks = db.execute(select(AgentTask).where(AgentTask.agent == AGENT, AgentTask.supplier_id == supplier_id)
                       .order_by(AgentTask.created_at)).scalars().all()
    cycle: list[AgentTask] = []
    for t in tasks:
        if t.status in CLOSED:
            cycle = []
        elif t.status != "rejected":  # a human-rejected proposal neither advances nor resets the ladder
            cycle.append(t)
    return cycle


def _in_cooldown(db: Session, supplier_id: int, now: datetime, cooldown_days: int) -> bool:
    last = db.execute(select(AgentTask).where(AgentTask.agent == AGENT, AgentTask.supplier_id == supplier_id,
                                              AgentTask.status.in_(CLOSED))
                      .order_by(AgentTask.updated_at.desc()).limit(1)).scalar_one_or_none()
    return bool(last and last.status == "acknowledged" and now - last.updated_at < timedelta(days=cooldown_days))


def decide(cycle: list[AgentTask], now: datetime, days_between: int) -> str | None:
    """Deterministic escalation policy. Returns the next step to propose, or None."""
    if any(t.status == "awaiting_approval" for t in cycle):
        return None  # a proposal already waits for a human
    sent = [t for t in cycle if t.status in OPEN_SENT]
    if not sent:
        return "initial_request"
    last = sent[-1]
    idx = STEPS.index(last.task_type)
    if idx + 1 >= len(STEPS):
        return None
    sent_at = datetime.fromisoformat(last.result.get("sent_at")) if last.result.get("sent_at") else last.updated_at
    if now - sent_at >= timedelta(days=days_between):
        return STEPS[idx + 1]
    return None


def _refine_with_llm(body: str, items: list[str], language: str) -> tuple[str, bool, str]:
    """Bounded LLM step: may polish wording / add a greeting in the supplier's language.
    Guardrail: every required item must survive verbatim, and no new numbers may appear."""
    if not llm.enabled:
        return body, False, "offline mode: template used"
    out = llm.chat(
        "You polish B2B compliance emails. Keep it concise and courteous. You MUST keep every bullet line "
        "starting with '- ' exactly as written. Do not add any numbers, dates, prices or legal claims. "
        f"You may add a one-line greeting in the recipient's language ({language}) before the English text. "
        "Return only the email body.",
        body,
    )
    if not out:
        return body, False, "LLM unavailable: template used"
    import re
    if not all(f"- {i}" in out for i in items):
        return body, False, "LLM output dropped a required item: template used"
    if set(re.findall(r"\d+", out)) - set(re.findall(r"\d+", body)):
        return body, False, "LLM output introduced new numbers: template used"
    return out, True, "LLM-refined wording (guardrails passed)"


def draft(db: Session, supplier: Supplier, step: str, items: list[str], periods: list[str],
          cycle: list[AgentTask], public_base: str) -> dict:
    imp = db.get(Importer, supplier.importer_id)
    first = next((t for t in cycle if t.task_type == "initial_request" and t.result.get("sent_at")), None)
    ctx = {
        "contact": supplier.contact_name, "supplier": supplier.name, "importer": imp.name,
        "periods": ", ".join(periods), "items": "\n".join(f"- {i}" for i in items),
        "portal": f"{public_base}/#/portal/{supplier.portal_token}",
        "deadline": (date.today() + timedelta(days=14)).strftime("%d %B %Y"),
        "first_sent": datetime.fromisoformat(first.result["sent_at"]).strftime("%d %B %Y") if first else "earlier",
    }
    tpl = TEMPLATES[step]
    body = tpl["body"].format(**ctx)
    body, used, note = _refine_with_llm(body, items, supplier.language)
    return {"to": supplier.contact_email, "subject": tpl["subject"].format(**ctx), "body": body,
            "required_items": items, "template": step, "llm_note": note, "llm_used": used}


def run(db: Session, actor: str, public_base: str = "http://localhost:8000") -> dict:
    rules = services.load_rules(db)
    policy = rules.get("agent.chaser_policy", date.today()).value
    days = int(policy["days_between_steps"])
    result = services.run_calc(db)
    missing = services.missing_data_by_supplier(db, result)
    now = _now()
    proposals, trace = [], []
    for supplier in db.execute(select(Supplier).order_by(Supplier.id)).scalars():
        m = missing.get(supplier.id)
        if not m or not m["items"]:
            trace.append({"supplier": supplier.name, "observation": "no missing data", "action": None})
            continue
        if _in_cooldown(db, supplier.id, now, int(policy.get("cooldown_after_flag_days", 30))):
            trace.append({"supplier": supplier.name, "observation": f"{len(m['items'])} missing item(s)",
                          "action": None, "note": "flagged non-responsive; in cooldown, default values accepted"})
            continue
        cycle = _cycle(db, supplier.id)
        step = decide(cycle, now, days)
        trace.append({"supplier": supplier.name, "observation": f"{len(m['items'])} missing item(s)",
                      "cycle_steps_sent": [t.task_type for t in cycle if t.status == "sent"], "action": step})
        if not step:
            continue
        parent = cycle[0].id if cycle else None
        level = STEPS.index(step) + 1
        if step == "flag_non_responsive":
            sim_note = ("Supplier did not respond to 3 requests. EU default values incl. regulatory mark-up "
                        "will be used for: " + ", ".join(m["cn_codes"]) + ". Penalty risk: higher certificate "
                        "cost and default-value exposure. Consider supplier engagement or alternative sourcing.")
            task = AgentTask(agent=AGENT, task_type=step, status="awaiting_approval", supplier_id=supplier.id,
                             period=",".join(m["periods"]), escalation_level=level, parent_task_id=parent,
                             title=f"ESCALATION: {supplier.name} non-responsive - accept default values?",
                             payload={"message_to_importer": sim_note, "required_items": m["items"],
                                      "goods_ids": m["goods_ids"], "cn_codes": m["cn_codes"]})
        else:
            d = draft(db, supplier, step, m["items"], m["periods"], cycle, public_base)
            task = AgentTask(agent=AGENT, task_type=step, status="awaiting_approval", supplier_id=supplier.id,
                             period=",".join(m["periods"]), escalation_level=level, parent_task_id=parent,
                             llm_used=d["llm_used"],
                             title=f"{step.replace('_', ' ').capitalize()} to {supplier.name}",
                             payload={**d, "goods_ids": m["goods_ids"], "cn_codes": m["cn_codes"]})
        db.add(task)
        db.flush()
        audit.append(db, f"agent:{AGENT}", "agent.proposed", "agent_task", task.id,
                     {"step": step, "supplier_id": supplier.id, "escalation_level": level,
                      "required_items": m["items"], "llm_used": task.llm_used,
                      "calc_output_hash": result.output_hash})
        proposals.append({"task_id": task.id, "supplier": supplier.name, "step": step})
    audit.append(db, actor, "agent.run", "agent", AGENT, {"proposals": proposals, "trace": trace})
    return {"proposals": proposals, "trace": trace}


def execute_approved(db: Session, task: AgentTask, approver: str) -> dict:
    """Side effect only AFTER human approval."""
    now = _now()
    if task.task_type == "flag_non_responsive":
        task.status = "acknowledged"
        task.result = {**task.result, "acknowledged_at": now.isoformat(),
                       "decision": "Default values accepted for period; supplier marked non-responsive"}
        audit.append(db, approver, "escalation.acknowledged", "agent_task", task.id, task.result)
        return task.result
    sent = email_service.send(task.payload["to"], task.payload["subject"], task.payload["body"])
    task.status = "sent"
    task.result = {**task.result, **sent, "sent_at": now.isoformat()}
    audit.append(db, approver, "email.sent", "agent_task", task.id,
                 {"to": task.payload["to"], "subject": task.payload["subject"], "mode": sent["mode"],
                  "message_id": sent["message_id"], "body_sha256": audit.hashlib.sha256(
                      task.payload["body"].encode()).hexdigest()})
    return task.result
