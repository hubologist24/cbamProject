"""End-to-end demo flow through the real API + PostgreSQL (mirrors docs/DEMO_SCRIPT.md).

Requires a database (DATABASE_URL). RESETS the database. Skipped when no DB is reachable.
Run:  docker compose run --rm app pytest -q tests/test_demo_flow.py
"""
import pytest
import sqlalchemy as sa

from app.db import engine

try:
    engine.connect().close()
    DB_OK = True
except Exception:
    DB_OK = False

pytestmark = pytest.mark.skipif(not DB_OK, reason="no database reachable")


@pytest.fixture(scope="module")
def client():
    import sys
    from fastapi.testclient import TestClient

    from app import seed
    from app.main import app
    sys.argv = ["seed", "--reset"]
    seed.main()
    return TestClient(app)


def login(client, who):
    r = client.post("/api/auth/login", json={"email": f"{who}@balticsteel.example", "password": "demo1234"})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_full_demo_flow(client):
    an = login(client, "analyst")
    ad = login(client, "admin")

    # 1. dashboard: countdown + red/yellow/green goods + mock cost simulation
    d = client.get("/api/dashboard", headers=an).json()
    assert d["period"] == "2026-Q3"
    assert d["timeline"]["next"] is not None
    rag = {g["cn_code"]: g["rag"] for g in d["goods"]}
    assert rag == {"72085120": "green", "73063077": "green", "76042910": "yellow", "76011000": "red"}
    assert d["simulation"]["is_mock"] is True

    # 2. chaser: proposes data request to UA and non-responsive flag for CN; nothing for TR
    run = client.post("/api/agents/chaser/run", headers=an).json()
    steps = {p["supplier"]: p["step"] for p in run["proposals"]}
    assert steps == {"Dnipro Alu Profile LLC": "initial_request",
                     "Henan Huaxin Aluminium Co., Ltd.": "flag_non_responsive"}
    # idempotent: a second run does not duplicate proposals awaiting approval
    assert client.post("/api/agents/chaser/run", headers=an).json()["proposals"] == []

    q = client.get("/api/approvals", headers=an).json()
    email = next(i for i in q if i["kind"] == "email")
    esc = next(i for i in q if i["kind"] == "escalation")
    assert "precursor" in email["task"]["payload"]["body"].lower()

    # nothing sent before approval; inbox has nothing
    assert client.post("/api/inbox/poll", headers=an).json()["delivered"] == []

    # 3. human approves -> simulated send; acknowledge CN escalation
    r = client.post(f"/api/tasks/{email['task']['id']}/approve", headers=an, json={})
    assert r.json()["status"] == "sent" and r.json()["result"]["mode"] == "simulated"
    assert client.post(f"/api/tasks/{esc['task']['id']}/approve", headers=an, json={}).json()["status"] == "acknowledged"

    # 4. reply arrives -> extractor parses -> pending review, NOT used in calc yet
    inbox = client.post("/api/inbox/poll", headers=an).json()["delivered"]
    assert len(inbox) == 1 and inbox[0]["status"] == "awaiting_review"
    calc = client.get("/api/calc", params={"period": "2026-Q3"}, headers=an).json()
    ua_line = next(l for l in calc["lines"] if l["cn_code"] == "76042910")
    assert ua_line["rag"] == "yellow"
    assert any(f["code"] == "PENDING_REVIEW_IGNORED" for f in ua_line["flags"])

    review = next(i for i in client.get("/api/approvals", headers=an).json() if i["kind"] == "data_review")
    sub = review["submission"]
    assert sub["precursors"][0]["direct_see"] == 1.71
    assert "verification_ref" in review["extraction"]["low_confidence_fields"]

    # 5. analyst verifies -> green flips
    r = client.post(f"/api/submissions/{sub['id']}/review", headers=an, json={"approve": True, "note": "checked"})
    assert r.json()["status"] == "approved"
    d = client.get("/api/dashboard", headers=an).json()
    rag = {g["cn_code"]: g["rag"] for g in d["goods"]}
    assert rag["76042910"] == "green" and rag["76011000"] == "red"

    # 6. audited quarterly calc + report draft + admin sign-off + exports
    run = client.post("/api/calc/run", headers=an, json={"period": "2026-Q3"}).json()
    assert run["audit_seq"] > 0
    rep = client.post("/api/reports/draft", headers=an, json={"period": "2026-Q3"}).json()
    assert client.post(f"/api/tasks/{rep['id']}/approve", headers=an, json={}).status_code == 403  # analyst can't sign
    assert client.post(f"/api/tasks/{rep['id']}/approve", headers=ad, json={"note": "ok"}).json()["status"] == "signed"
    pkg = client.get(f"/api/reports/{rep['id']}/json", headers=an).json()
    assert pkg["sign_off"]["package_sha256"] == pkg["package_sha256"]
    line = next(l for l in pkg["package"]["lines"] if l["cn_code"] == "76042910")
    assert line["provenance"]["precursors"][0]["source"] == "actual"
    pdf = client.get(f"/api/reports/{rep['id']}/pdf", headers=an)
    assert pdf.content[:4] == b"%PDF"

    # 7. audit chain verifies, and the database refuses tampering
    v = client.get("/api/audit/verify", headers=an).json()
    assert v["valid"] and v["entries_checked"] > 60
    with engine.begin() as c:
        with pytest.raises(sa.exc.DBAPIError):
            c.execute(sa.text("UPDATE audit_log SET actor='mallory' WHERE seq=1"))

    # 8. simulation stored + savings from supplier data are positive
    sim = client.post("/api/simulation/run", headers=an).json()
    assert sim["simulation_id"] and sim["savings_from_supplier_data_base"][0]["eur"] > 0

    # 9. supplier portal (P1) works without login
    p = client.get("/api/portal/cn-hxalu-9b05e2").json()
    assert p["status"] == "red" and p["requested_items"]


def test_roles_enforced(client):
    an = login(client, "analyst")
    r = client.post("/api/rules", headers=an, json={"rule_key": "x", "version": "1", "effective_from": "2026-01-01",
                                                     "value": {}})
    assert r.status_code == 403
    assert client.get("/api/dashboard").status_code == 401
