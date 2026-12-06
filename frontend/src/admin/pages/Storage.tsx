import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { useEffect, useState } from 'react'
import ConfirmDialog from '@/components/ConfirmDialog'
import { ErrorNote, PageHeader, Spinner } from '@/components/ui'
import { ApiError, J, request } from '@/lib/api'
import { bytes, int } from '@/lib/format'
import { adminNavigate } from '../nav'

const PAGE = 25
const MB = 1048576
const mbLabel = (b: number | null | undefined) => (b === null || b === undefined ? 'No limit' : b === 0 ? '0 MB (uploads off)' : bytes(b))
const link = (href: string) => ({ href, onClick: (e: React.MouseEvent) => { if (!e.metaKey && !e.ctrlKey) { e.preventDefault(); adminNavigate(href) } } })
const errText = (e: unknown) => (e instanceof ApiError ? [e.title, e.detail].filter(Boolean).join(' – ') : 'Something went wrong.')

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value)
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t) }, [value, ms])
  return v
}

function Tile({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: 'warn' }) {
  return (
    <div className="rounded-md border border-line bg-surface px-4 py-3" data-testid="tile">
      <div className="text-xs text-muted">{label}</div>
      <div className={clsx('mt-1 text-2xl font-semibold tabular-nums tracking-tight', tone === 'warn' && 'text-sev-medium')}>{value}</div>
      {note && <div className="mt-0.5 text-xs text-faint">{note}</div>}
    </div>
  )
}

