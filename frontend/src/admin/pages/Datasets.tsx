import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { ArrowLeft } from 'lucide-react'
import { useEffect, useState } from 'react'
import ConfirmDialog from '@/components/ConfirmDialog'
import { ErrorNote, PageHeader, Spinner } from '@/components/ui'
import { ApiError, J, request } from '@/lib/api'
import { bytes, int } from '@/lib/format'
import { adminNavigate } from '../nav'

const PAGE = 25
const STATUS_OPTIONS: [string, string][] = [['', 'All statuses'], ['ready', 'Ready'], ['analyzing', 'Analyzing'], ['failed', 'Failed'], ['interrupted', 'Interrupted']]
const SORTS: [string, string][] = [['created_desc', 'Newest first'], ['created_asc', 'Oldest first'], ['name_asc', 'File name A–Z'], ['owner_asc', 'Owner A–Z'], ['size_desc', 'Largest first'], ['rows_desc', 'Most rows']]

const date = (v?: string | null, time = false) => (v ? new Date(v).toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric', ...(time ? { hour: 'numeric', minute: '2-digit' } : {}) }) : '—')
const num = (v: unknown) => (typeof v === 'number' ? int(v) : '—')

function StatusBadge({ status }: { status: string }) {
  const map: Record<string, [string, string]> = {
    ready: ['Ready', 'text-accent border-accent/40 bg-accent-soft'], analyzing: ['Analyzing', 'text-muted border-strong bg-sunken'],
    failed: ['Failed', 'text-sev-high border-sev-high/40 bg-sev-high/10'], interrupted: ['Interrupted', 'text-sev-medium border-sev-medium/40 bg-sev-medium/10'],
  }
  const [label, cls] = map[status] ?? [status, '']
  return <span className={clsx('inline-flex whitespace-nowrap rounded border px-1.5 py-px text-2xs font-medium', cls)}>{label}</span>
}

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value)
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t) }, [value, ms])
  return v
}
const link = (href: string) => ({ href, onClick: (e: React.MouseEvent) => { if (!e.metaKey && !e.ctrlKey) { e.preventDefault(); adminNavigate(href) } } })

