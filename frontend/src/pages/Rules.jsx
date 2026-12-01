import React, { useState } from 'react'
import { api } from '../api.js'
import { Head, fmt, useLoad } from '../ui.jsx'

function AddVersion({ rule, ctx, done }) {
  const [version, setVersion] = useState(rule.version + '-rev')
  const [eff, setEff] = useState(new Date().toISOString().slice(0, 10))
  const [value, setValue] = useState(JSON.stringify(rule.value, null, 2))
  const [ref, setRef] = useState(rule.legal_ref)
  const [err, setErr] = useState('')
  const save = async () => {
    try {
      await api('/rules', { method: 'POST', body: { rule_key: rule.rule_key, version, effective_from: eff, value: JSON.parse(value), description: rule.description, legal_ref: ref, verify_note: 'Added via UI' } })
      ctx.notify(`New version ${version} of ${rule.rule_key} effective ${eff} — logged to audit chain`); done()
    } catch (e) { setErr(e.message) }
  }
  return (
    <div style={{ marginTop: 8 }}>
      <div className="row"><label className="small">Version <input className="subject" style={{ width: 140 }} value={version} onChange={(e) => setVersion(e.target.value)} /></label>
        <label className="small">Effective from <input type="date" className="subject" style={{ width: 160 }} value={eff} onChange={(e) => setEff(e.target.value)} /></label>
        <label className="small" style={{ flex: 1 }}>Legal reference <input className="subject" value={ref} onChange={(e) => setRef(e.target.value)} /></label></div>
      <textarea className="mail" style={{ minHeight: 160 }} value={value} onChange={(e) => setValue(e.target.value)} />
      <button className="btn primary" onClick={save}>Add version (no code change)</button>
      {err && <div className="err-msg">{err}</div>}
    </div>
  )
}

export default function Rules({ ctx }) {
  const [rules, reload] = useLoad('/rules')
  const [factors] = useLoad('/emission-factors')
  const [open, setOpen] = useState({})
  const [edit, setEdit] = useState(null)
  const keys = [...new Set((rules || []).map((r) => r.rule_key))]
  return (
    <>
      <Head title="Rules as configuration" sub="Versioned, effective-dated rules. Jurists add a version; the engine selects the version effective on each period's start date. Nothing legal is hardcoded." />
      <div className="banner info small">⚠ Seed values must be VERIFIED against Regulation (EU) 2023/956 as amended by (EU) 2025/2083 and the implementing/delegated acts before any customer use.</div>
      <div className="grid">
        {keys.map((k) => {
          const versions = rules.filter((r) => r.rule_key === k)
          const active = versions.find((v) => v.active_today) || versions.at(-1)
          return (
            <div key={k} className="card">
              <div className="row"><b className="mono">{k}</b>
                {versions.map((v) => <span key={v.id} className={`tag ${v.active_today ? 'dark' : ''}`}>{v.version} · from {v.effective_from}</span>)}
                <span className="spacer" />
                <button className="btn sm" onClick={() => setOpen({ ...open, [k]: !open[k] })}>{open[k] ? 'Hide' : 'View'}</button>
                {ctx.can('admin') && <button className="btn sm" onClick={() => setEdit(edit === k ? null : k)}>New version</button>}
              </div>
              <div className="small muted" style={{ marginTop: 4 }}>{active.description} <span className="mono">[{active.legal_ref}]</span></div>
              {open[k] && versions.map((v) => (
                <div key={v.id} style={{ marginTop: 8 }}>
                  <div className="small"><b>{v.version}</b> effective {v.effective_from} · {v.verify_note} · added by {v.created_by}</div>
                  <pre className="payload">{JSON.stringify(v.value, null, 2)}</pre>
                </div>
              ))}
              {edit === k && <AddVersion rule={active} ctx={ctx} done={() => { setEdit(null); reload() }} />}
            </div>
          )
        })}
        <div className="card">
          <h3>Default values (emission_factors) <span className="tag mock">MOCK — VERIFY</span></h3>
          <table><thead><tr><th>CN prefix</th><th>Country</th><th className="num">Direct SEE</th><th className="num">Indirect SEE</th><th>Version</th></tr></thead>
            <tbody>{(factors || []).map((f) => <tr key={f.id}><td className="mono">{f.cn_code}</td><td>{f.country || 'any'}</td><td className="num">{fmt(f.direct_see, 3)}</td><td className="num">{fmt(f.indirect_see, 3)}</td><td className="mono small">{f.version}</td></tr>)}</tbody></table>
        </div>
      </div>
    </>
  )
}
