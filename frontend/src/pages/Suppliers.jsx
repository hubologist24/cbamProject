import React, { useState } from 'react'
import { api } from '../api.js'
import { Head, Rag, dt, fmt, useLoad } from '../ui.jsx'

const LADDER = ['initial_request', 'reminder', 'final_reminder', 'flag_non_responsive']
const LABEL = { initial_request: 'Data request', reminder: 'Reminder', final_reminder: 'Final reminder', flag_non_responsive: 'Flag non-responsive' }

function SupplierCard({ s, ctx, reload }) {
  const [detail, reloadDetail] = useLoad(`/suppliers/${s.id}`, [s])
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const [file, setFile] = useState(null)
  const [busy, setBusy] = useState(false)
  const tasks = detail?.tasks || []
  const chase = tasks.filter((t) => t.agent === 'supplier_chaser')
  // current cycle = tasks after the last closed one
  let cycle = []
  chase.forEach((t) => { if (['replied', 'acknowledged'].includes(t.status)) cycle = [t]; else if (t.status !== 'rejected') cycle.push(t) })

  const upload = async () => {
    setBusy(true)
    const f = new FormData()
    if (file) f.append('file', file)
    f.append('text', text)
    try {
      const r = await api(`/suppliers/${s.id}/upload`, { method: 'POST', form: f })
      ctx.notify(`Extractor: ${r.status} (confidence ${r.result.overall_confidence ?? '—'}) — see approval queue`)
      setText(''); setFile(null); reloadDetail(); reload()
    } catch (e) { ctx.notify(e.message) }
    setBusy(false)
  }

  return (
    <div className="card supplier">
      <div className="top">
        <div>
          <h4>{s.name}</h4>
          <div className="sub">{s.country} · {s.contact_name} · <span className="mono">{s.contact_email}</span></div>
          {s.installations.map((i) => <div key={i.id} className="sub">Installation <span className="mono">{i.code}</span> — {i.name} ({i.route})</div>)}
        </div>
        <Rag v={s.rag} />
      </div>
      {s.missing_items.length > 0
        ? <div><div className="small" style={{ fontWeight: 600 }}>Data still needed</div><ul>{s.missing_items.map((m, i) => <li key={i}>{m}</li>)}</ul></div>
        : <div className="small" style={{ color: 'var(--green)' }}>✓ All required verified data on file</div>}

      <div>
        <div className="small" style={{ fontWeight: 600 }}>Supplier-chaser escalation ladder (current cycle)</div>
        <div className="steps">
          {LADDER.map((step, i) => {
            const t = cycle.find((c) => c.task_type === step)
            const done = t && ['sent', 'replied', 'acknowledged'].includes(t.status)
            return (
              <div key={step} className={`step ${done ? 'done' : ''}`}>
                <span className="n">{i + 1}</span>
                <span>{LABEL[step]}</span>
                <span className="small muted">{t ? `${t.status.replace('_', ' ')} · ${dt(t.result?.sent_at || t.updated_at)}` : '—'}</span>
              </div>
            )
          })}
        </div>
      </div>

      <div className="row small">
        <a href={`#/portal/${s.portal_token}`} target="_blank" rel="noreferrer">Supplier portal link ↗</a>
        <span className="spacer" />
        <button className="btn sm" onClick={() => setOpen(!open)}>{open ? 'Hide' : 'History & manual upload'}</button>
      </div>

      {open && detail && (
        <div>
          <div className="hr" />
          <div className="small" style={{ fontWeight: 600 }}>Emissions submissions</div>
          <table>
            <thead><tr><th>#</th><th>CN</th><th>Period</th><th className="num">Direct</th><th className="num">Indirect</th><th>Precursors</th><th>Verified</th><th>Status</th></tr></thead>
            <tbody>{detail.submissions.map((x) => (
              <tr key={x.id}><td className="mono">{x.id}</td><td className="mono">{x.cn_code}</td><td>{x.period}</td>
                <td className="num">{fmt(x.direct_see, 2)}</td><td className="num">{fmt(x.indirect_see, 2)}</td>
                <td className="small">{(x.precursors || []).map((p) => `${p.cn_code} ×${p.mass_per_t}: ${p.direct_see ?? 'missing'}`).join('; ') || '—'}</td>
                <td>{x.third_party_verified ? <span className="tag ok">yes</span> : <span className="tag warn">no</span>}</td>
                <td><span className={`tag ${x.status === 'approved' ? 'ok' : x.status === 'pending_review' ? 'warn' : ''}`}>{x.status}</span></td></tr>
            ))}</tbody>
          </table>
          <div className="small" style={{ fontWeight: 600, marginTop: 12 }}>Agent task log</div>
          <table><tbody>{tasks.map((t) => (
            <tr key={t.id}><td className="mono small">#{t.id}</td><td className="small">{t.agent}</td><td>{t.title}</td><td><span className="tag">{t.status}</span></td><td className="small muted">{dt(t.created_at)}</td></tr>
          ))}</tbody></table>
          {ctx.can('analyst') && <>
            <div className="small" style={{ fontWeight: 600, marginTop: 12 }}>Manual: upload supplier reply (PDF / XLSX / CSV) or paste email text → DATA-EXTRACTOR</div>
            <div className="row" style={{ marginTop: 6 }}>
              <input type="file" accept=".pdf,.xlsx,.csv,.txt" onChange={(e) => setFile(e.target.files[0])} />
            </div>
            <textarea className="mail" style={{ minHeight: 80, marginTop: 6 }} placeholder="Paste email text (optional)" value={text} onChange={(e) => setText(e.target.value)} />
            <button className="btn" disabled={busy || (!file && !text)} onClick={upload}>Run extractor</button>
          </>}
        </div>
      )}
    </div>
  )
}

