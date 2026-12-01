# Moat: the per-supplier emissions data network

## The thesis in one line
**Every supplier dataset we collect makes the next importer onboarding instant.**

## Why supplier data compounds
CBAM data is generated per **installation** (a specific mill or smelter), not per importer. A Turkish EAF mill exporting hot-rolled coil to ten EU traders has to give the *same* verified specific embedded emissions to all ten. Today each trader chases that mill separately, by email, with its own spreadsheet. The mill answers ten times or ignores the smaller buyers. Smaller buyers then fall back to EU default values, which carry a mark-up (10% in 2026 rising to 30% by 2028 in our seeded config; VERIFY).

When an importer chases a supplier through us, the result is a structured, verified, installation-level record (`installations` + `emissions_submissions` with verifier, reference and per-field provenance). With the supplier's consent, that record can be reused for the next importer who buys from the same installation:

| | 1st importer of a mill | 10th importer of the same mill |
|---|---|---|
| Supplier chasing | weeks, 3+ emails | none: data on file, supplier confirms reuse |
| Time to "green" | quarter-end scramble | at onboarding |
| Supplier burden | one more template | answer once, reuse for all EU buyers |

The two sides reinforce each other:
- **Importers** come for compliance, which is mandatory with deadlines and penalties. Each one brings its supplier list.
- **Suppliers** come because answering once is cheaper than answering every customer, and because verified actual data makes their product cheaper to import than default values do. In our demo, collected data saves the importer about €36k in 2026, rising to about €2.5M/yr at full phase-in (MOCK prices). That gives a mill a sales argument.

The asset that accrues is **a map of non-EU installations → verified SEE per CN code per year, plus who the verifier was**. Nobody holds it today. The Commission's registry holds operator registrations, not a commercial, importer-facing dataset with consent.

## Why now: a 12–18 month land-grab window
1. **Definitive regime has been live since 1 Jan 2026.** Importers are building up obligations on 2026 imports right now, and most of them are still working in spreadsheets.
2. **The pressure points are dated** (configured in `cbam.timeline`; VERIFY): certificate sales start 1 Feb 2027, the first quarterly holding check is 31 Mar 2027, and the first annual declaration plus surrender is due 30 Sep 2027. Each one forces an importer to choose a tool.
3. **The authorised-declarant process** sends every relevant importer through a formal onboarding step, which is a natural moment to adopt a system of record.
4. **Default-value mark-ups and phase-in both rise every year**, so the cost of *not* having supplier data grows each year (2.5% → 48.5% → 100% of emissions in the obligation proxy).
5. **Switching costs grow quickly.** Once a year of verified data, audit chain and signed packages live in one system, moving away means rebuilding the evidence trail. Whoever holds an importer's 2026 data is likely to keep it for 2027+.

After about 18 months, the large importers will have chosen ERP add-ons or consultancies, and the supplier graph will start to concentrate with whoever got there first. That is the window.

## What makes it defensible beyond data
- **Determinism + audit chain + HITL** (see ARCHITECTURE): a regulator-ready evidence trail that a generic LLM tool can't produce, and that customs brokers don't have the incentive to build.
- **Rules-as-config:** when the regulation changes (it already has, through the 2025 omnibus), we ship a rule version, not a release.
- **Supplier-side relationship:** the supplier portal (P1, read-only today) is where the network effect is captured. The consent-based "share once" flow is the next build step; it is not in the MVP.

## Honest risks
- Suppliers may refuse reuse consent. Mitigation: per-importer sharing is the default; reuse needs opt-in, and we lead with the benefit to the supplier.
- The Commission could publish installation data centrally. That would make our job easier for public fields, while verified commercial-grade data and the workflow stay with us.
- Big platforms (SAP, customs software) could bundle CBAM. See COMMITTEE_FAQ.
