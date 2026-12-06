import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { ApiError, FilterSpec, J, request, Scope } from './api'
import { useAuth } from './auth'
import { clearSession, clearView, DatasetRef, loadDataset, loadView, PageKey, saveDataset, saveView } from './session'

export type { DatasetRef, PageKey }

interface Ctx {
  dataset: DatasetRef | null
  /** The open dataset can be looked at but not changed (the public demo, or a viewer on a shared dataset). */
  readOnly: boolean
  /** Open a finished dataset (resets the view); null forgets the session and returns to the upload screen. */
  setDataset: (d: DatasetRef | null) => void
  /** Remember a just-created dataset whose analysis is still running, so a refresh can resume the progress view. */
  beginSession: (d: DatasetRef) => void
  /** Switch to the progress view of a saved project whose analysis is (re)running. */
  resumeProject: (d: DatasetRef) => void
  /** True while a stored session is being checked against the backend on startup. */
  restoring: boolean
  restoreError: unknown
  retryRestore: () => void
  /** A stored dataset whose analysis was still running at startup; the upload screen resumes its progress. */
  resume: DatasetRef | null
  page: PageKey
  go: (p: PageKey, params?: Record<string, string>) => void
  params: Record<string, string>
  filters: FilterSpec[]
  setFilters: (f: FilterSpec[]) => void
  sampleSize: number | null
  setSampleSize: (n: number | null) => void
  scope: Scope
  scopeKey: string
  drawer: { title: string; indices?: number[]; where?: FilterSpec[]; subtitle?: string } | null
  openRecords: (d: NonNullable<Ctx['drawer']>) => void
  closeRecords: () => void
  filterOpen: boolean
  setFilterOpen: (b: boolean) => void
  theme: 'light' | 'dark'
  toggleTheme: () => void
  bundle: J | null
  setBundle: (b: J | null) => void
}

const C = createContext<Ctx | null>(null)

export function AppProvider({ children }: { children: ReactNode }) {
  const auth = useAuth()
  const [dataset, setDatasetRaw] = useState<DatasetRef | null>(null)
  const [restoring, setRestoring] = useState<boolean>(() => !auth.ready || loadDataset() !== null)
  const [restoreError, setRestoreError] = useState<unknown>(null)
  const [resume, setResume] = useState<DatasetRef | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [page, setPage] = useState<PageKey>('overview')
  const [params, setParams] = useState<Record<string, string>>({})
  const [filters, setFilters] = useState<FilterSpec[]>([])
  const [sampleSize, setSampleSize] = useState<number | null>(null)
  const [drawer, setDrawer] = useState<Ctx['drawer']>(null)
  const [filterOpen, setFilterOpen] = useState(false)
  const [bundle, setBundle] = useState<J | null>(null)
  const [theme, setTheme] = useState<'light' | 'dark'>(() => (document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'))

  const setDataset = useCallback((d: DatasetRef | null) => {
    if (d) saveDataset(d)
    else clearSession()
    setResume(null)
    setDatasetRaw(d)
    setFilters([])
    setSampleSize(null)
    setPage('overview')
    setParams({})
    setBundle(null)
  }, [])
  const beginSession = useCallback((d: DatasetRef) => {
    clearView() // any stored view belongs to the previous dataset
    saveDataset(d)
  }, [])
  const resumeProject = useCallback((d: DatasetRef) => {
    clearView()
    saveDataset(d)
    setDatasetRaw(null) // leave the dashboard; the upload screen shows this project's progress
    setResume(d)
  }, [])

  // On startup: if a dataset id is stored, check it against the backend instead of showing the upload screen.
  // It waits for the account to be known first, and starts from a clean slate whenever the account changes, so nothing
  // from the previous person's session can show up for the next one.
  useEffect(() => {
    if (!auth.ready) { setRestoring(true); return }
    setDatasetRaw(null); setResume(null); setFilters([]); setSampleSize(null); setPage('overview'); setParams({}); setBundle(null)
    if (!['local', 'signedIn', 'signedOut'].includes(auth.status)) { setRestoring(false); return }
    const ref = loadDataset()
    if (!ref) { setRestoring(false); return }
    let cancelled = false
    setRestoring(true)
    setRestoreError(null)
    request(`/datasets/${ref.id}/status`)
      .then((st: J) => {
        if (cancelled) return
        if (st.status === 'done') {
          const v = loadView(ref.id)
          setDatasetRaw({ ...ref, role: st.role, readOnly: !!st.read_only })
          setPage(v.page); setParams(v.params); setFilters(v.filters); setSampleSize(v.sampleSize)
        } else if (st.status === 'error') {
          clearSession()
        } else {
          setResume({ ...ref, role: st.role, readOnly: !!st.read_only }) // still analysing: the upload screen resumes its progress view
        }
        setRestoring(false)
      })
      .catch((e: unknown) => {
        if (cancelled) return
        if (e instanceof ApiError && e.status === 404) { clearSession(); setRestoring(false) } // stale id: backend no longer has it
        else setRestoreError(e) // backend unreachable: keep the id so the user can retry
      })
    return () => { cancelled = true }
  }, [attempt, auth.ready, auth.status, auth.userKey])
  const retryRestore = useCallback(() => setAttempt((n) => n + 1), [])

  // Keep the current page, its params, filters and sample size across refreshes.
  useEffect(() => {
    if (dataset) saveView(dataset.id, { page, params, filters, sampleSize })
  }, [dataset, page, params, filters, sampleSize])

  const go = useCallback((p: PageKey, pr: Record<string, string> = {}) => {
    setPage(p)
    setParams(pr)
    window.scrollTo({ top: 0 })
  }, [])
  const toggleTheme = useCallback(() => {
    setTheme((t) => {
      const n = t === 'dark' ? 'light' : 'dark'
      document.documentElement.dataset.theme = n
      try { localStorage.setItem('eda-theme', n) } catch { /* storage unavailable */ }
      return n
    })
  }, [])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setDrawer(null) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const scope = useMemo<Scope>(() => ({ filters, sample_size: sampleSize }), [filters, sampleSize])
  const scopeKey = useMemo(() => JSON.stringify(scope), [scope])
  const value: Ctx = {
    dataset, readOnly: !!dataset?.readOnly, setDataset, beginSession, resumeProject, restoring, restoreError, retryRestore, resume, page, go, params, filters, setFilters, sampleSize, setSampleSize, scope, scopeKey,
    drawer, openRecords: setDrawer, closeRecords: () => setDrawer(null), filterOpen, setFilterOpen, theme, toggleTheme, bundle, setBundle,
  }
  return <C.Provider value={value}>{children}</C.Provider>
}

export function useApp(): Ctx {
  const c = useContext(C)
  if (!c) throw new Error('AppProvider missing')
  return c
}
