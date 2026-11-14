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

export class ApiError extends Error {
  title: string
  detail: string
  hint: string
  status: number
  constructor(status: number, title: string, detail = '', hint = '') {
    super(title)
    this.status = status
    this.title = title
    this.detail = detail
    this.hint = hint
  }
}

async function parseError(res: Response): Promise<ApiError> {
  try {
    const body = await res.json()
    const e = body.error ?? body.detail
    if (e && typeof e === 'object') return new ApiError(res.status, e.title ?? 'Request failed', e.detail ?? '', e.hint ?? '')
    if (typeof e === 'string') return new ApiError(res.status, e)
  } catch {
    /* not json */
  }
  if (res.status === 502 || res.status === 504 || res.status === 0)
    return new ApiError(res.status, 'Cannot reach the analysis server', 'The backend is not responding.', 'Start it with: uvicorn app.main:app --port 8000 (inside /backend).')
  return new ApiError(res.status, `Request failed (${res.status})`, res.statusText)
}

export async function request<T = J>(path: string, body?: unknown, init: RequestInit = {}): Promise<T> {
  let res: Response
  try {
    res = await fetch(`/api${path}`, {
      method: body === undefined ? 'GET' : 'POST',
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      ...init,
    })
  } catch {
    throw new ApiError(0, 'Cannot reach the analysis server', 'The request did not reach the backend.', 'Check that the API is running on port 8000.')
  }
  if (!res.ok) throw await parseError(res)
  return (await res.json()) as T
}

export async function upload(file: File): Promise<J> {
  const fd = new FormData()
  fd.append('file', file)
  let res: Response
  try {
    res = await fetch('/api/datasets', { method: 'POST', body: fd })
  } catch {
    throw new ApiError(0, 'Cannot reach the analysis server', 'The upload did not reach the backend.', 'Check that the API is running on port 8000.')
  }
  if (!res.ok) throw await parseError(res)
  return res.json()
}

export async function downloadReport(id: string, format: 'html' | 'pdf' | 'md', scope: Scope): Promise<void> {
  const res = await fetch(`/api/datasets/${id}/report`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...scope, format }),
  })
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
  const res = await fetch(`/api/datasets/${id}/report`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...scope, format: 'html' }),
  })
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
}
