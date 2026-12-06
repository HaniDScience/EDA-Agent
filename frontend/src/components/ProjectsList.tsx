import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, FolderOpen, Loader2, RotateCw } from 'lucide-react'
import clsx from 'clsx'
import { useState } from 'react'
import { ApiError, J, ProjectStatus, ProjectSummary, request } from '@/lib/api'
import { clearSession, loadDataset } from '@/lib/session'
import { useApp } from '@/lib/state'
import ConfirmDialog from './ConfirmDialog'
import { Spinner } from './ui'

const STATUS: Record<ProjectStatus, { label: string; cls: string; icon: JSX.Element }> = {
  ready: { label: 'Ready', cls: 'border-accent/40 bg-accent-soft text-accent', icon: <CheckCircle2 size={12} aria-hidden /> },
  analyzing: { label: 'Analyzing', cls: 'border-sev-low/40 bg-sev-low/10 text-sev-low', icon: <Loader2 size={12} className="animate-spin" aria-hidden /> },
  interrupted: { label: 'Interrupted', cls: 'border-sev-medium/40 bg-sev-medium/10 text-sev-medium', icon: <RotateCw size={12} aria-hidden /> },
  failed: { label: 'Failed', cls: 'border-sev-high/40 bg-sev-high/10 text-sev-high', icon: <AlertTriangle size={12} aria-hidden /> },
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
}

function EmptyProjects({ action }: { action?: () => void }) {
  return (
    <div className="rounded-md border border-dashed border-strong px-6 py-10 text-center" data-testid="projects-empty">
      <FolderOpen className="mx-auto text-faint" size={28} strokeWidth={1.5} aria-hidden />
      <h3 className="mt-3 text-sm font-semibold">No projects yet</h3>
      <p className="mx-auto mt-1 max-w-sm text-sm text-muted">Upload a dataset to create your first analysis. It will be saved here so you can come back to it.</p>
      {action && <button className="btn btn-primary mt-4" onClick={action}>Upload a dataset</button>}
    </div>
  )
}

/**
 * Saved analyses, newest first, with Open and Delete (after confirmation).
 * `home` is the compact list on the upload screen (hidden when empty, since the dropzone is the call to action);
 * `page` is the full Recent Projects page with an empty state.
 */
