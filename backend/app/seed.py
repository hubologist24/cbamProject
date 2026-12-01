"""Seed the demo dataset. Idempotent: does nothing if already seeded (use --reset to rebuild).

    python -m app.seed            # seed if empty
    python -m app.seed --reset    # drop everything and reseed (only way to clear the append-only audit log)

All companies, people, installation codes and verifier names are FICTIONAL demo data.
"""
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import inspect, select, text

from . import audit
from .agents import drafter
from .auth import hash_password
from .db import Base, SessionLocal, engine
from .models import (
    AgentTask, EmissionFactor, EmissionsSubmission, Good, Importer, Installation, RegulatoryRule, Supplier, User,
)

SEED_DIR = Path(__file__).resolve().parents[1] / "seed_data"
NOW = datetime.now(timezone.utc)


def ago(days: float) -> datetime:
    return NOW - timedelta(days=days)


def create_schema(reset: bool):
    with engine.begin() as c:
        if reset:
            c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    Base.metadata.create_all(engine)
    with engine.begin() as c:
        c.execute(text(audit.TRIGGER_DDL))


def already_seeded() -> bool:
    if not inspect(engine).has_table("importers"):
        return False
    with SessionLocal() as db:
        return db.execute(select(Importer).limit(1)).first() is not None


def seed():
    db = SessionLocal()
    events = []  # buffered so the chain is appended in chronological order

    def A(_db, actor, action, etype, eid, payload, ts):
        events.append((ts, len(events), actor, action, etype, eid, payload))

    SYS = "system:seed"

    # ---- rules & default values (rules-as-config) ------------------------------------------------
    rules = json.loads((SEED_DIR / "rules.json").read_text())["rules"]
    for r in rules:
        row = RegulatoryRule(rule_key=r["rule_key"], version=r["version"],
                             effective_from=date.fromisoformat(r["effective_from"]), value=r["value"],
                             description=r["description"], legal_ref=r["legal_ref"], verify_note=r["verify_note"],
                             created_by="seed (jurist review pending)", created_at=ago(60))
        db.add(row)
        db.flush()
        A(db, SYS, "rule.version_loaded", "regulatory_rule", row.id,
          {"rule_key": row.rule_key, "version": row.version, "effective_from": r["effective_from"],
           "value": r["value"]}, ts=ago(60))
    for f in json.loads((SEED_DIR / "emission_factors.json").read_text())["factors"]:
        ef = EmissionFactor(**f)
        db.add(ef)
        db.flush()
        A(db, SYS, "default_value.loaded", "emission_factor", ef.id, f, ts=ago(60))

    # ---- importer & users ------------------------------------------------------------------------
    imp = Importer(name="Baltic Steel Trading OÜ", eori="EE102345678", country="EE", city="Tallinn",
                   address="Peterburi tee 46, 11415 Tallinn, Estonia",
                   declarant_status="application_submitted", declarant_ref="EE-CBAM-AD-2026-0147 (DEMO)")
    db.add(imp)
    db.flush()
    users = [
        User(importer_id=imp.id, email="admin@balticsteel.example", full_name="Kadri Tamm", role="admin",
             password_hash=hash_password("demo1234")),
        User(importer_id=imp.id, email="analyst@balticsteel.example", full_name="Martin Kask", role="analyst",
             password_hash=hash_password("demo1234")),
    ]
    db.add_all(users)
    db.flush()
    admin, analyst = users
    AN = f"user:{analyst.email} (analyst)"
    A(db, SYS, "importer.created", "importer", imp.id, {"name": imp.name, "eori": imp.eori}, ts=ago(59))
    for u in users:
        A(db, SYS, "user.created", "user", u.id, {"email": u.email, "role": u.role}, ts=ago(59))

    # ---- suppliers, installations ----------------------------------------------------------------
    tr = Supplier(importer_id=imp.id, name="Ege Hadde Çelik A.Ş.", country="TR", contact_name="Elif Yılmaz",
                  contact_email="e.yilmaz@egehadde.example", language="tr", portal_token="tr-egehadde-7f3a91",
                  notes="Responsive. Provided verified 2026 data incl. precursor for tubes.")
    ua = Supplier(importer_id=imp.id, name="Dnipro Alu Profile LLC", country="UA", contact_name="Oleksandr Bondarenko",
                  contact_email="o.bondarenko@dniproalu.example", language="uk", portal_token="ua-dniproalu-2c81d4",
                  notes="Partial data: own-process emissions verified; precursor (unwrought Al) data missing.")
    cn = Supplier(importer_id=imp.id, name="Henan Huaxin Aluminium Co., Ltd.", country="CN", contact_name="Li Wei",
                  contact_email="li.wei@hxalu.example", language="zh", portal_token="cn-hxalu-9b05e2",
                  notes="No response to CBAM data requests so far.")
    db.add_all([tr, ua, cn])
    db.flush()
    i_tr = Installation(supplier_id=tr.id, name="Aliağa EAF Rolling Mill", country="TR", city="İzmir",
                        installation_code="TR-INST-35-0042", production_route="EAF steelmaking + hot rolling")
    i_ua = Installation(supplier_id=ua.id, name="Dnipro Extrusion Plant", country="UA", city="Dnipro",
                        installation_code="UA-INST-12-0318", production_route="Casting + extrusion (purchased primary Al)")
    i_cn = Installation(supplier_id=cn.id, name="Gongyi Primary Smelter", country="CN", city="Gongyi, Henan",
                        installation_code="CN-INST-41-2207", production_route="Hall-Héroult primary smelting")
    db.add_all([i_tr, i_ua, i_cn])
    db.flush()
    for s, i in ((tr, i_tr), (ua, i_ua), (cn, i_cn)):
        A(db, AN, "supplier.onboarded", "supplier", s.id,
          {"name": s.name, "country": s.country, "installation": i.installation_code}, ts=ago(58))

    # ---- goods: 4 CN codes x 2 quarters (6 months) -----------------------------------------------
    goods_spec = [
        (i_tr, "72085120", "Hot-rolled flat steel, coils, >10 mm", "TR", {"2026-Q2": 4200, "2026-Q3": 3850}),
        (i_tr, "73063077", "Welded steel tubes, circular, other", "TR", {"2026-Q2": 1150, "2026-Q3": 1320}),
        (i_ua, "76042910", "Aluminium alloy bars and profiles", "UA", {"2026-Q2": 640, "2026-Q3": 710}),
        (i_cn, "76011000", "Unwrought aluminium, not alloyed", "CN", {"2026-Q2": 880, "2026-Q3": 920}),
    ]
    n = 0
    for inst, code, desc, origin, qty in goods_spec:
        for period, q in qty.items():
            n += 1
            g = Good(importer_id=imp.id, installation_id=inst.id, cn_code=code, description=desc, period=period,
                     quantity_t=q, origin_country=origin, customs_ref=f"26EE{4100000 + n * 137:010d}")
            db.add(g)
            db.flush()
            A(db, "system:customs_import", "goods.imported", "goods", g.id,
              {"cn_code": code, "period": period, "quantity_t": q, "origin": origin, "customs_ref": g.customs_ref},
              ts=ago(55 if period == "2026-Q2" else 20))

    # ---- chase history ---------------------------------------------------------------------------
    def chase(sup, step, level, days, status, parent=None, items=None):
        t = AgentTask(agent="supplier_chaser", task_type=step, status=status, supplier_id=sup.id, period="2026",
                      escalation_level=level, parent_task_id=parent,
                      title=f"{step.replace('_', ' ').capitalize()} to {sup.name}",
                      payload={"to": sup.contact_email, "subject": f"CBAM emissions data request ({step})",
                               "body": "(historical seeded message)", "required_items": items or [],
                               "template": step},
                      result={"mode": "simulated", "sent_at": ago(days).isoformat()},
                      decided_by=analyst.id, decided_at=ago(days), created_at=ago(days + 0.1), updated_at=ago(days))
        db.add(t)
        db.flush()
        A(db, AN, "email.sent", "agent_task", t.id, {"to": sup.contact_email, "step": step,
                                                                 "mode": "simulated"}, ts=ago(days))
        return t

    t_tr = chase(tr, "initial_request", 1, 50, "replied", items=["Verified SEE for CN 72085120, 73063077, 2026"])
    t_ua = chase(ua, "initial_request", 1, 42, "replied", items=["Verified SEE for CN 76042910, 2026"])

    # ---- submissions -----------------------------------------------------------------------------
    def submission(inst, code, direct, indirect, precursors, verifier, ref, days, src_task):
        s = EmissionsSubmission(installation_id=inst.id, cn_code=code, period="2026", direct_see=direct,
                                indirect_see=indirect, precursors=precursors, third_party_verified=True,
                                verifier_name=verifier, verification_ref=ref, status="approved",
                                source="email_extraction", source_task_id=src_task, extraction_confidence=0.96,
                                field_confidence={}, reviewed_by=analyst.id, reviewed_at=ago(days - 1),
                                review_note="Checked against verification statement PDF.", created_at=ago(days))
        db.add(s)
        db.flush()
        A(db, "agent:data_extractor", "extraction.completed", "emissions_submission", s.id,
          {"cn_code": code, "direct_see": direct, "indirect_see": indirect, "precursors": precursors,
           "confidence": 0.96}, ts=ago(days))
        A(db, AN, "submission.approved", "emissions_submission", s.id,
          {"note": s.review_note, "verifier": verifier, "verification_ref": ref}, ts=ago(days - 1))
        return s

    ex_tr = AgentTask(agent="data_extractor", task_type="extract_reply", status="verified", supplier_id=tr.id,
                      title=f"Extract emissions data from {tr.name} reply", parent_task_id=t_tr.id,
                      payload={"attachments": [{"filename": "EgeHadde_CBAM_2026_verified.pdf"}]},
                      result={"overall_confidence": 0.96}, created_at=ago(45), updated_at=ago(44))
    ex_ua = AgentTask(agent="data_extractor", task_type="extract_reply", status="verified", supplier_id=ua.id,
                      title=f"Extract emissions data from {ua.name} reply", parent_task_id=t_ua.id,
                      payload={"attachments": [{"filename": "DAP_emissions_2026_v1.xlsx"}]},
                      result={"overall_confidence": 0.93}, created_at=ago(36), updated_at=ago(35))
    db.add_all([ex_tr, ex_ua])
    db.flush()
    verifier_tr = "Anatolia Verification Services (accredited, DEMO)"
    submission(i_tr, "72085120", 1.38, 0.36, [], verifier_tr, "VER-2026-TR-0042", 45, ex_tr.id)
    submission(i_tr, "73063077", 0.09, 0.06,
               [{"cn_code": "72085120", "mass_per_t": 1.04, "direct_see": 1.38, "indirect_see": 0.36,
                 "third_party_verified": True, "source_installation": "TR-INST-35-0042 (own)"}],
               verifier_tr, "VER-2026-TR-0043", 45, ex_tr.id)
    submission(i_ua, "76042910", 0.24, 0.71,
               [{"cn_code": "76011000", "mass_per_t": 1.03, "direct_see": None, "indirect_see": None,
                 "third_party_verified": False, "source_installation": "unknown (purchased)"}],
               "TUV Demo Cert Ukraine (DEMO)", "VS-UA-2026-0612", 36, ex_ua.id)

    # Chinese supplier: three requests, no reply -> next chaser run proposes the non-responsive flag
    c1 = chase(cn, "initial_request", 1, 30, "sent", items=["Verified SEE for CN 76011000, 2026"])
    chase(cn, "reminder", 2, 22, "sent", parent=c1.id, items=["Verified SEE for CN 76011000, 2026"])
    chase(cn, "final_reminder", 3, 12, "sent", parent=c1.id, items=["Verified SEE for CN 76011000, 2026"])

    for ts, _, actor, action, etype, eid, payload in sorted(events, key=lambda e: (e[0], e[1])):
        audit.append(db, actor, action, etype, eid, payload, ts=ts)
    db.commit()

    # ---- a signed Q2 package (made today via the real drafter, so the chain shows it) ------------
    task = drafter.draft(db, "2026-Q2", f"user:{analyst.email} (analyst)")
    drafter.sign_off(db, task, admin.id, f"user:{admin.email} (admin)", "Q2 internal package approved (seed).")
    db.commit()
    count = db.execute(text("SELECT count(*) FROM audit_log")).scalar()
    print(f"Seeded demo dataset. audit_log entries: {count}")
    db.close()


def main():
    reset = "--reset" in sys.argv
    create_schema(reset)
    if already_seeded() and not reset:
        print("Database already seeded - skipping (use --reset to rebuild).")
        return
    seed()


if __name__ == "__main__":
    main()
