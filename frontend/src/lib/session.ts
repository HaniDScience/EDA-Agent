import type { FilterSpec } from './api'

/**
 * Client-side persistence of the active analysis session.
 *
 * Only identifiers and view state are stored (dataset id, page, page params, filters, sample size), never data.
 * The backend keeps the dataset in memory, so a stored id is only a pointer: it is validated against the
 * backend on startup and cleared if the backend no longer has it. Every storage call is guarded, because
 * localStorage can be unavailable (private mode, blocked site data).
 */

export const PAGE_KEYS = [
  'overview', 'quality', 'variables', 'distributions', 'relationships', 'correlations', 'categorical', 'numerical',
  'outliers', 'anomalies', 'timeseries', 'insights', 'analyst', 'report', 'projects',
] as const
export type PageKey = (typeof PAGE_KEYS)[number]

export interface DatasetRef {
  id: string
  name: string
  rows: number
  columns: number
  /** Not stored: re-derived from the backend whenever the session is restored. */
  role?: 'owner' | 'editor' | 'viewer'
  readOnly?: boolean
}

/**
 * Stored state is per account, so signing in as someone else on the same browser can never restore the previous person's
 * dataset or view. 'local' (single-user development) keeps the original un-suffixed keys.
 */
let ns = ''
export function setSessionNamespace(userKey: string) {
  ns = userKey && userKey !== 'local' ? `:${userKey}` : ''
}

export interface StoredView {
  page: PageKey
  params: Record<string, string>
  filters: FilterSpec[]
  sampleSize: number | null
}

export const DATASET_KEY = 'eda.session.dataset'
export const VIEW_KEY = 'eda.session.view'
export const DEFAULT_VIEW: StoredView = { page: 'overview', params: {}, filters: [], sampleSize: null }

const OPS = new Set(['in', 'not_in', 'range', 'date_range', 'is_null', 'not_null'])

function read(key: string): unknown {
  try {
    const raw = localStorage.getItem(key + ns)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

function write(key: string, value: unknown) {
  try { localStorage.setItem(key + ns, JSON.stringify(value)) } catch { /* storage unavailable */ }
}

function remove(key: string) {
  try { localStorage.removeItem(key + ns) } catch { /* storage unavailable */ }
}

export function isPageKey(v: unknown): v is PageKey {
  return typeof v === 'string' && (PAGE_KEYS as readonly string[]).includes(v)
}

export function loadDataset(): DatasetRef | null {
  const v = read(DATASET_KEY) as Partial<DatasetRef> | null
  if (!v || typeof v !== 'object' || typeof v.id !== 'string' || !v.id) return null
  return { id: v.id, name: typeof v.name === 'string' ? v.name : 'dataset.csv', rows: Number(v.rows) || 0, columns: Number(v.columns) || 0 }
}

export function saveDataset(d: DatasetRef) {
  write(DATASET_KEY, { id: d.id, name: d.name, rows: d.rows, columns: d.columns })
}

/** Stored view for this dataset; anything malformed or belonging to another dataset falls back to defaults. */
export function loadView(datasetId: string): StoredView {
  const v = read(VIEW_KEY) as (Partial<StoredView> & { datasetId?: string }) | null
  if (!v || typeof v !== 'object' || v.datasetId !== datasetId) return { ...DEFAULT_VIEW }
  const params: Record<string, string> = {}
  if (v.params && typeof v.params === 'object') for (const [k, x] of Object.entries(v.params)) if (typeof x === 'string') params[k] = x
  const filters = Array.isArray(v.filters)
    ? (v.filters.filter((f) => f && typeof f === 'object' && typeof (f as FilterSpec).column === 'string' && OPS.has((f as FilterSpec).op)) as FilterSpec[])
    : []
  const sampleSize = typeof v.sampleSize === 'number' && v.sampleSize > 0 ? v.sampleSize : null
  return { page: isPageKey(v.page) ? v.page : 'overview', params, filters, sampleSize }
}

export function saveView(datasetId: string, view: StoredView) {
  write(VIEW_KEY, { datasetId, ...view })
}

export function clearView() {
  remove(VIEW_KEY)
}

/** Forget the active dataset and its view state. */
export function clearSession() {
  remove(DATASET_KEY)
  remove(VIEW_KEY)
}
