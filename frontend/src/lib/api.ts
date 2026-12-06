// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type J = any

export interface FilterSpec {
  column: string
  op: 'in' | 'not_in' | 'range' | 'date_range' | 'is_null' | 'not_null'
  values?: string[]
  min?: number | null
  max?: number | null
  start?: string | null
  end?: string | null
}

/** Where the API lives. Empty in development and when the backend serves the app; set VITE_API_URL when the frontend is hosted separately (Netlify -> Render). */
export const API_BASE: string = ((import.meta as any).env?.VITE_API_URL ?? '').replace(/\/$/, '')

export class ApiError extends Error {
  title: string
  detail: string
  hint: string
  status: number
  code: string
  constructor(status: number, title: string, detail = '', hint = '', code = '') {
    super(title)
    this.status = status
    this.code = code
    this.title = title
    this.detail = detail
    this.hint = hint
  }
}

async function parseError(res: Response): Promise<ApiError> {
  try {
    const body = await res.json()
    const e = body.error ?? body.detail
    if (e && typeof e === 'object') return new ApiError(res.status, e.title ?? 'Request failed', e.detail ?? '', e.hint ?? '', e.code ?? '')
    if (typeof e === 'string') return new ApiError(res.status, e)
  } catch {
    /* not json */
  }
  if (res.status === 502 || res.status === 504 || res.status === 0)
    return new ApiError(res.status, 'Cannot reach the analysis server', 'The backend is not responding.', 'Start it with: uvicorn app.main:app --port 8000 (inside /backend).')
  return new ApiError(res.status, `Request failed (${res.status})`, res.statusText)
}

/** The auth layer plugs in here so every API call carries the user's token, refreshes it once when it has expired, and reacts to suspension. */
export interface AuthHooks {
  getToken: () => Promise<string | null>
  refresh: () => Promise<string | null>
  onUnauthorized: () => void
  onSuspended: () => void
  onMaintenance?: (message: string) => void
}
let hooks: AuthHooks | null = null
export function setAuthHooks(h: AuthHooks | null) { hooks = h }

const unreachable = (what: string) =>
  new ApiError(0, 'Cannot reach the analysis server', `The ${what} did not reach the backend.`, 'Check that the API is running and that VITE_API_URL points to it.')

/** fetch against /api with the bearer token. One transparent refresh-and-retry on 401; a failed refresh signs the user out. */
export async function authFetch(path: string, init: RequestInit = {}, retry = true, tokenOverride?: string): Promise<Response> {
  const headers = new Headers(init.headers)
  const token = tokenOverride ?? (hooks ? await hooks.getToken() : null)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  let res: Response
  try {
    res = await fetch(`${API_BASE}/api${path}`, { ...init, headers })
  } catch {
    throw unreachable('request')
  }
  if (token && hooks) {
    if (res.status === 401) {
      if (retry) {
        const fresh = await hooks.refresh()
        if (fresh) return authFetch(path, init, false, fresh) // retry with exactly the token the refresh returned
      }
      hooks.onUnauthorized()
    } else if (res.status === 503) {
      try {
        const e = (await res.clone().json())?.error
        if (e?.code === 'maintenance') hooks.onMaintenance?.(String(e.title ?? ''))
      } catch { /* not json */ }
    } else if (res.status === 403) {
      try {
        if ((await res.clone().json())?.error?.code === 'account_suspended') hooks.onSuspended()
      } catch { /* not json */ }
    }
  }
  return res
}

export async function request<T = J>(path: string, body?: unknown, init: RequestInit = {}): Promise<T> {
  const res = await authFetch(path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    ...init,
  })
  if (!res.ok) throw await parseError(res)
  return (await res.json()) as T
}

export async function upload(file: File): Promise<J> {
  const fd = new FormData()
  fd.append('file', file)
  const res = await authFetch('/datasets', { method: 'POST', body: fd })
  if (!res.ok) throw await parseError(res)
  return res.json()
}

const reportInit = (scope: Scope, format: string): RequestInit => ({
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...scope, format }),
})

export async function downloadReport(id: string, format: 'html' | 'pdf' | 'md', scope: Scope): Promise<void> {
  const res = await authFetch(`/datasets/${id}/report`, reportInit(scope, format))
  if (!res.ok) throw await parseError(res)
  const blob = await res.blob()
  const cd = res.headers.get('Content-Disposition') ?? ''
  const name = /filename="([^"]+)"/.exec(cd)?.[1] ?? `eda_report.${format === 'md' ? 'zip' : format}`
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}

export async function fetchReportHtml(id: string, scope: Scope): Promise<string> {
  const res = await authFetch(`/datasets/${id}/report`, reportInit(scope, 'html'))
  if (!res.ok) throw await parseError(res)
  return res.text()
}

export interface Scope {
  filters: FilterSpec[]
  sample_size?: number | null
}

export type ProjectStatus = 'analyzing' | 'ready' | 'failed' | 'interrupted'

/** A saved analysis as listed in Recent Projects. */
export interface ProjectSummary {
  id: string
  name: string
  status: ProjectStatus
  rows: number
  columns: number
  created_at: string
  analyzed_at: string | null
  analysis_version: number
  error: { title?: string; detail?: string; hint?: string } | null
  warnings: number
  role?: 'owner' | 'editor' | 'viewer'
}
