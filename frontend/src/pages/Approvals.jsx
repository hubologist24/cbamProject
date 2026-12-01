import React, { useState } from 'react'
import { api, fileUrl } from '../api.js'
import { Conf, Head, dt, fmt, short, useLoad } from '../ui.jsx'

const FIELD_LABEL = {
  cn_code: 'CN code', period: 'Reporting period', direct_see: 'Direct SEE (tCO₂e/t)', indirect_see: 'Indirect SEE (tCO₂e/t)',
  precursor_cn: 'Precursor CN code', precursor_mass: 'Precursor mass (t/t)', precursor_direct: 'Precursor direct SEE',
  precursor_indirect: 'Precursor indirect SEE', precursor_verified: 'Precursor verified', precursor_installation: 'Precursor installation',
  verified: 'Verified by accredited verifier', verifier: 'Verifier', verification_ref: 'Verification reference', carbon_price: 'Carbon price paid',
}

function EmailItem({ it, ctx, done }) {
  const t = it.task
  const [subject, setSubject] = useState(t.payload.subject)
  const [body, setBody] = useState(t.payload.body)
  const approve = async () => {
    try { await api(`/tasks/${t.id}/approve`, { method: 'POST', body: { subject, body } }); ctx.notify(`Approved — email to ${t.payload.to} sent (simulated mode: logged, not delivered)`); done() }
    catch (e) { ctx.notify(e.message) }
  }
  const reject = async () => { await api(`/tasks/${t.id}/reject`, { method: 'POST', body: { reason: 'Rejected in review' } }); ctx.notify('Proposal rejected'); done() }
  return (
    <div className="card queue-item email">
      <div className="row"><span className="kind" style={{ color: '#3b6fb6' }}>Outbound email · escalation level {t.escalation_level}/4</span><span className="spacer" />
        <span className="small muted">agent: supplier_chaser · {dt(t.created_at)}</span></div>
      <h3 style={{ textTransform: 'none', letterSpacing: 0, fontSize: 16, color: 'var(--ink)', margin: '6px 0' }}>{t.title}</h3>
      <div className="grid g21">
        <div>
          <div className="small muted">To: <span className="mono">{t.payload.to}</span></div>
          <input className="subject" value={subject} onChange={(e) => setSubject(e.target.value)} />
          <textarea className="mail" value={body} onChange={(e) => setBody(e.target.value)} />
        </div>
        <div className="small">
          <div style={{ fontWeight: 600 }}>Why the agent proposes this</div>
          <div className="muted">Calc engine flags for {t.payload.cn_codes?.join(', ')} → required items:</div>
          <ul>{t.payload.required_items.map((r, i) => <li key={i}>{r}</li>)}</ul>
          <div style={{ fontWeight: 600, marginTop: 8 }}>Drafting</div>
          <div className="muted">Template <code>{t.payload.template}</code> · {t.payload.llm_note}</div>
          <div className="muted" style={{ marginTop: 6 }}>Guardrail: LLM wording is discarded if any required item is dropped or a new number appears.</div>
          <div className="row" style={{ marginTop: 14 }}>
            <button className="btn primary" onClick={approve} disabled={!ctx.can('analyst')}>Approve &amp; send</button>
            <button className="btn danger" onClick={reject} disabled={!ctx.can('analyst')}>Reject</button>
          </div>
        </div>
      </div>
    </div>
  )
}

function EscalationItem({ it, ctx, done }) {
  const t = it.task
  const ack = async () => { await api(`/tasks/${t.id}/approve`, { method: 'POST', body: { note: 'Default values accepted' } }); ctx.notify('Escalation acknowledged — defaults accepted, logged to audit trail'); done() }
  const reject = async () => { await api(`/tasks/${t.id}/reject`, { method: 'POST', body: { reason: 'Keep chasing' } }); ctx.notify('Escalation rejected'); done() }
  return (
    <div className="card queue-item escalation">
      <div className="row"><span className="kind" style={{ color: 'var(--red)' }}>Escalation · level 4/4 · to importer</span><span className="spacer" /><span className="small muted">{dt(t.created_at)}</span></div>
      <h3 style={{ textTransform: 'none', letterSpacing: 0, fontSize: 16, color: 'var(--ink)', margin: '6px 0' }}>{t.title}</h3>
      <p>{t.payload.message_to_importer}</p>
      <div className="row">
        <button className="btn dark" onClick={ack} disabled={!ctx.can('analyst')}>Acknowledge — use default values</button>
        <button className="btn" onClick={reject} disabled={!ctx.can('analyst')}>Reject (keep chasing)</button>
      </div>
    </div>
  )
}

