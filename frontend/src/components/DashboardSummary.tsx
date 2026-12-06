import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiError, J, ProjectSummary, request } from '@/lib/api'
import { bytes } from '@/lib/format'
import { useApp } from '@/lib/state'
import { formatDate } from './ProjectsList'

const EVENTS: Record<string, string> = { 'dataset.uploaded': 'Uploaded', 'dataset.deleted': 'Deleted', 'dataset.imported': 'Imported', 'dataset.removed_by_admin': 'Removed by an administrator' }

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-md border border-line bg-surface px-4 py-3">
      <div className="text-xs text-muted">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums tracking-tight">{value}</div>
      {note && <div className="mt-0.5 text-xs text-faint">{note}</div>}
    </div>
  )
}

/** The signed-in person's own numbers. Hidden when the request fails (it is a summary, never a gate for uploading). */
export default function DashboardSummary() {
  const { setDataset } = useApp()
  const qc = useQueryClient()
  const [err, setErr] = useState<string | null>(null)
  const q = useQuery<J>({ queryKey: ['dashboard'], queryFn: () => request('/dashboard'), retry: false, refetchOnMount: 'always' })
  if (!q.data?.totals) return null
  const t = q.data.totals
  const shared: ProjectSummary[] = q.data.shared ?? []
  const events: J[] = q.data.recent_activity ?? []
  const quota: number | null = t.storage_quota_bytes
  const pctUsed = quota ? Math.min(100, (t.storage_used_bytes / quota) * 100) : 0

  const open = async (p: ProjectSummary) => {
    setErr(null)
    try {
      const rec = (await request(`/projects/${p.id}/open`, {})) as ProjectSummary
      if (rec.status === 'ready') setDataset({ id: rec.id, name: rec.name, rows: rec.rows, columns: rec.columns, role: rec.role, readOnly: rec.role === 'viewer' })
      else setErr('That analysis is not ready yet.')
    } catch (e) {
      setErr(e instanceof ApiError ? e.title : 'Could not open this dataset.')
      void qc.invalidateQueries({ queryKey: ['dashboard'] })
    }
  }

  return (
    <section aria-label="Your dashboard" data-testid="dashboard" className="mx-auto max-w-6xl px-6 pt-2 lg:px-10">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Tile label="Datasets" value={String(t.datasets)} />
        <Tile label="Analyses completed" value={String(t.analyses_completed)} />
        <Tile label="Shared with me" value={String(t.shared_with_me)} />
        <div className="rounded-md border border-line bg-surface px-4 py-3">
          <div className="text-xs text-muted">Storage used</div>
          <div className="mt-1 text-2xl font-semibold tabular-nums tracking-tight">{bytes(t.storage_used_bytes)}</div>
          {quota ? (
            <>
              <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-sunken" role="progressbar" aria-label="Storage used" aria-valuenow={Math.round(pctUsed)} aria-valuemin={0} aria-valuemax={100}>
                <div className={pctUsed > 90 ? 'h-full bg-sev-high' : 'h-full bg-accent'} style={{ width: `${Math.max(2, pctUsed)}%` }} />
              </div>
              <div className="mt-0.5 text-xs text-faint">of {bytes(quota)}</div>
            </>
          ) : quota === 0 ? <div className="mt-1 text-xs text-sev-medium" data-testid="uploads-off">Uploads are turned off for your account.</div> : null}
        </div>
      </div>
      {(shared.length > 0 || events.length > 0) && (
        <div className="mt-4 grid gap-4 lg:grid-cols-2">
          {shared.length > 0 && (
            <div>
              <h2 className="mb-2 text-sm font-semibold">Shared with me</h2>
              {err && <p role="alert" className="mb-2 rounded-md border border-sev-high/40 bg-sev-high/10 px-3 py-2 text-sm">{err}</p>}
              <ul className="divide-y divide-line overflow-hidden rounded-md border border-line bg-surface">
                {shared.map((p) => (
                  <li key={p.id} className="flex items-center gap-3 px-4 py-2.5">
                    <div className="min-w-0 flex-1"><div className="truncate text-sm font-medium" title={p.name}>{p.name}</div>
                      <div className="text-xs text-muted">{p.role === 'editor' ? 'Can edit' : 'View only'} · {p.rows.toLocaleString()} rows</div></div>
                    <button className="btn" onClick={() => void open(p)} aria-label={`Open shared ${p.name}`}>Open</button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {events.length > 0 && (
            <div>
              <h2 className="mb-2 text-sm font-semibold">Recent activity</h2>
              <ul className="divide-y divide-line overflow-hidden rounded-md border border-line bg-surface">
                {events.map((e, i) => (
                  <li key={i} className="flex items-baseline justify-between gap-3 px-4 py-2.5 text-sm">
                    <span className="min-w-0 truncate"><span className="font-medium">{EVENTS[e.event] ?? e.event}</span>{' '}<span className="text-muted">{e.dataset_name ?? 'a dataset'}</span></span>
                    <span className="shrink-0 text-xs text-faint">{formatDate(e.at)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </section>
  )
}
