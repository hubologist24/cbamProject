# Architecture

```
                         ┌──────────────────────────── React UI (dark sidebar) ────────────────────────────┐
                         │ Dashboard · Approval queue · Suppliers & agents · Calculation · Reports · Audit · Rules │
                         └───────────────────────────────────────┬─────────────────────────────────────────┘
                                                                 │ REST /api (bearer token, roles admin/analyst/viewer)
┌────────────────────────────────────────────── FastAPI (app/main.py) ─────────────────────────────────────────────┐
│                                                                                                                    │
│   AGENT LAYER (may propose, may parse — may NOT decide law or numbers)        HUMAN GATES                          │
│   ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐          ┌──────────────────────────────┐     │
│   │ SUPPLIER-CHASER  │  │ DATA-EXTRACTOR   │  │ REPORT-DRAFTER   │  ──────► │ approve email / escalation   │     │
│   │ observe→decide→  │  │ XLSX/CSV/PDF/text│  │ package from     │          │ verify extracted data        │     │
│   │ draft→guard→     │  │ → pending_review │  │ engine output    │          │ admin sign-off of package    │     │
│   │ propose          │  │ (+ confidence)   │  │ (no LLM)         │          └──────────────────────────────┘     │
│   └────────┬─────────┘  └────────┬─────────┘  └────────┬─────────┘                                               │
│            │ reads flags          │ writes rows          │ reads results                                           │
│   ┌────────▼──────────────────────▼──────────────────────▼─────────┐     ┌──────────────────────────────┐        │
│   │ DETERMINISTIC CALC ENGINE  app/calc/engine.py                   │◄────│ RuleSet (effective-dated)    │        │
│   │ pure functions · Decimal arithmetic · input/output sha256       │     │ from regulatory_rules table  │        │
│   └─────────────────────────────────────────────────────────────────┘     └──────────────────────────────┘        │
│            every run, approval, send, extraction, sign-off ──► audit.append()                                       │
└────────────────────────────────────────────────────────────┬──────────────────────────────────────────────────────┘
                                                             │
┌──────────────────────────────────────────── PostgreSQL 16 ▼──────────────────────────────────────────────────────┐
│ importers · users · suppliers · installations · goods · emissions_submissions · emission_factors                    │
│ regulatory_rules (versioned) · certificate_simulations · agent_tasks · audit_log (append-only, hash-chained)        │
└─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

Deployment: one `docker compose up` → `db` (Postgres) + `app` (multi-stage image: Node builds the UI, Python serves API + static files). The seed runs on boot if the DB is empty.

## Why this is not a wrapper

### 1. The numbers come from a deterministic engine, not a model
`app/calc/engine.py` is a pure module: no database, network, LLM or clock. Given goods lines, supplier submissions, default values and a `RuleSet`, it returns per-line and per-CN-code embedded emissions, a source label (`actual` / `mixed` / `default`), data-quality flags and **per-field provenance** (e.g. `emissions_submissions#4/precursor:76011000`, `emission_factors#3 v2026.mock1 (+10% markup)`).

Method encoded (shape only; values come from rules):

```
SEE(good)   = own attributed direct emissions/t + Σ precursor mass/t × SEE(precursor)
counted SEE = direct SEE + (indirect SEE  if the sector's indirect emissions are in scope)
embedded    = counted SEE × quantity
obligation  = embedded × phase-in % (planning proxy) − carbon price paid abroad
```

What the engine does in edge cases:
- Data awaiting review is never used (`PENDING_REVIEW_IGNORED`).
- In the definitive regime, unverified actual data falls back to defaults (`UNVERIFIED_ACTUAL_IGNORED`).
- A complex good whose precursor isn't declared falls back to the whole-good default (`INCOMPLETE_COMPLEX_GOOD`). A precursor without verified data falls back to the precursor default, and the line becomes `mixed`.
- A missing default value is an error (`NO_DEFAULT_VALUE`), never a silent zero. A missing rule raises an exception.
- Zero quantity gives zero emissions with no division error. De minimis importers are exempt. Values that deviate implausibly from defaults are flagged but not blocked.