function ReviewItem({ it, ctx, done }) {
  const s = it.submission, ex = it.extraction || {}
  const thr = ex.low_confidence_threshold || 0.85
  const [note, setNote] = useState('')
  const decide = async (approve) => {
    try {
      await api(`/submissions/${s.id}/review`, { method: 'POST', body: { approve, note } })
      ctx.notify(approve ? 'Verified — data now used by the calc engine' : 'Rejected — data will not be used'); done()
    } catch (e) { ctx.notify(e.message) }
  }
  const fields = Object.entries(ex.fields || {})
  return (
    <div className="card queue-item data_review">
      <div className="row"><span className="kind" style={{ color: 'var(--yellow)' }}>Data verification · human-in-the-loop</span><span className="spacer" />
        <span className="small muted">agent: data_extractor · {dt(it.created_at)}</span></div>
      <h3 style={{ textTransform: 'none', letterSpacing: 0, fontSize: 16, color: 'var(--ink)', margin: '6px 0' }}>
        {it.supplier_name} — CN {s.cn_code}, period {s.period} (submission #{s.id})</h3>
      <div className="banner info small">Status <b>pending_review</b>: the calc engine ignores this data until a human verifies it. Overall extraction confidence <b>{fmt((ex.overall_confidence || 0) * 100)}%</b>{ex.low_confidence_fields?.length > 0 && <> · <b>{ex.low_confidence_fields.length}</b> low-confidence field(s) highlighted</>}{ex.llm_used ? ' · LLM fallback used (grounded quotes only)' : ' · deterministic parser (no LLM)'}</div>
      <div className="grid g21">
        <div className="scroll">
          <table>
            <thead><tr><th>Field</th><th>Extracted value</th><th>Confidence</th><th>Source location</th></tr></thead>
            <tbody>{fields.map(([k, v]) => (
              <tr key={k} className={(ex.field_confidence[k] ?? 1) < thr ? 'low' : ''}>
                <td>{FIELD_LABEL[k] || k}</td><td className="mono">{String(v)}</td>
                <td><Conf v={ex.field_confidence[k]} threshold={thr} /></td>
                <td className="prov">{ex.provenance[k]}</td>
              </tr>))}</tbody>
          </table>
          {ex.warnings?.length > 0 && <div className="small" style={{ color: 'var(--yellow)', marginTop: 6 }}>{ex.warnings.join(' · ')}</div>}
        </div>
        <div className="small">
          <div style={{ fontWeight: 600 }}>Source message</div>
          <div className="muted">From {it.message?.message?.from} · {it.message?.message?.subject}</div>
          <pre className="payload" style={{ whiteSpace: 'pre-wrap', maxHeight: 180 }}>{it.message?.message?.body}</pre>
          <div className="muted">Attachments: {(it.message?.attachments || []).map((a) => a.filename).join(', ') || '—'}</div>
          <input className="subject" style={{ marginTop: 10 }} placeholder="Review note (e.g. checked against verification statement)" value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="row">
            <button className="btn primary" onClick={() => decide(true)} disabled={!ctx.can('analyst')}>Verify &amp; approve</button>
            <button className="btn danger" onClick={() => decide(false)} disabled={!ctx.can('analyst')}>Reject</button>
          </div>
        </div>
      </div>
    </div>
  )
}

function ReportItem({ it, ctx, done }) {
  const t = it.task
  const sign = async () => {
    try { await api(`/tasks/${t.id}/approve`, { method: 'POST', body: { note: 'Signed off in approval queue' } }); ctx.notify('Package signed — sign-off hash written to audit chain'); done() }
    catch (e) { ctx.notify(e.message) }
  }
  return (
    <div className="card queue-item report_signoff">
      <div className="row"><span className="kind">Report sign-off · admin only</span><span className="spacer" /><span className="small muted">agent: report_drafter · {dt(t.created_at)}</span></div>
      <h3 style={{ textTransform: 'none', letterSpacing: 0, fontSize: 16, color: 'var(--ink)', margin: '6px 0' }}>{t.title}</h3>
      <ul className="small">{(t.payload.narrative || []).map((n, i) => <li key={i}>{n}</li>)}</ul>
      <div className="small muted">Package sha256 <span className="mono">{short(t.payload.package_sha256, 24)}</span></div>
      <div className="row" style={{ marginTop: 10 }}>
        <a className="btn" href={fileUrl(`/reports/${t.id}/pdf`)} target="_blank" rel="noreferrer">Preview PDF</a>
        <button className="btn dark" onClick={sign} disabled={!ctx.can('admin')}>Sign off package</button>
        {!ctx.can('admin') && <span className="small muted">Sign in as admin to sign off.</span>}
      </div>
    </div>
  )
}

export default function Approvals({ ctx }) {
  const [items, reload] = useLoad('/approvals')
  const done = () => reload()
  const poll = async () => { const r = await api('/inbox/poll', { method: 'POST' }); ctx.notify(r.note); reload() }
  const C = { email: EmailItem, escalation: EscalationItem, data_review: ReviewItem, report_signoff: ReportItem }
  return (
    <>
      <Head title="Approval queue" sub="Every agent side-effect waits here: outbound emails, escalations, extracted data, report sign-off.">
        {ctx.can('analyst') && <button className="btn" onClick={poll}>Check inbox (simulated)</button>}
      </Head>
      {!items ? <div className="muted">Loading…</div> : items.length === 0
        ? <div className="card muted">Nothing awaiting approval. Run the supplier-chaser on <a href="#/suppliers">Suppliers &amp; agents</a> or draft a package on <a href="#/reports">Reports</a>.</div>
        : <div className="grid">{items.map((it, i) => { const X = C[it.kind]; return <X key={`${it.kind}-${it.task?.id || it.submission?.id}`} it={it} ctx={ctx} done={done} /> })}</div>}
    </>
  )
}
