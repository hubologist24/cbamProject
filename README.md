# CBAM Desk — compliance agent for EU importers (MVP)

Agentic CBAM compliance for importers of steel, aluminium, cement, fertilisers, hydrogen and electricity:
collect installation-level emissions data from suppliers, compute embedded emissions **deterministically**
from versioned rules, draft the compliance package, and simulate certificate costs.
Every agent side effect passes a human approval and lands in a hash-chained audit log.

## Run it

```bash
docker compose up --build        # first run ~2 min; seeds the demo automatically
open http://localhost:8000
```

| User | Email | Password |
|---|---|---|
| Analyst | `analyst@balticsteel.example` | `demo1234` |
| Admin (report sign-off, rules) | `admin@balticsteel.example` | `demo1234` |

Reset the demo to its starting state (run this before every pitch):

```bash
docker compose exec app python -m app.seed --reset
```

Tests (27 calc-engine unit tests + 2 end-to-end API tests that replay the demo; **the e2e tests reset the DB**):

```bash
docker compose exec app pytest -v
docker compose exec app python -m app.seed --reset   # restore demo state afterwards
```

## What's real vs mocked

| Area | Status |
|---|---|
| Calc engine, rules-as-config, audit hash chain, HITL approvals, PDF/JSON export | Real, tested |
| Regulatory values (CN scope, mark-ups, phase-in, de minimis, dates) | Seeded config — **VERIFY** against Reg. (EU) 2023/956 as amended by (EU) 2025/2083 + implementing acts |
| Default values (`emission_factors`) | **MOCK** numbers |
| EU ETS / certificate prices | **MOCK** series (`app/pricing.py` has the stub for a real feed) |
| Email | `EMAIL_MODE=simulated` logs instead of sending; SMTP/Resend supported |
| Supplier replies | Seeded fixture delivered by "Check inbox (simulated)" |
| LLM | Optional. Blank `LLM_API_KEY` = deterministic offline mode (the demo default). See `.env.example` |
| Companies, people, installations, verifiers | Fictional |

## Layout

```
backend/app/calc/engine.py     pure deterministic calculation engine (no DB/LLM/clock)
backend/app/audit.py           hash-chained append-only log + DB trigger
backend/app/agents/            chaser.py · extractor.py · drafter.py  (bounded agents)
backend/app/services.py        DB <-> engine glue, simulation, timeline
backend/app/main.py            FastAPI
backend/seed_data/             rules.json (regulatory config), emission_factors.json (MOCK defaults)
backend/tests/                 engine unit tests + end-to-end demo flow
frontend/src/                  React UI (Vite)
docs/  pitch/                  committee material
```

Docs: [Architecture](docs/ARCHITECTURE.md) · [Moat](docs/MOAT.md) · [Demo script](docs/DEMO_SCRIPT.md) ·
[Committee FAQ](docs/COMMITTEE_FAQ.md) · [Pilot outreach](docs/PILOT_OUTREACH.md) · [Slides](pitch/slides-outline.md)
# cbamProject
