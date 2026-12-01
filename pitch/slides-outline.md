# 10-slide storyline

1. **Title.** CBAM Desk: carbon-border compliance on autopilot, with a human holding the pen. Tallinn. One line: "We turn supplier emails into regulator-ready CBAM evidence."

2. **The problem.** Since 1 Jan 2026, every tonne of imported steel, aluminium, cement and fertiliser carries a carbon obligation that depends on data held by a mill in Türkiye, Ukraine or China. Mid-sized importers chase that data in spreadsheets and email. Missing data means EU defaults with a mark-up.

3. **Why now.** A timeline graphic (from `cbam.timeline`; VERIFY): definitive regime 2026 → certificate sales Feb 2027 → first holding check Mar 2027 → first declaration Sep 2027. Obligation phase-in 2.5% → 48.5% (2030) → 100% (2034). A 12–18 month land-grab window.

4. **Product.** Four steps on one screen: chase suppliers → validate data → calculate deterministically → package + certificate plan. Dashboard screenshot (countdown, red/yellow/green, MOCK cost card).

5. **Live demo.** Chaser proposes → human approves → reply parsed → human verifies → line turns green → signed package → audit chain verifies. (DEMO_SCRIPT.md.)

6. **Why this is not a wrapper.** Deterministic engine (27 tests, same inputs give the same hash), rules-as-config with effective dates, hash-chained append-only audit, bounded agents with HITL. The LLM is optional; the demo runs offline.

7. **Moat.** The supplier data network: installation-level verified data, collected once and reused with supplier consent. "Every supplier dataset we collect makes the next importer onboarding instant." Diagram: importer ↔ installations graph.

8. **Market and model.** Wedge: mid-sized EU importers above de minimis, starting with Estonia and the Baltics, then the EU. SaaS per importer tiered by supplier count; free for suppliers. Value anchor: cost of defaults vs actual data (≈+40% in the demo scenario, MOCK prices).

9. **Traction plan and asks.** Status: working MVP. Next 90 days: jurist-verified rules, 2 pilot LOIs with Estonian traders, real inbox integration, consent-based data reuse. Ask: [amount / programme acceptance / intros to importers and a CBAM jurist].

10. **Team and the Estonia angle.** e-governance culture (evidence trails, digital identity, external timestamping planned for the audit chain), local design partners, honest about what's mocked. Close on the network-effect sentence.
