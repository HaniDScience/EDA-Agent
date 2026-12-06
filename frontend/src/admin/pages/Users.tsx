import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { ArrowLeft } from 'lucide-react'
import { useEffect, useState } from 'react'
import ConfirmDialog from '@/components/ConfirmDialog'
import { ErrorNote, PageHeader, Spinner } from '@/components/ui'
import { ApiError, J, request } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { bytes, int } from '@/lib/format'
import { adminNavigate } from '../nav'

const PAGE = 25
const STATUS_OPTIONS: [string, string][] = [['', 'All statuses'], ['active', 'Active'], ['suspended', 'Suspended'], ['pending_deletion', 'Pending deletion']]
const SORTS: [string, string][] = [['created_desc', 'Newest first'], ['created_asc', 'Oldest first'], ['email_asc', 'Email A–Z'], ['last_seen_desc', 'Recently active'], ['storage_desc', 'Most storage'], ['datasets_desc', 'Most datasets']]

const date = (v?: string | null, time = false) => (v ? new Date(v).toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric', ...(time ? { hour: 'numeric', minute: '2-digit' } : {}) }) : null)
const ago = (v?: string | null) => {
  if (!v) return null
  const s = Math.max(0, (Date.now() - new Date(v).getTime()) / 1000)
  return s < 90 ? 'just now' : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 129600 ? `${Math.round(s / 3600)} h ago` : date(v)
}

export function StateBadge({ state }: { state: string }) {
  const map: Record<string, [string, string]> = {
    active: ['Active', 'text-accent border-accent/40 bg-accent-soft'], suspended: ['Suspended', 'text-sev-medium border-sev-medium/40 bg-sev-medium/10'],
    pending_deletion: ['Pending deletion', 'text-sev-high border-sev-high/40 bg-sev-high/10'],
  }
  const [label, cls] = map[state] ?? [state, '']
  return <span className={clsx('inline-flex whitespace-nowrap rounded border px-1.5 py-px text-2xs font-medium', cls)}>{label}</span>
}
const RoleBadge = ({ role }: { role: string }) => <span className="rounded bg-sunken px-1.5 py-px text-2xs text-muted">{role === 'admin' ? 'Administrator' : 'Client'}</span>

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value)
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t) }, [value, ms])
  return v
}

