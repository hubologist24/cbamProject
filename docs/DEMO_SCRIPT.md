# 10-minute demo script

**Before the pitch (2 min, off-stage)**
```bash
docker compose up -d
docker compose exec app python -m app.seed --reset
```
Open http://localhost:8000 and sign in as **Analyst** (prefilled; password `demo1234`). Open a second browser profile signed in as **Admin**, ready for step 7.
Numbers below are from a fresh seed. The countdown depends on today's date.

---

### 0:00 — Hook (30 s, no screen)
"Baltic Steel Trading OÜ in Tallinn imports Turkish steel, Ukrainian aluminium profiles and Chinese primary aluminium. Since January the CBAM definitive regime has applied: every tonne carries a carbon bill, worked out from data their suppliers have to provide. Today that happens in Excel and email. This is what it looks like with us."

### 0:30 — Dashboard: countdown + risk (1 min) · *Dashboard*
- **Countdown card:** days to the next regulatory milestone, **sale of CBAM certificates starts 1 Feb 2027**. "The timeline is config, not code. Jurists change dates without a deploy."
- **Goods at risk:** 1 red, 1 partial, 2 complete.
  - Red: Chinese unwrought aluminium. *Default value with 10% mark-up.*
  - Partial: Ukrainian bars. *Precursor emissions not reported.*
  - Green: Turkish hot-rolled coil and tubes, with verified actual data.
- **2026 certificate cost ≈ €88.9k** (MOCK prices, labelled as such). "Small this year, because only 2.5% of emissions are in the obligation in 2026."

### 1:30 — Cost simulation (45 s) · *same page, bottom*
- Bar chart: with supplier data vs defaults only, 2026 → 2034. "At full phase-in this importer pays about **€6M a year**. Without supplier data, about **€2.5M a year more**."
- Price chart carries a **MOCK FEED** badge. "There's a stub for the real EU ETS feed. We don't pretend."

### 2:15 — Agent chaser with approval (1.5 min) · *Suppliers & agents*
- Click **Run supplier-chaser agent**. The trace table shows the agent loop:
  - Turkish supplier: no missing data, no action.
  - Ukrainian supplier: missing item → `initial_request`.
  - Chinese supplier: already sent request → reminder → final reminder → `flag_non_responsive`.
- "The decision is a deterministic escalation policy. The LLM only writes the wording, and only if it keeps every required item and adds no numbers."
- Click **Review 2 proposal(s) →**. The email is drafted from the engine's data gap: *precursor SEE for CN 76042910*. Edit one word to show the human owns the text, then **Approve & send**. Toast: *simulated mode: logged, not delivered*.
- Chinese escalation: **Acknowledge — use default values**. "The importer makes that call and it's recorded."

### 3:45 — Extractor with HITL verification (1.5 min) · *Approval queue*
- Click **Check inbox (simulated)**. The Ukrainian reply arrives: an email plus `DAP_CBAM_emissions_2026.xlsx`.
- Extraction card: every field shows its value, a confidence bar and the **cell it came from** (`CBAM data!B13`). The verification reference was found in the email prose, so it sits at **70% and is highlighted**.
- "Status is `pending_review`. The calc engine ignores this row until a human verifies it. Unverified data never reaches a calculation. That's enforced in the engine and covered by tests."
- Type a note, **Verify & approve**.
- Go to **Dashboard**: Ukrainian bars are now **green**, and the actual-data share rises.

### 5:15 — Calculation table with provenance (1.5 min) · *Calculation*
- **Run quarterly calculation** (2026-Q3). Banner: *recorded in audit chain, entry #N*.
- Per-CN table: weighted SEE, direct, indirect (tracked, **not counted** for steel and aluminium in the definitive regime; it is a rule), basis and status.
- Click the **Dnipro** row. Provenance per field: own process `actual · emissions_submissions#4`, precursor 76011000 `actual`. Rule versions applied: `cbam.default_value_markup @ 2026.1`, and so on.
- Point at the Chinese row: `DEFAULT_VALUE_USED … 10% markup`.
- "The same inputs always give the same output hash. This is pure Python over versioned rules, with 27 unit tests. It is not a prompt."

### 6:45 — Report + sign-off (45 s) · *Reports*
- **Draft quarterly package**. The report-drafter compiles it from engine output, with no LLM.
- Switch to the **Admin** window → **Approval queue** → **Sign off package**. (The analyst can't: role-gated.)
- Back on Reports: **PDF** (signed, package sha256 in the footer, per-line provenance) and **JSON**.

### 7:30 — Audit hash chain (1 min) · *Audit trail*
- **Verify chain** → "Chain intact: recomputed N hashes from genesis."
- Expand an entry: the payload, prev_hash → hash.
- Optional live tamper attempt (terminal):
  ```bash
  docker compose exec db psql -U cbam -c "UPDATE audit_log SET actor='mallory' WHERE seq=1"
  # ERROR:  audit_log is append-only (attempted UPDATE)
  ```
- "Every calculation, approval, send and sign-off is here. Regulator-ready evidence."

### 8:30 — Rules-as-config (30 s) · *Rules (config)*
- Show `cbam.default_value_markup` with versions `2023.1` (transitional, 0%) and `2026.1` (definitive). "When the omnibus changed the rules, this is all that had to change."

### 9:00 — Network effect close (1 min) · *Suppliers → Supplier portal link*
- Open the Chinese supplier's portal link. It's a read-only page showing exactly what we need from them.
- "Ege Hadde's verified data is now on file. When the next Estonian trader buying from that mill signs up, they're green on day one."
- **"Every supplier dataset we collect makes the next importer onboarding instant."**

---
**Fallbacks:** if something misbehaves, run `docker compose exec app python -m app.seed --reset` and reload (10 s). The full flow is also replayed automatically by `tests/test_demo_flow.py`.
