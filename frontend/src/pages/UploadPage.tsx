import { useQuery } from '@tanstack/react-query'
import { Check, Circle, FileSpreadsheet, Loader2, Moon, Sun } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import clsx from 'clsx'
import { ApiError, J, request, upload } from '@/lib/api'
import { clearSession } from '@/lib/session'
import { useApp } from '@/lib/state'
import { bytes } from '@/lib/format'
import ProjectsList from '@/components/ProjectsList'
import { ErrorNote } from '@/components/ui'
import AccountMenu from '@/components/AccountMenu'
import DashboardSummary from '@/components/DashboardSummary'

const STEPS = ['Uploading dataset', 'Profiling columns', 'Checking data quality', 'Computing statistics', 'Detecting relationships', 'Detecting outliers', 'Generating insights', 'Preparing dashboard']

export default function UploadPage() {
  const { setDataset, beginSession, resume, theme, toggleTheme } = useApp()
  const [drag, setDrag] = useState(false)
  const [busy, setBusy] = useState<null | { id: string; name: string; rows: number; columns: number }>(resume)
  const [uploading, setUploading] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)
  const input = useRef<HTMLInputElement>(null)
  const cfg = useQuery<J>({ queryKey: ['config'], queryFn: () => request('/config'), retry: false })

  const start = useCallback(async (kind: 'file' | 'demo', file?: File) => {
    setError(null)
    setUploading(file?.name ?? 'demo_customers.csv')
    try {
      const r = kind === 'file' ? await upload(file!) : await request('/datasets/demo', {})
      const ref = { id: r.id, name: r.name, rows: r.rows, columns: r.columns }
      beginSession(ref) // remember the id now, so a refresh during analysis resumes instead of starting over
      setBusy(ref)
    } catch (e) {
      setError(e)
    } finally {
      setUploading(null)
    }
  }, [beginSession])

  // Opening a saved project whose analysis is (re)running shows its progress here.
  useEffect(() => { if (resume) setBusy(resume) }, [resume])

  const status = useQuery<J>({
    queryKey: ['status', busy?.id], enabled: !!busy, retry: false,
    queryFn: () => request(`/datasets/${busy!.id}/status`),
    refetchInterval: (q) => (q.state.data?.status === 'done' || q.state.data?.status === 'error' ? false : 400),
  })
  const st = status.data
  // A resumed or running analysis that the backend no longer knows about, or that failed, must not be retried after a refresh.
  const gone = status.error instanceof ApiError && status.error.status === 404
  useEffect(() => {
    if (gone || st?.status === 'error') clearSession()
    if (gone) setBusy(null)
  }, [gone, st?.status])
  useEffect(() => {
    if (busy && st?.status === 'done') { const t = setTimeout(() => setDataset({ ...busy, role: st.role, readOnly: !!st.read_only }), 250); return () => clearTimeout(t) }
  }, [busy, st?.status, setDataset])

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault(); setDrag(false)
    const f = e.dataTransfer.files?.[0]
    if (f) void start('file', f)
  }

  const limit = cfg.data?.limits?.max_upload_mb
  const failed = st?.status === 'error'

  return (
    <div className="min-h-screen">
      <header className="flex items-center justify-between px-6 py-4 lg:px-10">
        <div className="flex items-center gap-2">
          <svg width="22" height="22" viewBox="0 0 32 32" aria-hidden><rect width="32" height="32" rx="6" fill="rgb(var(--accent))" /><rect x="7" y="17" width="4" height="8" fill="white" /><rect x="14" y="11" width="4" height="14" fill="white" /><rect x="21" y="6" width="4" height="19" fill="white" /></svg>
          <span className="text-[15px] font-semibold tracking-tight">EDA Analyst</span>
        </div>
        <div className="flex items-center gap-1"><button className="btn btn-quiet px-2" onClick={toggleTheme} aria-label="Toggle theme">{theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}</button><AccountMenu /></div>
      </header>

      {!busy && <DashboardSummary />}

      <main className="mx-auto grid max-w-6xl gap-10 px-6 pb-16 pt-6 lg:grid-cols-[1.05fr_1fr] lg:gap-16 lg:px-10 lg:pt-14">
        <section>
          <h1 className="serif max-w-xl text-[34px] font-medium leading-[1.15] tracking-tight lg:text-[42px]">Upload a CSV and get a first-pass analysis you can trust.</h1>
          <p className="mt-4 max-w-lg text-[15px] leading-relaxed text-muted">
            Every number comes from statistical code, not a language model. The planner picks only the analyses that fit your columns, then each finding says what was found, why it matters and what to check next.
          </p>
          <ol className="mt-8 max-w-lg space-y-3 text-sm">
            {[['Profile', 'Identifies IDs, categories, dates and likely targets so IDs never end up in a correlation matrix.'], ['Check', 'Flags missing values, duplicates, mixed types, sentinels and inconsistent labels, without changing your data.'], ['Explain', 'Outliers, associations and trends come with the method used and its limits.']].map(([t, d]) => (
              <li key={t} className="grid grid-cols-[72px_1fr] gap-3 border-t border-line pt-3"><span className="font-semibold">{t}</span><span className="text-muted">{d}</span></li>
            ))}
          </ol>
        </section>

        <section aria-live="polite">
          {!busy ? (
            <>
              <div
                onDragOver={(e) => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)} onDrop={onDrop}
                className={clsx('rounded-md border-2 border-dashed px-6 py-12 text-center transition-colors', drag ? 'border-accent bg-accent-soft' : 'border-strong bg-surface')}
              >
                {uploading ? (
                  <div className="flex flex-col items-center gap-3 text-sm text-muted"><Loader2 className="animate-spin" />Uploading {uploading}…</div>
                ) : (
                  <>
                    <FileSpreadsheet className="mx-auto text-faint" size={30} strokeWidth={1.5} />
                    <p className="mt-3 text-base font-medium">Drop a CSV file here</p>
                    <p className="mt-1 text-sm text-muted">or</p>
                    <button className="btn btn-primary mt-3" onClick={() => input.current?.click()}>Choose a file</button>
                    <input ref={input} type="file" accept=".csv,.tsv,.txt,text/csv" className="sr-only" aria-label="CSV file" onChange={(e) => { const f = e.target.files?.[0]; if (f) void start('file', f); e.target.value = '' }} />
                    <p className="mt-4 text-xs text-faint">CSV, TSV or TXT{limit ? ` · up to ${limit} MB` : ''} · encoding and delimiter are detected automatically</p>
                  </>
                )}
              </div>
              {error ? <ErrorNote className="mt-4" error={error} /> : null}
              {cfg.error ? <ErrorNote className="mt-4" error={cfg.error as ApiError} /> : null}
              {cfg.data?.platform?.features?.demo !== false && <p className="mt-5 text-sm text-muted">No file at hand? <button className="font-medium text-accent hover:underline" onClick={() => void start('demo')}>Try a synthetic customer dataset</button> with deliberately planted data problems.</p>}
              <div className="mt-8"><ProjectsList variant="home" /></div>
              <p className="mt-6 text-xs text-faint">{cfg.data?.ai?.enabled ? `AI explanations use ${cfg.data.ai.provider} (${cfg.data.ai.model}) and are checked against computed numbers.` : 'No LLM key is configured, so explanations are generated by deterministic rules. Add a key in backend/.env to enable AI wording.'}</p>
            </>
          ) : (
            <div className="rounded-md border border-line bg-surface p-6">
              <div className="flex items-baseline justify-between gap-3">
                <h2 className="truncate text-base font-semibold">{busy.name}</h2>
                <span className="shrink-0 text-xs text-muted">{busy.rows.toLocaleString()} rows × {busy.columns} columns</span>
              </div>
              <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-sunken" role="progressbar" aria-valuenow={Math.round((st?.progress ?? 0) * 100)} aria-valuemin={0} aria-valuemax={100} aria-label="Analysis progress">
                <div className="h-full rounded-full bg-accent transition-all duration-300" style={{ width: `${Math.max(4, (st?.progress ?? 0) * 100)}%` }} />
              </div>
              <ul className="mt-5 space-y-2.5">
                {(st?.steps ?? STEPS.map((l) => ({ label: l, status: 'pending' }))).map((s: J, i: number) => (
                  <li key={i} className={clsx('flex items-center gap-2.5 text-sm', s.status === 'pending' && 'text-faint')}>
                    {s.status === 'done' ? <Check size={15} className="text-accent" /> : s.status === 'running' ? <Loader2 size={15} className="animate-spin text-accent" /> : <Circle size={15} />}
                    <span className={clsx(s.status === 'running' && 'font-medium')}>{s.label}</span>
                    {s.note && <span className="text-xs text-muted">{s.note}</span>}
                    {s.seconds !== undefined && s.status === 'done' && <span className="ml-auto text-xs text-faint">{s.seconds}s</span>}
                  </li>
                ))}
              </ul>
              {failed && (
                <div className="mt-5">
                  <ErrorNote error={new ApiError(500, st.error?.title ?? 'The analysis failed', st.error?.detail, st.error?.hint)} />
                  <button className="btn mt-3" onClick={() => setBusy(null)}>Upload a different file</button>
                </div>
              )}
              {status.error && !failed && <ErrorNote className="mt-5" error={status.error} />}
            </div>
          )}
        </section>
      </main>
      <footer className="sr-only">{bytes(0)}</footer>
    </div>
  )
}
