import React, { useEffect, useState } from 'react'
import { api } from '../api.js'
import { Flags, Head, Rag, SourceTag, fmt, short, useLoad } from '../ui.jsx'

function Provenance({ p }) {
  if (!p || !Object.keys(p).length) return <span className="muted small">—</span>
  return (
    <div className="prov">
      {Object.entries(p).map(([k, v]) => k === 'precursors'
        ? v.map((x, i) => <div key={i}>precursor {x.cn_code} ×{x.mass_per_t} t/t @ {x.direct_see}: <b className={x.source === 'actual' ? 'link-ok' : ''}>{x.source}</b> · {x.ref}</div>)
        : <div key={k}>{k}: <b className={v.source === 'actual' ? 'link-ok' : ''}>{v.source}</b> · {v.ref}{v.verifier ? ` · verifier: ${v.verifier}` : ''}</div>)}
    </div>
  )
}

export default function Calculation({ ctx }) {
  const [periods] = useLoad('/periods')
  const [period, setPeriod] = useState(null)
  const [data, setData] = useState(null)
  const [runInfo, setRunInfo] = useState(null)
  const [open, setOpen] = useState({})
  useEffect(() => { if (periods && !period) setPeriod(periods.at(-1)) }, [periods])
  useEffect(() => { if (period) { setRunInfo(null); api(`/calc?period=${period}`).then(setData) } }, [period])
  const run = async () => {
    const r = await api('/calc/run', { method: 'POST', body: { period } })
    setData(r); setRunInfo(r); ctx.notify(`Calculation logged to audit chain as entry #${r.audit_seq}`)
  }
  return (
    <>
      <Head title="Embedded emissions calculation" sub="Pure deterministic engine over versioned rules. Same inputs → same output hash. No LLM involved.">
        <select value={period || ''} onChange={(e) => setPeriod(e.target.value)} className="btn">
          {(periods || []).map((p) => <option key={p}>{p}</option>)}
        </select>
        {ctx.can('analyst') && <button className="btn primary" onClick={run}>Run quarterly calculation</button>}
        <a className="btn" href="#/reports">Draft package →</a>
      </Head>
      {runInfo && <div className="banner ok small">Run recorded in audit chain · entry <b>#{runInfo.audit_seq}</b> · hash <span className="mono">{short(runInfo.audit_hash, 20)}</span> · <a href="#/audit">view chain</a></div>}
      {data && <>
        <div className="grid g4">
          <div className="card"><h3>Quantity</h3><div className="kpi">{fmt(data.totals.quantity_t)}<small>t</small></div></div>
          <div className="card"><h3>Counted emissions</h3><div className="kpi">{fmt(data.totals.counted_emissions_t, 1)}<small>tCO₂e</small></div>
            <div className="sub">+ {fmt(data.totals.embedded_indirect_t)} t indirect tracked (not counted for steel/Al)</div></div>
          <div className="card"><h3>Actual-data share</h3><div className="kpi">{fmt(data.totals.share_actual_pct, 1)}<small>%</small></div></div>
          <div className="card"><h3>Engine</h3><div className="mono small">{data.engine_version}</div>
            <div className="mono small muted">in {short(data.input_hash, 16)}</div><div className="mono small muted">out {short(data.output_hash, 16)}</div></div>
        </div>
        <div className="card" style={{ marginTop: 14 }}>
          <h3>Per CN code · {period}</h3>
          <div className="scroll"><table>
            <thead><tr><th>CN code</th><th>Sector</th><th className="num">Qty t</th><th className="num">Weighted SEE</th><th className="num">Direct tCO₂e</th><th className="num">Indirect (tracked)</th><th className="num">Counted tCO₂e</th><th>Basis</th><th>Status</th></tr></thead>
            <tbody>{data.by_cn.map((r) => (
              <tr key={r.cn_code}><td className="mono">{r.cn_code}</td><td>{r.sector}</td><td className="num">{fmt(r.quantity_t)}</td>
                <td className="num">{fmt(r.weighted_see, 4)}</td><td className="num">{fmt(r.embedded_direct_t, 1)}</td><td className="num muted">{fmt(r.embedded_indirect_t, 1)}</td>
                <td className="num"><b>{fmt(r.counted_emissions_t, 1)}</b></td><td><SourceTag v={r.source} /></td><td><Rag v={r.rag} /></td></tr>
            ))}</tbody>
          </table></div>
        </div>
        <div className="card" style={{ marginTop: 14 }}>
          <h3>Line detail · actual vs default with provenance <span className="sub" style={{ textTransform: 'none', letterSpacing: 0 }}>click a row</span></h3>
          <div className="scroll"><table>
            <thead><tr><th>Goods</th><th>Supplier / installation</th><th className="num">Direct SEE</th><th className="num">Indirect SEE</th><th className="num">Counted SEE</th><th className="num">Counted tCO₂e</th><th>Basis</th><th>Flags</th></tr></thead>
            <tbody>{data.lines.map((l) => (
              <React.Fragment key={l.goods_id}>
                <tr className="click" onClick={() => setOpen({ ...open, [l.goods_id]: !open[l.goods_id] })}>
                  <td><span className="mono">{l.cn_code}</span><div className="small muted">{l.description}</div></td>
                  <td>{l.supplier_name}<div className="small muted">{l.installation_name} · {l.origin_country}</div></td>
                  <td className="num">{fmt(l.direct_see, 4)}</td><td className="num muted">{fmt(l.indirect_see, 4)}{!l.indirect_in_scope && <div className="small">not counted</div>}</td>
                  <td className="num">{fmt(l.counted_see, 4)}</td><td className="num"><b>{fmt(l.counted_emissions_t, 1)}</b></td>
                  <td><SourceTag v={l.source} /></td><td style={{ maxWidth: 360 }}><Flags flags={l.flags} /></td>
                </tr>
                {open[l.goods_id] && <tr><td colSpan={8} style={{ background: '#fafbfc' }}>
                  <div className="grid g2">
                    <div><div className="small" style={{ fontWeight: 600 }}>Provenance per field</div><Provenance p={l.provenance} /></div>
                    <div><div className="small" style={{ fontWeight: 600 }}>Rule versions applied</div>
                      <div className="prov">{Object.entries(l.rules_applied).map(([k, v]) => <div key={k}>{k} @ {v}</div>)}</div></div>
                  </div>
                </td></tr>}
              </React.Fragment>
            ))}</tbody>
          </table></div>
        </div>
      </>}
    </>
  )
}
