import React, { useEffect, useState } from 'react'
import { api, fileUrl } from '../api.js'
import { Head, dt, fmt, short, useLoad } from '../ui.jsx'

export default function Reports({ ctx }) {
  const [periods] = useLoad('/periods')
  const [reports, reload] = useLoad('/reports')
  const [period, setPeriod] = useState(null)
  useEffect(() => { if (periods && !period) setPeriod(periods.at(-1)) }, [periods])
  const draft = async () => {
    const t = await api('/reports/draft', { method: 'POST', body: { period } })
    ctx.notify(`REPORT-DRAFTER compiled ${period} package — awaiting admin sign-off`); reload()
  }
  const sign = async (id) => {
    try { await api(`/tasks/${id}/approve`, { method: 'POST', body: { note: 'Signed off from reports page' } }); ctx.notify('Signed — hash bound into audit chain'); reload() }
    catch (e) { ctx.notify(e.message) }
  }
  return (
    <>
      <Head title="Compliance packages" sub="REPORT-DRAFTER compiles straight from engine output (no LLM). JSON for systems, PDF for humans; both carry per-field provenance.">
        <select className="btn" value={period || ''} onChange={(e) => setPeriod(e.target.value)}>{(periods || []).map((p) => <option key={p}>{p}</option>)}</select>
        {ctx.can('analyst') && <button className="btn primary" onClick={draft}>Draft quarterly package</button>}
      </Head>
      <div className="card">
        <table>
          <thead><tr><th>#</th><th>Period</th><th>Status</th><th className="num">Counted tCO₂e</th><th className="num">Actual share</th><th>Package sha256</th><th>Signed</th><th>Created</th><th>Export</th></tr></thead>
          <tbody>{(reports || []).map((r) => (
            <tr key={r.id}>
              <td className="mono">{r.id}</td><td>{r.period}</td>
              <td><span className={`tag ${r.status === 'signed' ? 'ok' : 'warn'}`}>{r.status === 'signed' ? 'signed' : 'awaiting sign-off'}</span></td>
              <td className="num">{fmt(r.payload.summary?.counted_emissions_t, 1)}</td>
              <td className="num">{fmt(r.payload.summary?.share_actual_pct, 1)}%</td>
              <td className="mono small">{short(r.payload.package_sha256, 16)}</td>
              <td className="small">{r.status === 'signed' ? <>{r.result.signed_by}<div className="muted">audit #{r.result.audit_seq}</div></> : ctx.can('admin') ? <button className="btn sm dark" onClick={() => sign(r.id)}>Sign off</button> : '—'}</td>
              <td className="small muted">{dt(r.created_at)}</td>
              <td className="row"><a className="btn sm" href={fileUrl(`/reports/${r.id}/pdf`)} target="_blank" rel="noreferrer">PDF</a>
                <a className="btn sm" href={fileUrl(`/reports/${r.id}/json`)}>JSON</a></td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <div className="sub" style={{ marginTop: 10 }}>Quarterly packages are internal, pre-declaration working files. The legal filing is the annual CBAM declaration (first due for 2026 imports — see timeline).</div>
    </>
  )
}