/* ------------------------------------------------------------------------------------------------ list */
function DatasetList({ owner, onOpen, notice }: { owner: string | null; onOpen: (id: string) => void; notice: string | null }) {
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [sort, setSort] = useState('created_desc')
  const [offset, setOffset] = useState(0)
  const term = useDebounced(search.trim())
  const qs = new URLSearchParams({ limit: String(PAGE), offset: String(offset), sort })
  if (term) qs.set('search', term)
  if (status) qs.set('status', status)
  if (owner) qs.set('owner', owner)
  const q = useQuery<J>({ queryKey: ['admin', 'datasets', qs.toString()], queryFn: () => request(`/admin/datasets?${qs}`), retry: false, placeholderData: (p: J | undefined) => p })
  const reset = (f: () => void) => { f(); setOffset(0) }
  const total: number = q.data?.total ?? 0
  return (
    <div>
      <PageHeader title="Datasets" description="Every dataset on the platform. Only metadata is shown; file contents and analysis results stay private to their owners." />
      {notice && <p role="status" className="mb-3 rounded-md border border-accent/40 bg-accent-soft px-3 py-2 text-sm" data-testid="notice">{notice}</p>}
      {owner && (
        <p className="mb-3 flex flex-wrap items-center gap-2 text-sm" data-testid="owner-filter">
          <span className="rounded-full border border-strong bg-sunken px-2.5 py-0.5 text-xs">Filtered to one owner</span>
          <a className="text-accent hover:underline" {...link('/admin/datasets')}>Show all datasets</a>
        </p>
      )}
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <label className="min-w-[14rem] flex-1 text-xs text-muted">Search<input type="search" className="input mt-1 block" placeholder="File name or owner email" value={search} onChange={(e) => reset(() => setSearch(e.target.value))} /></label>
        <label className="text-xs text-muted">Status<select className="input mt-1 block" value={status} onChange={(e) => reset(() => setStatus(e.target.value))}>{STATUS_OPTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <label className="text-xs text-muted">Sort<select className="input mt-1 block" value={sort} onChange={(e) => reset(() => setSort(e.target.value))}>{SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      </div>
      {q.isLoading ? <Spinner label="Loading datasets" /> : q.error ? <ErrorNote error={q.error as Error} /> : total === 0 ? (
        <p className="rounded-md border border-dashed border-strong px-6 py-10 text-center text-sm text-muted" data-testid="datasets-empty">{term || status || owner ? 'No datasets match these filters.' : 'No datasets have been uploaded yet.'}</p>
      ) : (
        <>
          <div className="overflow-x-auto rounded-md border border-line bg-surface">
            <table className="w-full min-w-[820px] text-left text-sm">
              <thead className="border-b border-line text-xs text-muted"><tr>{['File', 'Owner', 'Uploaded', 'Size', 'Rows', 'Columns', 'Status'].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-line">
                {q.data!.items.map((d: J) => (
                  <tr key={d.id} data-testid="dataset-row" className="hover:bg-sunken/60">
                    <td className="max-w-[16rem] px-3 py-2"><button className="block w-full truncate text-left font-medium text-accent hover:underline" onClick={() => onOpen(d.id)} aria-label={`Open ${d.name}`}>{d.name}</button></td>
                    <td className="max-w-[14rem] truncate px-3 py-2"><a className="text-muted hover:text-accent hover:underline" title={d.owner.email} {...link(`/admin/users?user=${d.owner.id}`)}>{d.owner.email}</a></td>
                    <td className="whitespace-nowrap px-3 py-2 text-muted">{date(d.created_at)}</td>
                    <td className="whitespace-nowrap px-3 py-2 tabular-nums">{bytes(d.size_bytes)}</td>
                    <td className="px-3 py-2 tabular-nums">{num(d.rows)}</td>
                    <td className="px-3 py-2 tabular-nums">{num(d.columns)}</td>
                    <td className="px-3 py-2"><StatusBadge status={d.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-muted" data-testid="datasets-count">Showing {offset + 1}–{Math.min(offset + PAGE, total)} of {int(total)} · {bytes(q.data!.total_bytes)} total</span>
            <div className="flex gap-2">
              <button className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button>
              <button className="btn" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>Next</button>
            </div>
          </div>
        </>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------------------------------------ detail */
function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="min-w-0"><dt className="text-xs text-muted">{label}</dt><dd className="mt-0.5 break-words text-sm">{children}</dd></div>
}

function DatasetDetail({ id, onBack, onDeleted }: { id: string; onBack: () => void; onDeleted: (msg: string) => void }) {
  const qc = useQueryClient()
  const [asking, setAsking] = useState(false)
  const [typed, setTyped] = useState('')
  const [reason, setReason] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const q = useQuery<J>({ queryKey: ['admin', 'dataset', id], queryFn: () => request(`/admin/datasets/${id}`), retry: false })
  const history = useQuery<J>({ queryKey: ['admin', 'audit', 'dataset', id], queryFn: () => request(`/admin/audit?target_type=dataset&target_id=${id}&limit=10`), retry: false })
  const close = () => { setAsking(false); setTyped(''); setReason(''); setErr(null) }
  const del = useMutation({
    mutationFn: () => request(`/admin/datasets/${id}`, { confirm_name: typed, reason: reason.trim() || null }, { method: 'DELETE' }),
    onSuccess: (r: J) => {
      for (const k of ['datasets', 'dataset', 'users', 'user', 'audit', 'overview']) void qc.invalidateQueries({ queryKey: ['admin', k] })
      onDeleted(`Deleted “${q.data?.name}”. ${bytes(r.freed_bytes)} released from ${q.data?.owner.email}’s storage.`)
    },
    onError: (e: unknown) => setErr(e instanceof ApiError ? [e.title, e.detail].filter(Boolean).join(' – ') : 'Something went wrong.'),
  })
  if (q.isLoading) return <Spinner label="Loading dataset" />
  if (q.error || !q.data) return <div><button className="btn mb-3" onClick={onBack}><ArrowLeft size={14} />Datasets</button><ErrorNote error={q.error as Error} /></div>
  const d = q.data
  const ok = typed.trim().toLowerCase() === String(d.name).trim().toLowerCase()
  return (
    <div>
      <button className="btn mb-3" onClick={onBack}><ArrowLeft size={14} />Datasets</button>
      <PageHeader title={d.name} description={<span className="flex flex-wrap items-center gap-2"><span>Owned by <a className="text-accent hover:underline" {...link(`/admin/users?user=${d.owner.id}`)}>{d.owner.email}</a></span><StatusBadge status={d.status} /></span>} />
      <dl className="grid grid-cols-2 gap-x-6 gap-y-4 rounded-md border border-line bg-surface p-4 lg:grid-cols-4" data-testid="dataset-fields">
        <Field label="Uploaded">{date(d.created_at, true)}</Field>
        <Field label="File size">{bytes(d.size_bytes)}</Field>
        <Field label="Rows">{num(d.rows)}</Field>
        <Field label="Columns">{num(d.columns)}</Field>
        <Field label="File type">{d.file_type ?? '—'}</Field>
        <Field label="Last analysed">{date(d.analyzed_at, true)}</Field>
        <Field label="Analysis sample">{typeof d.sample_size === 'number' ? `${int(d.sample_size)} rows` : 'All rows'}</Field>
        <Field label="Shared with">{int(d.shares.viewers)} viewer{d.shares.viewers === 1 ? '' : 's'}, {int(d.shares.editors)} editor{d.shares.editors === 1 ? '' : 's'}</Field>
        {d.error_title && <Field label="Processing error">{d.error_title}</Field>}
      </dl>
      <p className="mt-2 text-xs text-faint">Metadata only. Column names, values, previews and analysis results are not available here.</p>

      <section aria-label="Dataset actions" className="mt-5">
        <h2 className="text-sm font-semibold">Actions</h2>
        <div className="mt-2"><button className="btn text-sev-high" onClick={() => setAsking(true)}>Delete dataset…</button></div>
      </section>

      <section aria-label="Administrative history" className="mt-6">
        <h2 className="text-sm font-semibold">Administrative history</h2>
        {history.isLoading ? <Spinner label="Loading history" /> : !history.data?.items.length ? <p className="mt-2 text-sm text-muted">No administrative actions on this dataset yet.</p> : (
          <ul className="mt-2 divide-y divide-line rounded-md border border-line bg-surface">
            {history.data.items.map((r: J) => <li key={r.id} className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-2 text-sm"><span className="font-medium">{r.action} <span className="font-normal text-muted">by {r.actor.email ?? 'system'}</span></span><time className="text-xs text-faint" dateTime={r.at}>{date(r.at, true)}</time></li>)}
          </ul>
        )}
      </section>

      {asking && (
        <ConfirmDialog title={`Delete ${d.name}?`} confirmLabel="Delete permanently" busy={del.isPending} confirmDisabled={!ok} error={err} onCancel={close} onConfirm={() => del.mutate()}>
          <p>This permanently deletes the dataset, its stored file and its analysis, and releases <strong>{bytes(d.size_bytes)}</strong> of {d.owner.email}’s storage. Anyone it was shared with loses access. This cannot be undone.</p>
          <label className="mt-3 block text-xs text-muted">Type <strong className="text-ink">{d.name}</strong> to confirm<input className="input mt-1 block" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} /></label>
          <label className="mt-3 block text-xs text-muted">Reason (optional, recorded in the audit log)<textarea className="input mt-1 block h-16" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        </ConfirmDialog>
      )}
    </div>
  )
}

export default function Datasets() {
  const params = () => new URLSearchParams(window.location.search)
  const [id, setId] = useState<string | null>(() => params().get('dataset'))
  const [owner] = useState<string | null>(() => params().get('owner'))
  const [notice, setNotice] = useState<string | null>(null)
  const open = (v: string | null) => {
    setId(v)
    const qs = new URLSearchParams()
    if (v) qs.set('dataset', v); else if (owner) qs.set('owner', owner)
    window.history.replaceState({}, '', `/admin/datasets${qs.toString() ? `?${qs}` : ''}`)
  }
  return id ? <DatasetDetail id={id} onBack={() => open(null)} onDeleted={(m) => { setNotice(m); open(null) }} /> : <DatasetList owner={owner} onOpen={(v) => { setNotice(null); open(v) }} notice={notice} />
}
