import React, { useState } from 'react'
import { api, auth } from '../api.js'

export default function Login({ onLogin }) {
  const [email, setEmail] = useState('analyst@balticsteel.example')
  const [password, setPassword] = useState('demo1234')
  const [err, setErr] = useState('')
  const submit = async (e) => {
    e.preventDefault()
    try {
      const r = await api('/auth/login', { method: 'POST', body: { email, password } })
      auth.set(r.token)
      onLogin()
    } catch (x) { setErr(x.message) }
  }
  return (
    <div className="login">
      <form className="box" onSubmit={submit}>
        <h2 style={{ margin: '0 0 4px' }}>CBAM Desk</h2>
        <p className="muted" style={{ marginTop: 0 }}>Baltic Steel Trading OÜ · Tallinn</p>
        <label>Email</label>
        <input value={email} onChange={(e) => setEmail(e.target.value)} />
        <label>Password</label>
        <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
        <button className="btn primary" style={{ width: '100%' }}>Sign in</button>
        {err && <div className="err-msg">{err}</div>}
        <div className="demo-creds">
          Demo users (password <code>demo1234</code>):<br />
          <button type="button" className="btn sm" onClick={() => setEmail('analyst@balticsteel.example')}>Analyst</button>
          <button type="button" className="btn sm" onClick={() => setEmail('admin@balticsteel.example')}>Admin</button>
        </div>
      </form>
    </div>
  )
}
