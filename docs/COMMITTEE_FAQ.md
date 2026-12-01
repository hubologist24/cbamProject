# Committee FAQ: hard questions, honest answers

**1. Why won't SAP, customs brokers or the big consultancies build this?**
Some will build part of it. ERP vendors will add CBAM fields to the import data they already have, but they don't chase suppliers in Turkey or Ukraine and they don't hold a cross-customer supplier dataset. Their model is per-tenant, so a network effect works against how they're set up. Customs brokers are paid per declaration and hold goods data, not installation emissions data; for most of them CBAM is a cost, not a product. Consultancies sell hours and can't afford to send three emails per supplier per year. Our wedge is the mid-sized importer (tens to hundreds of suppliers, no CBAM team) that none of these serve well. We can also integrate with them: our JSON package is built to be picked up.

**2. What's your unfair advantage?**
(a) The supplier data network compounds (see MOAT.md). (b) Architecture that holds up under audit: a deterministic engine, a hash-chained trail and human gates, as opposed to LLM output. (c) The Estonia angle: a team from the e-governance culture that treats evidence trails and digital identity as normal, plus local steel and aluminium traders as design partners. Estonia's import flows from Türkiye, Ukraine and China make Tallinn a realistic starting market.

**3. What if the regulation changes?**
It already has (Regulation (EU) 2025/2083 simplified the regime). The rules live in a versioned, effective-dated `regulatory_rules` table. A change means adding a version; old periods keep being calculated under old rules. Tests show a mid-year amendment changing Q3 but not Q2 with no code change. What would need code is a new *method* (e.g. replacing our phase-in proxy with the full benchmark-based adjustment), and that sits in one pure module with tests.

**4. Isn't this just an LLM wrapper?**
No. The LLM is optional and the demo runs with it switched off. It may only (a) reword emails (the output is thrown away if a required item disappears or a new number appears) and (b) act as a fallback extractor whose values must be quoted verbatim from the source. It never computes emissions or decides legal outcomes. All of that happens in `engine.py`, which has no network access.

**5. Are your regulatory values correct?**
Every seeded value is tagged **VERIFY** with a legal reference. Default values and prices are **MOCK**. Before any pilot, a CBAM jurist reviews `rules.json` and we load the Commission's published default values. The point of the MVP is that this review is a data change.

**6. What if a supplier sends wrong data?**
Three layers. Extraction confidence and cell-level provenance are shown to a human. Nothing is used until a human approves it. The engine applies a plausibility check (more than 60% deviation from the default is flagged). In the definitive regime, actual data also has to be verified by an accredited verifier, or the engine falls back to defaults. And every approval is in the audit chain with before/after values.

**7. Can't someone just edit the database?**
The application only appends. A database trigger blocks UPDATE, DELETE and TRUNCATE on `audit_log`, and the hash chain makes any edit detectable with one click. A Postgres superuser *could* disable the trigger. The next step is to anchor the head hash periodically to an external timestamping service. Estonia's KSI-blockchain heritage is a natural fit. This is not built yet.

**8. How do you make money?**
A SaaS subscription per importer, tiered by number of suppliers and installations (the work scales with suppliers, not tonnes), plus an add-on for certificate purchase planning. Suppliers use it for free. Pricing is a hypothesis to test in pilots, below the cost of the analyst hours it replaces.

**9. Why mid-sized importers if large ones pay more?**
Large importers already have CBAM projects with consultancies. Mid-sized importers sit above the de minimis threshold (50 t/yr in our config; VERIFY), so they carry the full obligation but have no team for it. They decide quickly, and each brings a long tail of suppliers into the network.

**10. What's built and what's a slide?**
Built and tested: the calc engine (27 unit tests), rules-as-config, hash-chained audit with DB trigger, three bounded agents with an approval queue, simulated email and inbox, PDF/JSON packages, a mock certificate simulation, roles, and a read-only supplier portal. Not built: real email inbox integration, the real ETS price feed, multi-tenancy, EU CBAM registry integration, the verifier (VVB) workflow, consent-based cross-importer data reuse, and external hash anchoring.

**11. What about data protection and commercial confidentiality for suppliers?**
Emissions data is commercially sensitive. Reuse across importers will require explicit supplier opt-in, per installation. The MVP never shares data across tenants (it is single-tenant).

**12. What's the next milestone?**
Two signed pilot LOIs from Estonian importers (see PILOT_OUTREACH.md), a jurist-verified rules set, and their real 2026 supplier lists loaded before the first quarterly holding check (31 Mar 2027; VERIFY).