export default function ProjectsList({ variant, limit = 5 }: { variant: 'home' | 'page'; limit?: number }) {
  const { dataset, setDataset, resumeProject } = useApp()
  const qc = useQueryClient()
  const [all, setAll] = useState(false)
  const [pendingDelete, setPendingDelete] = useState<ProjectSummary | null>(null)
  const [openingId, setOpeningId] = useState<string | null>(null)
  const [openError, setOpenError] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  const q = useQuery<J>({
    queryKey: ['projects'], queryFn: () => request('/projects'), retry: false, refetchOnMount: 'always',
    refetchInterval: (query) => ((query.state.data?.projects as ProjectSummary[] | undefined)?.some((p) => p.status === 'analyzing') ? 2000 : false),
  })
  const projects: ProjectSummary[] = q.data?.projects ?? []

  const open = async (p: ProjectSummary) => {
    setOpenError(null); setOpeningId(p.id)
    try {
      const rec = (await request(`/projects/${p.id}/open`, {})) as ProjectSummary
      const ref = { id: rec.id, name: rec.name, rows: rec.rows, columns: rec.columns, role: rec.role, readOnly: rec.role === 'viewer' }
      if (rec.status === 'ready') { if (dataset?.id !== rec.id) setDataset(ref); else setDataset({ ...ref }) }
      else if (rec.status === 'failed') setOpenError(rec.error?.title ?? 'This analysis failed and cannot be opened.')
      else resumeProject(ref)
    } catch (e) {
      setOpenError(e instanceof ApiError ? `${e.title}${e.detail ? `: ${e.detail}` : ''}` : 'Could not open this project.')
      void qc.invalidateQueries({ queryKey: ['projects'] })
    } finally { setOpeningId(null) }
  }

  const del = useMutation({
    mutationFn: (p: ProjectSummary) => request(`/projects/${p.id}`, undefined, { method: 'DELETE' }),
    onSuccess: (_r, p) => {
      if (loadDataset()?.id === p.id) clearSession()
      setPendingDelete(null); setDeleteError(null)
      void qc.invalidateQueries({ queryKey: ['projects'] })
      void qc.invalidateQueries({ queryKey: ['dashboard'] })
      if (dataset?.id === p.id) setDataset(null) // deleting the project you are viewing returns to the upload screen
    },
    onError: (e) => setDeleteError(e instanceof ApiError ? e.title : 'Could not delete this project.'),
  })

  if (q.isLoading) return variant === 'page' ? <Spinner label="Loading projects" /> : null
  if (q.error) {
    if (variant === 'home') return null // history is optional; never block the upload screen
    return <div role="alert" className="rounded-md border border-line bg-sunken px-4 py-3 text-sm text-muted">Project history is not available right now{q.error instanceof ApiError && q.error.status === 404 ? ' (it is turned off on this server).' : '.'}</div>
  }
  if (!projects.length) return variant === 'page' ? <EmptyProjects action={() => setDataset(null)} /> : null

  const shown = variant === 'home' && !all ? projects.slice(0, limit) : projects
  return (
    <div data-testid="projects-list">
      {variant === 'home' && <h2 className="mb-2 text-sm font-semibold">Recent projects</h2>}
      {openError && <p role="alert" className="mb-2 rounded-md border border-sev-high/40 bg-sev-high/10 px-3 py-2 text-sm">{openError}</p>}
      <ul className="divide-y divide-line overflow-hidden rounded-md border border-line bg-surface">
        {shown.map((p) => {
          const st = STATUS[p.status] ?? STATUS.failed
          const current = dataset?.id === p.id
          return (
            <li key={p.id} data-testid="project-row" className="flex flex-wrap items-center gap-x-4 gap-y-2.5 px-4 py-3">
              <div className="min-w-0 flex-1 basis-56">
                <div className="flex items-center gap-2">
                  <span className="truncate text-sm font-medium" title={p.name}>{p.name}</span>
                  {current && <span className="shrink-0 rounded bg-sunken px-1.5 py-px text-2xs text-muted">Open now</span>}
                </div>
                <div className="mt-0.5 text-xs text-muted">
                  {p.rows.toLocaleString()} rows × {p.columns} columns · {p.status === 'analyzing' || p.status === 'interrupted' ? 'Uploaded' : 'Analyzed'} {formatDate(p.analyzed_at ?? p.created_at)}
                </div>
                {p.status === 'failed' && p.error?.title && <div className="mt-0.5 text-xs text-sev-high">{p.error.title}</div>}
              </div>
              <span className={clsx('inline-flex items-center gap-1 rounded border px-1.5 py-px text-2xs font-medium', st.cls)}>{st.icon}{st.label}</span>
              <div className="flex gap-2">
                <button className="btn btn-primary" disabled={p.status === 'failed' || openingId === p.id || (current && variant === 'page')} onClick={() => void open(p)} aria-label={`Open ${p.name}`}>
                  {openingId === p.id ? 'Opening…' : p.status === 'interrupted' ? 'Resume' : 'Open'}
                </button>
                <button className="btn" onClick={() => { setDeleteError(null); setPendingDelete(p) }} aria-label={`Delete ${p.name}`}>Delete</button>
              </div>
            </li>
          )
        })}
      </ul>
      {variant === 'home' && projects.length > limit && (
        <button className="mt-2 text-sm font-medium text-accent hover:underline" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${projects.length}`}</button>
      )}
      {pendingDelete && (
        <ConfirmDialog title="Delete this project?" confirmLabel="Delete permanently" busy={del.isPending} error={deleteError}
          onCancel={() => setPendingDelete(null)} onConfirm={() => del.mutate(pendingDelete)}>
          <strong className="text-ink">{pendingDelete.name}</strong> ({pendingDelete.rows.toLocaleString()} rows × {pendingDelete.columns} columns) and its saved analysis will be removed from this computer. This cannot be undone. Other projects are not affected.
        </ConfirmDialog>
      )}
    </div>
  )
}