/* ------------------------------------------------------------------------------------------------ list */
function UserList({ onOpen }: { onOpen: (id: string) => void }) {
  const [search, setSearch] = useState('')
  const [role, setRole] = useState('')
  const [status, setStatus] = useState('')
  const [sort, setSort] = useState('created_desc')
  const [offset, setOffset] = useState(0)
  const term = useDebounced(search.trim())
  const qs = new URLSearchParams({ limit: String(PAGE), offset: String(offset), sort })
  if (term) qs.set('search', term)
  if (role) qs.set('role', role)
  if (status) qs.set('status', status)
  const q = useQuery<J>({ queryKey: ['admin', 'users', qs.toString()], queryFn: () => request(`/admin/users?${qs}`), retry: false, placeholderData: (p: J | undefined) => p })
  const reset = (f: () => void) => { f(); setOffset(0) }
  const total: number = q.data?.total ?? 0
  return (
    <div>
      <PageHeader title="Users" description="Everyone registered on the platform. Open a user to see details or manage the account." />
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <label className="min-w-[14rem] flex-1 text-xs text-muted">Search<input type="search" className="input mt-1 block" placeholder="Email or name" value={search} onChange={(e) => reset(() => setSearch(e.target.value))} /></label>
        <label className="text-xs text-muted">Role<select className="input mt-1 block" value={role} onChange={(e) => reset(() => setRole(e.target.value))}><option value="">All roles</option><option value="admin">Administrator</option><option value="client">Client</option></select></label>
        <label className="text-xs text-muted">Status<select className="input mt-1 block" value={status} onChange={(e) => reset(() => setStatus(e.target.value))}>{STATUS_OPTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <label className="text-xs text-muted">Sort<select className="input mt-1 block" value={sort} onChange={(e) => reset(() => setSort(e.target.value))}>{SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      </div>
      {q.isLoading ? <Spinner label="Loading users" /> : q.error ? <ErrorNote error={q.error as Error} /> : total === 0 ? (
        <p className="rounded-md border border-dashed border-strong px-6 py-10 text-center text-sm text-muted" data-testid="users-empty">{term || role || status ? 'No users match these filters.' : 'No users yet.'}</p>
      ) : (
        <>
          <div className="overflow-x-auto rounded-md border border-line bg-surface">
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead className="border-b border-line text-xs text-muted"><tr>{['User', 'Role', 'Status', 'Registered', 'Last active', 'Datasets', 'Storage'].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-line">
                {q.data!.items.map((u: J) => (
                  <tr key={u.id} data-testid="user-row" className="hover:bg-sunken/60">
                    <td className="max-w-[18rem] px-3 py-2">
                      <button className="block w-full truncate text-left" onClick={() => onOpen(u.id)} aria-label={`Open ${u.email}`}>
                        <span className="block truncate font-medium text-accent hover:underline">{u.email}</span>
                        {u.full_name && <span className="block truncate text-xs text-muted">{u.full_name}</span>}
                      </button>
                    </td>
                    <td className="px-3 py-2"><RoleBadge role={u.role} /></td>
                    <td className="px-3 py-2"><StateBadge state={u.state} /></td>
                    <td className="whitespace-nowrap px-3 py-2 text-muted">{date(u.created_at)}</td>
                    <td className="whitespace-nowrap px-3 py-2 text-muted">{ago(u.last_seen_at) ?? 'Never'}</td>
                    <td className="px-3 py-2 tabular-nums">{int(u.dataset_count)}</td>
                    <td className="whitespace-nowrap px-3 py-2 tabular-nums">{bytes(u.storage_bytes)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-3 flex items-center justify-between gap-2">
            <span className="text-xs text-muted" data-testid="users-count">Showing {offset + 1}–{Math.min(offset + PAGE, total)} of {int(total)}</span>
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
type Action = 'suspend' | 'reactivate' | 'delete' | 'cancel-deletion' | 'role' | null

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="min-w-0"><dt className="text-xs text-muted">{label}</dt><dd className="mt-0.5 break-words text-sm">{children}</dd></div>
}

function UserDetail({ id, onBack }: { id: string; onBack: () => void }) {
  const { user: me } = useAuth()
  const qc = useQueryClient()
  const [action, setAction] = useState<Action>(null)
  const [reason, setReason] = useState('')
  const [typed, setTyped] = useState('')
  const [notice, setNotice] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const q = useQuery<J>({ queryKey: ['admin', 'user', id], queryFn: () => request(`/admin/users/${id}`), retry: false })
  const history = useQuery<J>({ queryKey: ['admin', 'audit', 'user', id], queryFn: () => request(`/admin/audit?target_type=user&target_id=${id}&limit=10`), retry: false })
  const close = () => { setAction(null); setReason(''); setTyped(''); setErr(null) }

  const run = useMutation({
    mutationFn: async (a: Exclude<Action, null>) => {
      if (a === 'suspend') return request(`/admin/users/${id}/suspend`, { reason: reason.trim() || null })
      if (a === 'reactivate') return request(`/admin/users/${id}/reactivate`, {})
      if (a === 'delete') return request(`/admin/users/${id}/delete`, { confirm_email: typed })
      if (a === 'cancel-deletion') return request(`/admin/users/${id}/cancel-deletion`, {})
      return request(`/admin/users/${id}/role`, { role: 'client' })
    },
    onSuccess: (data: J, a) => {
      qc.setQueryData(['admin', 'user', id], data)
      void qc.invalidateQueries({ queryKey: ['admin', 'users'] }); void qc.invalidateQueries({ queryKey: ['admin', 'audit'] }); void qc.invalidateQueries({ queryKey: ['admin', 'overview'] })
      setNotice({ suspend: 'Account suspended. Access ended immediately.', reactivate: 'Account reactivated.', delete: 'Deletion scheduled. Access ended immediately.', 'cancel-deletion': 'Deletion cancelled and the account restored.', role: 'Administrator access removed.' }[a])
      close()
    },
    onError: (e: unknown) => setErr(e instanceof ApiError ? [e.title, e.detail].filter(Boolean).join(' – ') : 'Something went wrong.'),
  })

  if (q.isLoading) return <Spinner label="Loading user" />
  if (q.error || !q.data) return <div><button className="btn mb-3" onClick={onBack}><ArrowLeft size={14} />Users</button><ErrorNote error={q.error as Error} /></div>
  const u = q.data
  const isSelf = u.id === me?.id
  const left = u.deletion_scheduled_for ? Math.max(0, Math.ceil((new Date(u.deletion_scheduled_for).getTime() - Date.now()) / 86400000)) : null
  const emailOk = typed.trim().toLowerCase() === String(u.email).toLowerCase()

  return (
    <div>
      <button className="btn mb-3" onClick={onBack}><ArrowLeft size={14} />Users</button>
      <PageHeader title={u.full_name || u.email} description={<span className="flex flex-wrap items-center gap-2"><span>{u.email}</span><RoleBadge role={u.role} /><StateBadge state={u.state} /></span>} />
      {notice && <p role="status" className="mb-3 rounded-md border border-accent/40 bg-accent-soft px-3 py-2 text-sm" data-testid="notice">{notice}</p>}
      {u.state === 'pending_deletion' && (
        <p role="note" className="mb-3 rounded-md border border-sev-high/40 bg-sev-high/10 px-3 py-2 text-sm" data-testid="deletion-banner">
          Scheduled for permanent deletion on <strong>{date(u.deletion_scheduled_for)}</strong>{left !== null && ` (${left} day${left === 1 ? '' : 's'} left)`}. Access is already blocked; cancel to restore the account.
        </p>
      )}

      <dl className="grid grid-cols-2 gap-x-6 gap-y-4 rounded-md border border-line bg-surface p-4 lg:grid-cols-4" data-testid="user-fields">
        <Field label="Registered">{date(u.created_at, true)}</Field>
        <Field label="Last active">{u.last_seen_at ? <>{ago(u.last_seen_at)} <span className="text-xs text-faint">({date(u.last_seen_at, true)})</span></> : 'Never seen'}</Field>
        <Field label="Last upload or analysis">{u.last_meaningful_at ? date(u.last_meaningful_at, true) : 'None yet'}</Field>
        <Field label="Datasets owned">{int(u.dataset_count)}</Field>
        <Field label="Storage used">{bytes(u.storage_bytes)}</Field>
        <Field label="Shared with them">{int(u.shared_with_me)}</Field>
        <Field label="Storage quota">{u.storage_quota_bytes === null ? 'Platform default' : bytes(u.storage_quota_bytes)}</Field>
        {u.suspended_at && <Field label="Suspended since">{date(u.suspended_at, true)}{u.suspended_reason ? ` – ${u.suspended_reason}` : ''}</Field>}
      </dl>
      <p className="mt-2 text-xs text-faint">Only counts and sizes are shown here. {u.dataset_count > 0 && <a className="text-accent hover:underline" href={`/admin/datasets?owner=${u.id}`} onClick={(e) => { e.preventDefault(); adminNavigate(`/admin/datasets?owner=${u.id}`) }}>View their datasets (metadata only)</a>}</p>

      <section aria-label="Account actions" className="mt-5">
        <h2 className="text-sm font-semibold">Account actions</h2>
        {isSelf ? <p className="mt-2 text-sm text-muted" data-testid="self-note">This is your own account. You can’t suspend, delete or demote it.</p> : (
          <div className="mt-2 flex flex-wrap gap-2">
            {u.state === 'active' && <button className="btn" onClick={() => setAction('suspend')}>Suspend…</button>}
            {u.state === 'suspended' && <button className="btn" onClick={() => setAction('reactivate')}>Reactivate…</button>}
            {u.state === 'pending_deletion' && <button className="btn" onClick={() => setAction('cancel-deletion')}>Cancel deletion…</button>}
            {u.role === 'admin' && <button className="btn" onClick={() => setAction('role')}>Remove administrator access…</button>}
            {u.state !== 'pending_deletion' && <button className="btn text-sev-high" onClick={() => setAction('delete')}>Delete account…</button>}
          </div>
        )}
      </section>

      <section aria-label="Administrative history" className="mt-6">
        <h2 className="text-sm font-semibold">Administrative history</h2>
        {history.isLoading ? <Spinner label="Loading history" /> : !history.data?.items.length ? <p className="mt-2 text-sm text-muted">No administrative actions on this account yet.</p> : (
          <ul className="mt-2 divide-y divide-line rounded-md border border-line bg-surface" data-testid="user-history">
            {history.data.items.map((r: J) => (
              <li key={r.id} className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-2 text-sm"><span><span className="font-medium">{r.action}</span> <span className="text-muted">by {r.actor.email ?? 'system'}{r.details.reason ? ` – “${r.details.reason}”` : ''}</span></span><time className="text-xs text-faint" dateTime={r.at}>{date(r.at, true)}</time></li>
            ))}
          </ul>
        )}
      </section>

      {action === 'suspend' && (
        <ConfirmDialog title={`Suspend ${u.email}?`} confirmLabel="Suspend account" busyLabel="Suspending…" danger={false} busy={run.isPending} error={err} onCancel={close} onConfirm={() => run.mutate('suspend')}>
          <p>They are signed out of the app at once and cannot use it until you reactivate the account. Their data is kept.</p>
          <label className="mt-3 block text-xs text-muted">Reason (optional, recorded in the audit log)<textarea className="input mt-1 block h-20" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        </ConfirmDialog>
      )}
      {action === 'reactivate' && <ConfirmDialog title={`Reactivate ${u.email}?`} confirmLabel="Reactivate" busyLabel="Reactivating…" danger={false} busy={run.isPending} error={err} onCancel={close} onConfirm={() => run.mutate('reactivate')}><p>They will be able to sign in and use their data again.</p></ConfirmDialog>}
      {action === 'cancel-deletion' && <ConfirmDialog title={`Cancel the deletion of ${u.email}?`} confirmLabel="Cancel deletion" busyLabel="Restoring…" danger={false} busy={run.isPending} error={err} onCancel={close} onConfirm={() => run.mutate('cancel-deletion')}><p>The account and all its data are restored and access is re-enabled.</p></ConfirmDialog>}
      {action === 'role' && <ConfirmDialog title={`Remove administrator access from ${u.email}?`} confirmLabel="Make client" busyLabel="Saving…" busy={run.isPending} error={err} onCancel={close} onConfirm={() => run.mutate('role')}><p>This account becomes a regular client. Administrator access can only be granted again from the command line, and only to the designated super admin.</p></ConfirmDialog>}
      {action === 'delete' && (
        <ConfirmDialog title={`Delete ${u.email}?`} confirmLabel="Delete account" busyLabel="Scheduling…" busy={run.isPending} confirmDisabled={!emailOk} error={err} onCancel={close} onConfirm={() => run.mutate('delete')}>
          <p>Access ends <strong>immediately</strong>. After a <strong>30-day grace period</strong> the account and its {int(u.dataset_count)} dataset{u.dataset_count === 1 ? '' : 's'} ({bytes(u.storage_bytes)}) are permanently deleted. Until then you can cancel the deletion.</p>
          <label className="mt-3 block text-xs text-muted">Type <strong className="text-ink">{u.email}</strong> to confirm<input className="input mt-1 block" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} /></label>
        </ConfirmDialog>
      )}
    </div>
  )
}

export default function Users() {
  const [id, setId] = useState<string | null>(() => new URLSearchParams(window.location.search).get('user'))
  const open = (v: string | null) => { setId(v); window.history.replaceState({}, '', v ? `/admin/users?user=${v}` : '/admin/users') }
  return id ? <UserDetail id={id} onBack={() => open(null)} /> : <UserList onOpen={open} />
}