Every run hashes its inputs and outputs (`canonical_hash`). The same inputs give the same hash whatever order they arrive in. This is covered by 27 unit tests, which load the **same `rules.json` the database is seeded from**, so they also guard the shipped configuration.

### 2. Rules are configuration, versioned by effective date
Each `regulatory_rules` row has a `rule_key`, `version`, `effective_from`, a JSON `value`, a `legal_ref` and a `verify_note`. For each line, the engine picks the latest version that is effective on the **period start date**. That's why the 2023 transitional rules (no mark-up, unverified data OK, indirect emissions counted) and the 2026 definitive rules can both live in the table at once. Rules are never edited in place: an admin adds a new version (Rules page or `POST /api/rules`), and that is audit-logged. Every line result records which rule versions produced it (`rules_applied`). One test, `test_new_rule_version_takes_effect_without_code_change`, shows a mid-year amendment changing Q3 but not Q2.

### 3. Hash-chained, append-only audit log
`hash_n = sha256(hash_{n-1} ‖ canonical_json(seq, ts, actor, action, entity, payload))`. Appends serialise on a Postgres advisory lock, so the chain can't fork. A `BEFORE UPDATE OR DELETE` row trigger and a `BEFORE TRUNCATE` trigger raise an exception. The **Verify chain** button recomputes every hash from genesis.

Logged events: calculation runs (input/output hash, rule versions, approved submission IDs), agent proposals, human approvals and edits to drafts (with a hash of the original body), simulated sends, inbound emails (message hash), extractions (fields and confidence), data approvals (before/after values), report drafts (package sha256) and sign-offs.

**Known limit:** a Postgres superuser can disable the trigger. The planned mitigation is to anchor the head hash periodically to an external timestamping service (see FAQ).

### 4. Bounded agents with human-in-the-loop
Each agent is a short, explicit Python loop with no framework:

| Agent | Allowed to | Not allowed to | Gate |
|---|---|---|---|
| Supplier-chaser | Read engine flags; pick the next escalation step from `agent.chaser_policy` (request → reminder → final reminder → flag non-responsive, 7 days apart, 30-day cooldown after a flag); draft from 3 templates | Send anything; invent requirements. Optional LLM rewording is thrown away if a required item disappears or any new number appears | Analyst approves (and can edit) every email; analyst acknowledges the escalation |
| Data-extractor | Parse XLSX/CSV/PDF/email text with a deterministic label-synonym parser plus regex; record confidence and cell-level provenance; optional LLM fallback that only keeps values quoted **verbatim** from the source | Write anything except `status='pending_review'`; low-confidence fields are highlighted | Analyst verifies or rejects; approving supersedes the previous submission |
| Report-drafter | Build the JSON package and the narrative from engine output; freeze it with sha256 | Use an LLM at all | Admin-only sign-off binds the package hash into the audit chain |

The LLM client (`app/llm.py`) works with any OpenAI-compatible endpoint, and every caller has a deterministic fallback. With no API key the whole product runs offline, and the demo runs that way.

## Data model (key columns)
- `goods`: importer, installation, CN code, period (`2026-Q3`), quantity, origin, customs ref
- `emissions_submissions`: installation, CN, period (quarter or year), direct/indirect SEE, `precursors` JSON, verification flag + verifier + reference, carbon price paid, `status` (pending_review / approved / rejected / superseded), extraction confidence per field, reviewer
- `agent_tasks`: agent, task_type, status machine, escalation level, payload (draft / message), result (send receipt, extraction output, sign-off)
- `audit_log`: seq, ts, actor, action, entity, `payload_json` (canonical text, hashed exactly as stored), prev_hash, hash

## Simplifications (deliberate, flagged)
- Obligation = embedded emissions × phase-in %, which stands in for the benchmark-based free-allocation adjustment. It is for planning, and labelled as such.
- Quarterly packages are internal working files. The legal filing is the annual declaration.
- One tenant (one importer org) with roles admin, analyst and viewer.
