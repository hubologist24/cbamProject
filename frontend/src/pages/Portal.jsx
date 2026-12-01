import React, { useEffect, useState } from 'react'
import { Rag } from '../ui.jsx'

export default function Portal({ token }) {
  const [d, setD] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => { fetch(`/api/portal/${token}`).then((r) => (r.ok ? r.json() : Promise.reject())).then(setD).catch(() => setErr('Link not valid')) }, [token])
  return (
    <div className="portal">
      <div className="small muted" style={{ letterSpacing: '.08em', textTransform: 'uppercase' }}>CBAM supplier data portal · read-only</div>
      {err && <div className="banner bad">{err}</div>}
      {d && <>
        <h1 style={{ marginBottom: 4 }}>{d.supplier}</h1>
        <p className="muted" style={{ marginTop: 0 }}>Requested by <b>{d.importer}</b> for EU CBAM reporting · contact: {d.contact}</p>
        <div className="card">
          <div className="row"><h3 style={{ margin: 0 }}>Data status</h3><span className="spacer" /><Rag v={d.status} /></div>
          {d.requested_items.length
            ? <><p>Please provide:</p><ul>{d.requested_items.map((x, i) => <li key={i}>{x}</li>)}</ul></>
            : <p style={{ color: 'var(--green)' }}>✓ Nothing outstanding — thank you.</p>}
        </div>
        <div className="grid g2" style={{ marginTop: 14 }}>
          <div className="card"><h3>Goods concerned</h3>{d.goods.map((g) => <div key={g.cn_code}><span className="mono">{g.cn_code}</span> {g.description}</div>)}</div>
          <div className="card"><h3>Installations</h3>{d.installations.map((i) => <div key={i.id}>{i.name} <span className="mono small">{i.code}</span></div>)}</div>
        </div>
        <div className="card" style={{ marginTop: 14 }}>
          <h3>How to respond</h3>
          <ul>{d.accepted_formats.map((f) => <li key={f}>{f}</li>)}</ul>
          <p className="small muted">Reply to the request email with your file attached. Coming next: share your verified data once and, with your consent, reuse it for every EU importer buying from you — answer once, not per customer.</p>
        </div>
      </>}
    </div>
  )
}