/** Storage held by today's datasets, by upload date (a real series from the database). */
function Growth({ data }: { data: { day: string; cumulative_bytes: number; uploaded_bytes: number }[] }) {
  const w = 600, h = 120
  const max = Math.max(1, ...data.map((d) => d.cumulative_bytes))
  const x = (i: number) => (data.length > 1 ? (i / (data.length - 1)) * w : 0)
  const y = (v: number) => h - (v / max) * (h - 4) - 1
  const line = data.map((d, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(d.cumulative_bytes).toFixed(1)}`).join(' ')
  const added = data.reduce((a, d) => a + d.uploaded_bytes, 0)
  const now = data[data.length - 1]?.cumulative_bytes ?? 0
  return (
    <figure className="rounded-md border border-line bg-surface px-4 py-3" data-testid="growth">
      <figcaption className="flex flex-wrap items-baseline justify-between gap-2"><span className="text-sm font-semibold">Storage growth, last 30 days</span><span className="text-xs text-muted">{bytes(now)} now · {bytes(added)} added in this period</span></figcaption>
      {data.length < 2 ? <p className="mt-2 text-sm text-muted">Not enough history yet.</p> : (
        <>
          <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" className="mt-2 h-28 w-full" role="img" aria-label={`Storage held by existing datasets grew from ${bytes(data[0].cumulative_bytes)} to ${bytes(now)} over ${data.length} days`}>
            <path d={`${line} L${w},${h} L0,${h} Z`} className="fill-accent" opacity="0.12" />
            <path d={line} fill="none" strokeWidth="2" className="stroke-accent" vectorEffect="non-scaling-stroke" />
            <line x1="0" x2={w} y1={h - 0.5} y2={h - 0.5} className="stroke-[rgb(var(--line-strong))]" vectorEffect="non-scaling-stroke" />
          </svg>
          <div className="mt-1 flex justify-between text-2xs text-faint"><span>{data[0].day.slice(5)}</span><span>{data[data.length - 1].day.slice(5)}</span></div>
        </>
      )}
    </figure>
  )
}

function Meter({ pct, atLimit, label }: { pct: number | null; atLimit: boolean; label: string }) {
  const v = pct === null ? (atLimit ? 100 : 0) : Math.min(100, pct)
  return (
    <div className="flex items-center gap-2" data-testid="meter">
      <div className="h-1.5 w-20 shrink-0 overflow-hidden rounded-full bg-sunken" role="progressbar" aria-label={label} aria-valuenow={Math.round(v)} aria-valuemin={0} aria-valuemax={100}>
        <div className={clsx('h-full', atLimit || v >= 90 ? 'bg-sev-high' : v >= 80 ? 'bg-sev-medium' : 'bg-accent')} style={{ width: `${v ? Math.max(3, v) : 0}%` }} />
      </div>
      <span className="w-12 text-right text-xs tabular-nums text-muted">{pct === null ? (atLimit ? 'Full' : '—') : `${pct}%`}</span>
    </div>
  )
}

function StateBadge({ state }: { state: string }) {
  const map: Record<string, [string, string]> = { active: ['Active', 'text-accent border-accent/40 bg-accent-soft'], suspended: ['Suspended', 'text-sev-medium border-sev-medium/40 bg-sev-medium/10'], pending_deletion: ['Pending deletion', 'text-sev-high border-sev-high/40 bg-sev-high/10'] }
  const [label, cls] = map[state] ?? [state, '']
  return <span className={clsx('inline-flex whitespace-nowrap rounded border px-1.5 py-px text-2xs font-medium', cls)}>{label}</span>
}

/* ------------------------------------------------------------------------------------------------ limits + default quota */
function Limits({ o, onNotice }: { o: J; onNotice: (m: string) => void }) {
  const qc = useQueryClient()
  const [asking, setAsking] = useState(false)
  const [mb, setMb] = useState('')
  const [reason, setReason] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const cfg = o.limits.configured, prov = o.limits.provider
  const parsed = /^\d+$/.test(mb.trim()) ? Number(mb.trim()) : null
  const close = () => { setAsking(false); setMb(''); setReason(''); setErr(null) }
  const save = useMutation({
    mutationFn: () => request('/admin/storage/default-quota', { quota_mb: parsed, reason: reason.trim() || null }, { method: 'PUT' }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['admin'] }); onNotice(`Default quota is now ${parsed === 0 ? 'unlimited' : `${int(parsed!)} MB`}.`); close() },
    onError: (e: unknown) => setErr(errText(e)),
  })
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <section aria-label="Configured limits" className="rounded-md border border-line bg-surface px-4 py-3" data-testid="limits-configured">
        <h2 className="text-sm font-semibold">Limits you configured</h2>
        <p className="text-xs text-muted">Enforced by this server on every upload.</p>
        <dl className="mt-2 divide-y divide-line text-sm">
          <div className="flex justify-between gap-3 py-1.5"><dt className="text-muted">Default quota per user</dt><dd className="tabular-nums">{mbLabel(cfg.default_quota_bytes)}</dd></div>
          <div className="flex justify-between gap-3 py-1.5"><dt className="text-muted">Largest single upload</dt><dd className="tabular-nums">{bytes(cfg.max_upload_bytes)}</dd></div>
          <div className="flex justify-between gap-3 py-1.5"><dt className="text-muted">Users with an individual quota</dt><dd className="tabular-nums">{int(o.quotas.users_with_individual_quota)}</dd></div>
          <div className="flex justify-between gap-3 py-1.5"><dt className="text-muted">Total promised to users</dt><dd className="tabular-nums">{bytes(o.quotas.allocated_bytes)}{o.quotas.users_unlimited ? ` + ${int(o.quotas.users_unlimited)} with no limit` : ''}</dd></div>
        </dl>
        <button className="btn mt-3" onClick={() => setAsking(true)}>Change default quota…</button>
      </section>
      <section aria-label="Provider capacity" className="rounded-md border border-dashed border-strong bg-surface px-4 py-3" data-testid="limits-provider">
        <h2 className="text-sm font-semibold">Provider capacity <span className="ml-1 rounded bg-sunken px-1.5 py-px text-2xs font-medium text-muted">{prov.declared_capacity_bytes ? 'declared by you, not measured' : 'not declared'}</span></h2>
        <p className="mt-1 text-sm">{prov.declared_capacity_bytes ? <>You declared <strong>{bytes(prov.declared_capacity_bytes)}</strong> for your Supabase plan. Currently used: <strong>{bytes(o.usage.used_bytes)}</strong> ({Math.round((o.usage.used_bytes / prov.declared_capacity_bytes) * 100)}% of that figure).</> : 'No capacity declared. Set PROVIDER_STORAGE_CAPACITY_MB to compare usage against your plan.'}</p>
        {prov.over_allocated && <p role="note" className="mt-2 rounded-md border border-sev-medium/40 bg-sev-medium/10 px-3 py-2 text-sm" data-testid="over-allocated">Quotas promised to users exceed the declared capacity (or some users have no limit). That works only while users stay below their quotas.</p>}
        <p className="mt-2 text-xs text-faint">{prov.note}</p>
      </section>
      {asking && (
        <ConfirmDialog title="Change the default storage quota" confirmLabel="Save default quota" busyLabel="Saving…" danger={false} busy={save.isPending} confirmDisabled={parsed === null} error={err} onCancel={close} onConfirm={() => save.mutate()}>
          <p>Currently <strong>{mbLabel(cfg.default_quota_bytes)}</strong>. The default applies to every user who has no individual quota (new accounts and existing ones). Nobody’s data is deleted; users already above a lowered default simply can’t upload until they are under it. Enter <strong>0</strong> for no limit.</p>
          <label className="mt-3 block text-xs text-muted">New default (MB)<input className="input mt-1 block" inputMode="numeric" autoComplete="off" value={mb} onChange={(e) => setMb(e.target.value)} /></label>
          <label className="mt-3 block text-xs text-muted">Reason (optional, recorded in the audit log)<textarea className="input mt-1 block h-16" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        </ConfirmDialog>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------------------------------------ per-user table */
function QuotaDialog({ u: listed, onClose, onSaved }: { u: J; onClose: () => void; onSaved: (m: string) => void }) {
  const qc = useQueryClient()
  // the list can be a minute old, so the dialog reads this one user afresh (usage may have changed since the list loaded)
  const fresh = useQuery<J>({ queryKey: ['admin', 'storage-user', listed.id], queryFn: () => request(`/admin/storage/users/${listed.id}`), retry: false, staleTime: 0, gcTime: 0 })
  const u = fresh.data ?? listed
  const [mb, setMb] = useState(u.individual_quota_bytes === null ? '' : String(Math.round(u.individual_quota_bytes / MB)))
  const [reason, setReason] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const parsed = /^\d+$/.test(mb.trim()) ? Number(mb.trim()) : null
  const save = useMutation({
    mutationFn: (value: number | null) => request(`/admin/storage/users/${u.id}/quota`, { quota_mb: value, reason: reason.trim() || null }, { method: 'PUT' }),
    onSuccess: (r: J, value) => {
      void qc.invalidateQueries({ queryKey: ['admin'] })
      onSaved(`${u.email}: ${value === null ? 'now uses the default quota' : `quota set to ${value === 0 ? '0 MB (uploads off)' : `${int(value)} MB`}`}.${r.over_quota ? ' They are above it, so they cannot upload until they are under it; nothing was deleted.' : ''}`)
    },
    onError: (e: unknown) => setErr(errText(e)),
  })
  const lowering = parsed !== null && parsed * MB < u.used_bytes
  return (
    <ConfirmDialog title={`Storage quota for ${u.email}`} confirmLabel="Save quota" busyLabel="Saving…" danger={false} busy={save.isPending} confirmDisabled={parsed === null} error={err} onCancel={onClose} onConfirm={() => save.mutate(parsed)}>
      <p>Using <strong>{bytes(u.used_bytes)}</strong>. Current quota: <strong>{mbLabel(u.effective_quota_bytes)}</strong> ({u.quota_source === 'individual' ? 'individual' : u.quota_source === 'default' ? 'platform default' : 'no limit'}). The change applies to their very next upload.</p>
      <label className="mt-3 block text-xs text-muted">Quota (MB; 0 turns uploads off)<input className="input mt-1 block" inputMode="numeric" autoComplete="off" value={mb} onChange={(e) => setMb(e.target.value)} /></label>
      {lowering && <p role="note" className="mt-2 text-xs text-sev-medium" data-testid="lowering-note">This is below what they already store. Their data is kept, but they can’t upload until they are under the quota.</p>}
      <label className="mt-3 block text-xs text-muted">Reason (optional, recorded in the audit log)<textarea className="input mt-1 block h-16" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
      {u.individual_quota_bytes !== null && <button type="button" className="btn mt-3" disabled={save.isPending} onClick={() => save.mutate(null)}>Use the platform default instead</button>}
    </ConfirmDialog>
  )
}

function UsersTable({ onNotice }: { onNotice: (m: string) => void }) {
  const [search, setSearch] = useState('')
  const [state, setState] = useState('')
  const [usage, setUsage] = useState('')
  const [sort, setSort] = useState('used_desc')
  const [offset, setOffset] = useState(0)
  const [edit, setEdit] = useState<J | null>(null)
  const term = useDebounced(search.trim())
  const qs = new URLSearchParams({ limit: String(PAGE), offset: String(offset), sort })
  if (term) qs.set('search', term)
  if (state) qs.set('state', state)
  if (usage) qs.set('usage', usage)
  const q = useQuery<J>({ queryKey: ['admin', 'storage-users', qs.toString()], queryFn: () => request(`/admin/storage/users?${qs}`), retry: false, placeholderData: (p: J | undefined) => p })
  const reset = (f: () => void) => { f(); setOffset(0) }
  const total: number = q.data?.total ?? 0
  return (
    <div>
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <label className="min-w-[14rem] flex-1 text-xs text-muted">Search<input type="search" className="input mt-1 block" placeholder="Email or name" value={search} onChange={(e) => reset(() => setSearch(e.target.value))} /></label>
        <label className="text-xs text-muted">Account<select className="input mt-1 block" value={state} onChange={(e) => reset(() => setState(e.target.value))}><option value="">All accounts</option><option value="active">Active</option><option value="suspended">Suspended</option><option value="pending_deletion">Pending deletion</option></select></label>
        <label className="text-xs text-muted">Usage<select className="input mt-1 block" value={usage} onChange={(e) => reset(() => setUsage(e.target.value))}><option value="">All usage</option><option value="near_limit">Near limit (80%+)</option><option value="at_limit">At limit</option><option value="custom">Individual quota</option><option value="unlimited">No limit</option><option value="empty">Using nothing</option></select></label>
        <label className="text-xs text-muted">Sort<select className="input mt-1 block" value={sort} onChange={(e) => reset(() => setSort(e.target.value))}><option value="used_desc">Most used</option><option value="percent_desc">Highest % of quota</option><option value="quota_desc">Largest quota</option><option value="email_asc">Email A–Z</option></select></label>
      </div>
      {q.isLoading ? <Spinner label="Loading users" /> : q.error ? <ErrorNote error={q.error as Error} /> : total === 0 ? (
        <p className="rounded-md border border-dashed border-strong px-6 py-10 text-center text-sm text-muted" data-testid="storage-empty">No users match these filters.</p>
      ) : (
        <>
          <div className="overflow-x-auto rounded-md border border-line bg-surface">
            <table className="w-full min-w-[860px] text-left text-sm">
              <thead className="border-b border-line text-xs text-muted"><tr>{['User', 'Status', 'Used', 'Quota', 'Of quota', ''].map((h, i) => <th key={i} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-line">
                {q.data!.items.map((u: J) => (
                  <tr key={u.id} data-testid="storage-user-row" className="hover:bg-sunken/60">
                    <td className="max-w-[18rem] px-3 py-2"><a className="block truncate font-medium text-accent hover:underline" title={u.email} {...link(`/admin/users?user=${u.id}`)}>{u.email}</a></td>
                    <td className="px-3 py-2"><StateBadge state={u.state} /></td>
                    <td className="whitespace-nowrap px-3 py-2 tabular-nums">{bytes(u.used_bytes)} <span className="text-xs text-faint">· {int(u.dataset_count)} dataset{u.dataset_count === 1 ? '' : 's'}</span></td>
                    <td className="whitespace-nowrap px-3 py-2 tabular-nums">{mbLabel(u.effective_quota_bytes)} <span className="text-2xs text-faint">{u.quota_source === 'individual' ? 'individual' : u.quota_source === 'default' ? 'default' : ''}</span></td>
                    <td className="px-3 py-2"><Meter pct={u.percent_used} atLimit={u.at_limit} label={`${u.email} storage used`} /></td>
                    <td className="px-3 py-2 text-right"><button className="btn" onClick={() => setEdit(u)} aria-label={`Change quota for ${u.email}`}>Change quota</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-muted" data-testid="storage-users-count">Showing {offset + 1}–{Math.min(offset + PAGE, total)} of {int(total)} · {bytes(q.data!.total_used_bytes)} used</span>
            <div className="flex gap-2">
              <button className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button>
              <button className="btn" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>Next</button>
            </div>
          </div>
        </>
      )}
      {edit && <QuotaDialog u={edit} onClose={() => setEdit(null)} onSaved={(m) => { setEdit(null); onNotice(m) }} />}
    </div>
  )
}

/* ------------------------------------------------------------------------------------------------ per-dataset table */
function DatasetsTable() {
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [sort, setSort] = useState('size_desc')
  const [offset, setOffset] = useState(0)
  const term = useDebounced(search.trim())
  const qs = new URLSearchParams({ limit: String(PAGE), offset: String(offset), sort })
  if (term) qs.set('search', term)
  if (status) qs.set('status', status)
  const q = useQuery<J>({ queryKey: ['admin', 'datasets', 'storage', qs.toString()], queryFn: () => request(`/admin/datasets?${qs}`), retry: false, placeholderData: (p: J | undefined) => p })
  const reset = (f: () => void) => { f(); setOffset(0) }
  const total: number = q.data?.total ?? 0
  const sum: number = q.data?.total_bytes ?? 0
  return (
    <div>
      <p className="mb-3 text-xs text-muted">File names, owners and sizes only. Contents and analysis results are never shown.</p>
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <label className="min-w-[14rem] flex-1 text-xs text-muted">Search<input type="search" className="input mt-1 block" placeholder="File name or owner email" value={search} onChange={(e) => reset(() => setSearch(e.target.value))} /></label>
        <label className="text-xs text-muted">Status<select className="input mt-1 block" value={status} onChange={(e) => reset(() => setStatus(e.target.value))}><option value="">All statuses</option><option value="ready">Ready</option><option value="analyzing">Analyzing</option><option value="failed">Failed</option><option value="interrupted">Interrupted</option></select></label>
        <label className="text-xs text-muted">Sort<select className="input mt-1 block" value={sort} onChange={(e) => reset(() => setSort(e.target.value))}><option value="size_desc">Largest first</option><option value="created_desc">Newest first</option><option value="created_asc">Oldest first</option><option value="name_asc">File name A–Z</option><option value="owner_asc">Owner A–Z</option></select></label>
      </div>
      {q.isLoading ? <Spinner label="Loading datasets" /> : q.error ? <ErrorNote error={q.error as Error} /> : total === 0 ? (
        <p className="rounded-md border border-dashed border-strong px-6 py-10 text-center text-sm text-muted" data-testid="storage-datasets-empty">No datasets match these filters.</p>
      ) : (
        <>
          <div className="overflow-x-auto rounded-md border border-line bg-surface">
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead className="border-b border-line text-xs text-muted"><tr>{['File', 'Owner', 'Size', 'Share of this list', 'Uploaded'].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-line">
                {q.data!.items.map((d: J) => (
                  <tr key={d.id} data-testid="storage-dataset-row" className="hover:bg-sunken/60">
                    <td className="max-w-[16rem] px-3 py-2"><a className="block truncate font-medium text-accent hover:underline" {...link(`/admin/datasets?dataset=${d.id}`)}>{d.name}</a></td>
                    <td className="max-w-[14rem] truncate px-3 py-2 text-muted" title={d.owner.email}>{d.owner.email}</td>
                    <td className="whitespace-nowrap px-3 py-2 tabular-nums">{bytes(d.size_bytes)}</td>
                    <td className="px-3 py-2"><Meter pct={sum ? Math.round((d.size_bytes / sum) * 1000) / 10 : 0} atLimit={false} label={`${d.name} share of the listed storage`} /></td>
                    <td className="whitespace-nowrap px-3 py-2 text-muted">{new Date(d.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-muted" data-testid="storage-datasets-count">Showing {offset + 1}–{Math.min(offset + PAGE, total)} of {int(total)} · {bytes(sum)} total</span>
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

/* ------------------------------------------------------------------------------------------------ page */
export default function Storage() {
  const [tab, setTab] = useState<'users' | 'datasets'>('users')
  const [notice, setNotice] = useState<string | null>(null)
  const q = useQuery<J>({ queryKey: ['admin', 'storage-overview'], queryFn: () => request('/admin/storage/overview'), retry: false, refetchInterval: 60_000 })
  if (q.isLoading) return <Spinner label="Loading storage" />
  if (q.error || !q.data) return <ErrorNote error={q.error as Error} />
  const o = q.data, u = o.usage, qu = o.quotas
  return (
    <div>
      <PageHeader title="Storage" description="How much space users are using, the limits that apply to them, and where it goes." />
      {notice && <p role="status" className="mb-3 rounded-md border border-accent/40 bg-accent-soft px-3 py-2 text-sm" data-testid="notice">{notice}</p>}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Tile label="Total storage used" value={bytes(u.used_bytes)} note={`${int(u.dataset_count)} dataset${u.dataset_count === 1 ? '' : 's'}`} />
        <Tile label="Users storing data" value={`${int(u.users_consuming)} of ${int(u.users_total)}`} note="registered accounts" />
        <Tile label="Average per user" value={bytes(u.average_per_consuming_user_bytes)} note={`among users storing data · ${bytes(u.average_per_user_bytes)} across all users`} />
        <Tile label="At or near their limit" value={`${int(qu.users_at_limit)} / ${int(qu.users_near_limit)}`} note="at limit / above 80%" tone={qu.users_at_limit ? 'warn' : undefined} />
      </div>
      <p className="mt-2 text-xs text-faint" data-testid="basis">{o.basis}</p>
      <div className="mt-4"><Growth data={o.growth} /></div>
      <div className="mt-4"><Limits o={o} onNotice={setNotice} /></div>

      <div className="mt-6 flex gap-1 border-b border-line" role="tablist" aria-label="Storage detail">
        {([['users', 'By user'], ['datasets', 'By dataset']] as const).map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)} className={clsx('-mb-px border-b-2 px-3 py-2 text-sm', tab === k ? 'border-accent font-medium text-accent' : 'border-transparent text-muted hover:text-ink')}>{l}</button>
        ))}
      </div>
      <div className="mt-4">{tab === 'users' ? <UsersTable onNotice={setNotice} /> : <DatasetsTable />}</div>
    </div>
  )
}
