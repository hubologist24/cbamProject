import React, { useState } from 'react'
import { api } from '../api.js'
import { Head, short, useLoad } from '../ui.jsx'

export default function Audit() {
  const [page, setPage] = useState(0)
  const [data] = useLoad(`/audit?limit=40&offset=${page * 40}`, [page])
  const [verify, setVerify] = useState(null)
  const [busy, setBusy] = useState(false)
  const [open, setOpen] = useState({})
  const run = async () => { setBusy(true); setVerify(await api('/audit/verify')); setBusy(false) }
  return (
    <>
      <Head title="Audit trail" sub="Append-only and hash-chained: hashₙ = sha256(hashₙ₋₁ ‖ canonical entry). UPDATE/DELETE/TRUNCATE blocked by a database trigger.">
        <button className="btn primary" onClick={run} disabled={busy}>{busy ? 'Recomputing…' : 'Verify chain'}</button>
      </Head>
      {verify && (verify.valid
        ? <div className="banner ok">✓ Chain intact — recomputed <b>{verify.entries_checked}</b> hashes from genesis. Head <span className="mono">{short(verify.head_hash, 24)}</span> · {new Date(verify.verified_at).toLocaleTimeString()}</div>
        : <div className="banner bad">✗ Chain BROKEN at entry #{verify.first_invalid.seq} — stored {short(verify.first_invalid.stored_hash)} ≠ recomputed {short(verify.first_invalid.recomputed_hash)}</div>)}
      <div className="card">
        <div className="row" style={{ marginBottom: 8 }}>
          <span className="small muted">{data?.total} entries · newest first</span><span className="spacer" />
          <button className="btn sm" disabled={page === 0} onClick={() => setPage(page - 1)}>← Newer</button>
          <button className="btn sm" disabled={!data || (page + 1) * 40 >= data.total} onClick={() => setPage(page + 1)}>Older →</button>
        </div>
        <div className="scroll"><table>
          <thead><tr><th>#</th><th>Timestamp (UTC)</th><th>Actor</th><th>Action</th><th>Entity</th><th>prev_hash → hash</th></tr></thead>
          <tbody>{(data?.entries || []).map((e, i, arr) => {
            const linked = arr[i + 1] ? arr[i + 1].hash === e.prev_hash : true
            return (
              <React.Fragment key={e.seq}>
                <tr className="click" onClick={() => setOpen({ ...open, [e.seq]: !open[e.seq] })}>
                  <td className="mono">{e.seq}</td><td className="mono small">{e.ts.replace('T', ' ').slice(0, 19)}</td>
                  <td className="small">{e.actor}</td><td><span className="tag">{e.action}</span></td>
                  <td className="small">{e.entity_type} <span className="mono">{e.entity_id}</span></td>
                  <td className="chain"><span className="p">{e.prev_hash.slice(0, 10)}</span> <span className={linked ? 'link-ok' : ''}>→</span> <span className="h">{e.hash.slice(0, 10)}</span></td>
                </tr>
                {open[e.seq] && <tr><td colSpan={6}>
                  <div className="chain small">prev_hash: {e.prev_hash}<br />hash:&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;{e.hash}</div>
                  <pre className="payload">{JSON.stringify(e.payload, null, 2)}</pre></td></tr>}
              </React.Fragment>
            )
          })}</tbody>
        </table></div>
      </div>
    </>
  )
}
