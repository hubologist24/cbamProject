const KEY = 'cbam_token'

export const auth = {
  get token() { return localStorage.getItem(KEY) },
  set(t) { localStorage.setItem(KEY, t) },
  clear() { localStorage.removeItem(KEY) },
}

export async function api(path, { method = 'GET', body, form } = {}) {
  const headers = {}
  if (auth.token) headers.Authorization = `Bearer ${auth.token}`
  let payload
  if (form) payload = form
  else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body) }
  const r = await fetch(`/api${path}`, { method, headers, body: payload })
  if (r.status === 401 && !path.startsWith('/auth')) { auth.clear(); window.location.hash = '#/login' }
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(data.detail || `HTTP ${r.status}`)
  return data
}

export const fileUrl = (path) => `/api${path}?token=${encodeURIComponent(auth.token || '')}`
