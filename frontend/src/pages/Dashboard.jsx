import React from 'react'
import { BarPairs, Head, LineChart, Rag, SourceTag, eur, fmt, useLoad } from '../ui.jsx'

export default function Dashboard() {
  const [d] = useLoad('/dashboard')
  if (!d) return <div className="muted">Loading…</div>
  const t = d.timeline
  const nx = t.next_regulatory || t.next
  const sim = d.simulation
  const y26a = sim.projection_actual[0], y26d = sim.projection_default_only[0]
  const y30 = sim.projection_actual.find((r) => r.year === 2030)
  const counts = d.goods.reduce((a, g) => ({ ...a, [g.rag]: (a[g.rag] || 0) + 1 }), {})
  const savings = sim.savings_from_supplier_data_base[0]?.eur

  return (
    <>
      <Head title="Compliance dashboard" sub={`Definitive CBAM regime · latest import period ${d.period}`}>
        <a className="btn" href="#/approvals">Approval queue ({d.approval_queue_count})</a>
      </Head>

      <div className="grid g4">
        <div className="card countdown">
          <h3>Next regulatory milestone</h3>
          <div className="kpi">{nx.days_from_today}<small style={{ color: '#8b949e' }}>days</small></div>
          <div className="sub">{nx.date} — {nx.label}</div>
          {t.next && t.next !== nx && <div className="sub" style={{ marginTop: 6, color: '#8b949e' }}>
            {t.next.label} — in {t.next.days_from_today} d</div>}
        </div>
        <div className="card">
          <h3>Goods data status · {d.period}</h3>
          <div className="row" style={{ gap: 14 }}>
            <div><div className="kpi" style={{ color: 'var(--red)' }}>{counts.red || 0}</div><div className="sub">at risk</div></div>
            <div><div className="kpi" style={{ color: 'var(--yellow)' }}>{counts.yellow || 0}</div><div className="sub">partial</div></div>
            <div><div className="kpi" style={{ color: 'var(--green)' }}>{counts.green || 0}</div><div className="sub">complete</div></div>
          </div>
        </div>
        <div className="card">
          <h3>Embedded emissions · {d.period}</h3>
          <div className="kpi">{fmt(d.totals.counted_emissions_t)}<small>tCO₂e</small></div>
          <div className="sub">{fmt(d.totals.share_actual_pct, 1)}% from verified supplier data · {fmt(d.totals.quantity_t)} t imported</div>
        </div>
        <div className="card">
          <h3>2026 certificate cost <span className="tag mock">MOCK PRICES</span></h3>
          <div className="kpi">{eur(y26a.base.cost_eur)}</div>
          <div className="sub">est. full year · {fmt(y26a.certificates_gross)} certs @ phase-in {y26a.phase_in_pct}% · range {eur(y26a.low.cost_eur)}–{eur(y26a.high.cost_eur)}</div>
        </div>
      </div>

      <div className="grid g21" style={{ marginTop: 14 }}>
        <div className="card">
          <h3>Goods at risk · {d.period}<span className="sub" style={{ textTransform: 'none', letterSpacing: 0 }}>red = EU default values (with mark-up) used</span></h3>
          <div className="scroll">
            <table>
              <thead><tr><th>Status</th><th>CN code</th><th>Goods</th><th>Supplier</th><th className="num">Qty t</th><th className="num">tCO₂e</th><th>Basis</th><th>Issue</th></tr></thead>
              <tbody>
                {d.goods.map((g) => (
                  <tr key={g.goods_id} className="click" onClick={() => { window.location.hash = '#/suppliers' }}>
                    <td><Rag v={g.rag} /></td>
                    <td className="mono">{g.cn_code}</td>
                    <td>{g.description}</td>
                    <td>{g.supplier} <span className="muted small">({g.origin})</span></td>
                    <td className="num">{fmt(g.quantity_t)}</td>
                    <td className="num">{fmt(g.counted_emissions_t)}</td>
                    <td><SourceTag v={g.source} /></td>
                    <td className="small muted" style={{ maxWidth: 260 }}>{g.issues[0] || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <div className="card">
          <h3>Compliance timeline</h3>
          <div className="timeline">
            {t.milestones.map((m, i) => (
              <div key={i} className={`ms ${m.past ? 'past' : ''} ${t.next && m.date === t.next.date ? 'next' : ''}`}>
                <span className="d">{m.date}</span><span className="dot" /><span>{m.label}</span>
              </div>
            ))}
          </div>
          <div className="sub" style={{ marginTop: 8 }}>Dates are configuration (rule <code>cbam.timeline</code>) — VERIFY before use.</div>
        </div>
      </div>

      <div className="grid g2" style={{ marginTop: 14 }}>
        <div className="card">
          <h3>Certificate cost projection (base scenario) <span className="tag mock">MOCK PRICES</span></h3>
          <BarPairs rows={sim.projection_actual.map((a, i) => ({ label: String(a.year), a: a.base.cost_eur, b: sim.projection_default_only[i].base.cost_eur }))} />
          <div className="legend">
            <span><i style={{ background: '#18212b' }} />With collected supplier data</span>
            <span><i style={{ background: '#e8a26d' }} />Default values only</span>
          </div>
          <div className="hr" />
          <div className="row small">
            <div>Verified supplier data saves <b>{eur(savings)}</b> in 2026 → <b>{eur(sim.projection_default_only.at(-1).base.cost_eur - sim.projection_actual.at(-1).base.cost_eur)}</b> / yr at full phase-in (2034).</div>
          </div>
          <div className="sub" style={{ marginTop: 4 }}>
            Annualised from {sim.quarters_available} quarter(s): {fmt(sim.annual_counted_tco2e_actual_path)} tCO₂e/yr. 2030 (phase-in {y30?.phase_in_pct}%): {eur(y30?.base.cost_eur)}.
            Phase-in % is a planning proxy for the free-allocation adjustment (rule <code>cbam.obligation_phase_in</code>).
          </div>
        </div>
        <div className="card">
          <h3>EU ETS price, €/tCO₂e <span className="tag mock">MOCK FEED — NOT MARKET DATA</span></h3>
          <LineChart unit="€" points={sim.monthly_prices.map((p) => ({ x: p.month, y: p.eur }))} />
          <div className="sub">{sim.price_label}. Stub for a real feed: <code>app/pricing.py · EUETSPriceFeed</code>. 2026 certificates priced at quarterly average of auction prices (rule <code>cbam.certificates</code>).</div>
          <div className="hr" />
          <h3>Suppliers</h3>
          {d.suppliers.map((s) => (
            <div key={s.id} className="row" style={{ justifyContent: 'space-between', padding: '4px 0' }}>
              <span>{s.name} <span className="muted small">{s.country}</span></span><Rag v={s.rag} />
            </div>
          ))}
        </div>
      </div>
    </>
  )
}