export default function Suppliers({ ctx }) {
  const [sup, reload] = useLoad('/suppliers')
  const [trace, setTrace] = useState(null)
  const [busy, setBusy] = useState(false)
  const run = async () => {
    setBusy(true)
    try {
      const r = await api('/agents/chaser/run', { method: 'POST' })
      setTrace(r)
      ctx.notify(r.proposals.length ? `Supplier-chaser proposed ${r.proposals.length} action(s) — awaiting your approval` : 'Supplier-chaser: no new actions')
      reload()
    } catch (e) { ctx.notify(e.message) }
    setBusy(false)
  }
  const poll = async () => {
    try {
      const r = await api('/inbox/poll', { method: 'POST' })
      ctx.notify(r.note); reload()
    } catch (e) { ctx.notify(e.message) }
  }
  return (
    <>
      <Head title="Suppliers & agents" sub="Supplier-chaser observes calc-engine data gaps, decides the escalation step, drafts — a human approves every send.">
        {ctx.can('analyst') && <>
          <button className="btn" onClick={poll}>Check inbox (simulated)</button>
          <button className="btn primary" disabled={busy} onClick={run}>Run supplier-chaser agent</button>
        </>}
      </Head>
      {trace && (
        <div className="card" style={{ marginBottom: 14 }}>
          <h3>Agent run trace <span className="sub" style={{ textTransform: 'none', letterSpacing: 0 }}>observe → decide → draft → guard → propose</span></h3>
          <table><thead><tr><th>Supplier</th><th>Observation</th><th>Steps already sent (cycle)</th><th>Decision</th></tr></thead>
            <tbody>{trace.trace.map((t, i) => (
              <tr key={i}><td>{t.supplier}</td><td>{t.observation}</td><td className="small">{(t.cycle_steps_sent || []).join(' → ') || '—'}</td>
                <td>{t.action ? <span className="tag dark">{t.action}</span> : <span className="muted small">{t.note || 'no action'}</span>}</td></tr>
            ))}</tbody></table>
          {trace.proposals.length > 0 && <div className="row" style={{ marginTop: 10 }}><a className="btn primary" href="#/approvals">Review {trace.proposals.length} proposal(s) →</a></div>}
        </div>
      )}
      <div className="grid g3">{(sup || []).map((s) => <SupplierCard key={s.id} s={s} ctx={ctx} reload={reload} />)}</div>
    </>
  )
}
