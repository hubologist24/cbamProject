import React, { useEffect, useState } from 'react'
import { api, auth } from './api.js'
import { Toast } from './ui.jsx'
import Login from './pages/Login.jsx'
import Dashboard from './pages/Dashboard.jsx'
import Suppliers from './pages/Suppliers.jsx'
import Approvals from './pages/Approvals.jsx'
import Calculation from './pages/Calculation.jsx'
import Reports from './pages/Reports.jsx'
import Audit from './pages/Audit.jsx'
import Rules from './pages/Rules.jsx'
import Portal from './pages/Portal.jsx'

const NAV = [
  ['dashboard', 'Dashboard'],
  ['approvals', 'Approval queue'],
  ['suppliers', 'Suppliers & agents'],
  ['calculation', 'Calculation'],
  ['reports', 'Reports'],
  ['audit', 'Audit trail'],
  ['rules', 'Rules (config)'],
]

function useHash() {
  const [h, setH] = useState(window.location.hash || '#/dashboard')
  useEffect(() => {
    const f = () => setH(window.location.hash || '#/dashboard')
    window.addEventListener('hashchange', f)
    return () => window.removeEventListener('hashchange', f)
  }, [])
  return h.replace(/^#\/?/, '').split('/')
}

export default function App() {
  const [page, arg] = useHash()
  const [me, setMe] = useState(null)
  const [count, setCount] = useState(0)
  const [toast, setToast] = useState('')

  const refreshCount = () => api('/approvals').then((q) => setCount(q.length)).catch(() => {})
  useEffect(() => {
    if (page === 'portal') return
    if (!auth.token) { window.location.hash = '#/login'; return }
    api('/me').then(setMe).catch(() => {})
    refreshCount()
  }, [page])

  if (page === 'portal') return <Portal token={arg} />
  if (page === 'login' || !auth.token) return <Login onLogin={() => { window.location.hash = '#/dashboard' }} />

  const ctx = { me, notify: (m) => { setToast(m); refreshCount() }, can: (role) => {
    const rank = { viewer: 0, analyst: 1, admin: 2 }
    return me && rank[me.user.role] >= rank[role]
  } }
  const Page = { dashboard: Dashboard, suppliers: Suppliers, approvals: Approvals, calculation: Calculation,
    reports: Reports, audit: Audit, rules: Rules }[page] || Dashboard

  return (
    <div className="layout">
      <aside className="side">
        <div className="brand"><b>CBAM DESK</b><span>Compliance agent · MVP</span></div>
        <nav className="nav">
          {NAV.map(([k, label]) => (
            <a key={k} href={`#/${k}`} className={page === k ? 'on' : ''}>
              {label}{k === 'approvals' && count > 0 && <span className="count">{count}</span>}
            </a>
          ))}
        </nav>
        <div className="side-foot">
          {me && <>
            <div className="who">{me.importer.name}</div>
            <div>{me.user.full_name} · {me.user.role}</div>
            <div className="modes">
              <div>LLM: {me.modes.llm}</div>
              <div>EMAIL: {me.modes.email}</div>
              <div>PRICES: {me.modes.prices}</div>
            </div>
          </>}
          <button className="btn sm" style={{ marginTop: 10 }} onClick={() => { auth.clear(); window.location.hash = '#/login' }}>Sign out</button>
        </div>
      </aside>
      <main className="main"><Page ctx={ctx} arg={arg} /></main>
      <Toast msg={toast} onDone={() => setToast('')} />
    </div>
  )
}
