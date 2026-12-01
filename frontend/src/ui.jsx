import React, { useEffect, useState, useCallback } from 'react'
import { api } from './api.js'

export const fmt = (v, nd = 0) =>
  v === null || v === undefined || v === '' ? '—' : Number(v).toLocaleString('en-GB', { minimumFractionDigits: nd, maximumFractionDigits: nd })
export const eur = (v) => (v === null || v === undefined ? '—' : '€' + fmt(v, 0))
export const short = (h, n = 10) => (h ? `${h.slice(0, n)}…` : '—')
export const dt = (s) => (s ? new Date(s).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' }) : '—')

export function Rag({ v }) {
  const label = { green: 'Complete', yellow: 'Partial', red: 'At risk', grey: 'n/a' }[v] || v
  return <span className={`rag ${v}`}>{label}</span>
}

export function SourceTag({ v }) {
  return <span className={`tag ${v}`}>{v}</span>
}

export function Flags({ flags }) {
  const shown = (flags || []).filter((f) => f.severity !== 'info' || f.code === 'ZERO_QUANTITY')
  if (!shown.length) return <span className="muted small">—</span>
  return shown.map((f, i) => (
    <div key={i} className={`flag ${f.severity}`}><b>{f.code}</b> {f.message}</div>
  ))
}

export function useLoad(path, deps = []) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const reload = useCallback(() => {
    if (!path) return
    api(path).then(setData).catch((e) => setError(e.message))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps])
  useEffect(reload, [reload])
  return [data, reload, error]
}

export function Toast({ msg, onDone }) {
  useEffect(() => { if (msg) { const t = setTimeout(onDone, 4200); return () => clearTimeout(t) } }, [msg])
  return msg ? <div className="toast">{msg}</div> : null
}

export function Head({ title, sub, children }) {
  return (
    <div className="head">
      <div><h1>{title}</h1>{sub && <p>{sub}</p>}</div>
      <div className="actions">{children}</div>
    </div>
  )
}

/* ---------- charts (hand-rolled SVG, no chart lib) ---------- */
export function LineChart({ points, height = 150, color = '#c2591a', unit = '' }) {
  if (!points?.length) return null
  const W = 520, H = height, P = { l: 36, r: 10, t: 10, b: 22 }
  const ys = points.map((p) => p.y)
  const min = Math.floor(Math.min(...ys) * 0.95), max = Math.ceil(Math.max(...ys) * 1.03)
  const x = (i) => P.l + (i * (W - P.l - P.r)) / Math.max(points.length - 1, 1)
  const y = (v) => P.t + (H - P.t - P.b) * (1 - (v - min) / (max - min || 1))
  const d = points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.y).toFixed(1)}`).join(' ')
  const ticks = [min, (min + max) / 2, max]
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} width="100%" role="img">
      {ticks.map((t, i) => (
        <g key={i}><line x1={P.l} x2={W - P.r} y1={y(t)} y2={y(t)} stroke="#eceff2" />
          <text x={P.l - 6} y={y(t) + 3} textAnchor="end">{unit}{Math.round(t)}</text></g>
      ))}
      <path d={`${d} L${x(points.length - 1)},${H - P.b} L${x(0)},${H - P.b} Z`} fill={color} opacity="0.08" />
      <path d={d} fill="none" stroke={color} strokeWidth="2" strokeDasharray="5 3" />
      {points.map((p, i) => (
        <g key={i}>
          <circle cx={x(i)} cy={y(p.y)} r="2.5" fill={color}><title>{p.x}: {unit}{p.y}</title></circle>
          {(i % 2 === 0 || i === points.length - 1) && <text x={x(i)} y={H - 6} textAnchor="middle">{p.x.slice(2)}</text>}
        </g>
      ))}
    </svg>
  )
}

export function BarPairs({ rows, height = 190 }) {
  // rows: [{label, a, b}] a = actual-data path, b = default-only path
  if (!rows?.length) return null
  const W = 520, H = height, P = { l: 46, r: 8, t: 8, b: 22 }
  const max = Math.max(...rows.map((r) => Math.max(r.a, r.b))) * 1.05 || 1
  const bw = (W - P.l - P.r) / rows.length
  const y = (v) => P.t + (H - P.t - P.b) * (1 - v / max)
  const ticks = [0, max / 2, max]
  const m = (v) => (v >= 1e6 ? `€${(v / 1e6).toFixed(1)}M` : `€${Math.round(v / 1e3)}k`)
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} width="100%" role="img">
      {ticks.map((t, i) => (
        <g key={i}><line x1={P.l} x2={W - P.r} y1={y(t)} y2={y(t)} stroke="#eceff2" />
          <text x={P.l - 6} y={y(t) + 3} textAnchor="end">{m(t)}</text></g>
      ))}
      {rows.map((r, i) => {
        const x0 = P.l + i * bw + bw * 0.14, w = bw * 0.34
        return (
          <g key={i}>
            <rect x={x0} y={y(r.a)} width={w} height={H - P.b - y(r.a)} fill="#18212b" rx="1"><title>{r.label} actual data: {m(r.a)}</title></rect>
            <rect x={x0 + w + 2} y={y(r.b)} width={w} height={H - P.b - y(r.b)} fill="#e8a26d" rx="1"><title>{r.label} defaults only: {m(r.b)}</title></rect>
            <text x={x0 + w} y={H - 6} textAnchor="middle">{r.label}</text>
          </g>
        )
      })}
    </svg>
  )
}

export function Conf({ v, threshold = 0.85 }) {
  const color = v >= threshold ? 'var(--green)' : v >= 0.6 ? 'var(--yellow)' : 'var(--red)'
  return (<span className="nowrap"><span className="conf"><i style={{ width: `${Math.round(v * 100)}%`, background: color }} /></span>
    <span className="mono">{(v * 100).toFixed(0)}%</span></span>)
}
