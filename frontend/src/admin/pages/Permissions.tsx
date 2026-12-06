import { useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { Check, CircleSlash, Minus, TriangleAlert } from 'lucide-react'
import { Fragment, useState } from 'react'
import { ErrorNote, PageHeader, Segmented, Spinner } from '@/components/ui'
import { J, request } from '@/lib/api'

type Scope = 'all' | 'platform' | 'dataset'
type State = 'yes' | 'no' | 'conditional' | 'na'

// literal class names (Tailwind only emits classes it can see in the source)
const VERDICT: Record<State, { text: string; cls: string; Icon: typeof Check }> = {
  yes: { text: 'Allowed', cls: 'text-accent', Icon: Check },
  no: { text: 'Denied', cls: 'text-sev-high', Icon: CircleSlash },
  conditional: { text: 'Conditional', cls: 'text-sev-medium', Icon: TriangleAlert },
  na: { text: 'Not applicable', cls: 'text-faint', Icon: Minus },
}
const STATUS: Record<string, { text: string; cls: string; hint: string }> = {
  enforced: { text: 'Enforced', cls: 'border-accent/40 bg-accent-soft text-accent', hint: 'Enforced by the backend on every request.' },
  conditional: { text: 'Conditional', cls: 'border-sev-medium/40 bg-sev-medium/10 text-sev-medium', hint: 'Allowed only while a switch or limit permits it.' },
  external: { text: 'Database only', cls: 'border-sev-info/40 bg-sev-info/10 text-sev-info', hint: 'Enforced only by database rules; the app does not offer it yet.' },
  unavailable: { text: 'Unavailable', cls: 'border-line bg-sunken text-muted', hint: 'Deliberately not possible through the app.' },
}
const SCOPE_LABEL: Record<string, string> = { platform: 'Global', dataset: 'Per dataset', public: 'Public', none: 'None' }
const LAYER: Record<string, string> = { backend: 'Backend', database: 'Database rules', cli: 'Command line', none: 'Nowhere' }

export default function Permissions() {
  const q = useQuery({ queryKey: ['admin', 'permissions'], queryFn: () => request<J>('/admin/permissions'), staleTime: 60_000 })
  const [scope, setScope] = useState<Scope>('all')
  if (q.isLoading) return <Spinner label="Loading permissions" />
  if (q.error || !q.data) return <ErrorNote error={q.error} />
  const m = q.data
  const roles: J[] = m.roles
  const caps: J[] = m.capabilities.filter((c: J) => scope === 'all' || (scope === 'platform' ? ['platform', 'public'].includes(c.scope) : c.scope === 'dataset'))
  const groups: string[] = [...new Set<string>(caps.map((c) => c.group))]
  const db = m.database

  return (
    <div data-testid="permissions-page">
      <PageHeader title="Roles & permissions" description="A read-only view of who may do what. Nothing here can be edited: permissions change only through code and database migrations." />

      <p className="mb-4 rounded-md border border-line bg-surface px-4 py-3 text-sm text-muted" data-testid="perm-derivation">
        Built from the running server: each row's requirement is read from the access check on its real routes ({m.derived_from.routes} routes), conditions from the switches those routes consult, and database rules from the live database
        catalogs. Generated {new Date(m.generated_at).toLocaleString()}.
        {m.uncatalogued_routes.length > 0 && <strong className="ml-1 text-sev-high" data-testid="perm-uncatalogued">Routes missing from this matrix: {m.uncatalogued_routes.join(', ')}</strong>}
      </p>

      <section aria-label="Roles" className="mb-6">
        <h2 className="mb-2 text-sm font-semibold">The roles</h2>
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {roles.filter((r) => r.key !== 'anonymous').map((r) => (
            <div key={r.key} className="rounded-md border border-line bg-surface px-4 py-3" data-testid={`role-${r.key}`}>
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-medium">{r.label}</span>
                <span className={clsx('rounded border px-1.5 py-0.5 text-2xs', r.scope === 'platform' ? 'border-accent/40 bg-accent-soft text-accent' : 'border-sev-info/40 bg-sev-info/10 text-sev-info')}>{r.scope === 'platform' ? 'Global (platform)' : 'One dataset only'}</span>
              </div>
              <p className="mt-1 text-xs leading-relaxed text-muted">{r.description}</p>
            </div>
          ))}
        </div>
      </section>

      <section aria-label="Permission matrix" className="mb-8">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">Permission matrix</h2>
          <Segmented<Scope> label="Scope" value={scope} onChange={setScope} options={[{ value: 'all', label: 'All' }, { value: 'platform', label: 'Global' }, { value: 'dataset', label: 'Per dataset' }]} />
        </div>
        <ul className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted" aria-label="Legend">
          {(Object.keys(VERDICT) as State[]).map((k) => { const V = VERDICT[k]; return <li key={k} className="inline-flex items-center gap-1"><V.Icon size={12} className={V.cls} aria-hidden />{V.text}{k === 'na' && ' (role does not apply here)'}</li> })}
        </ul>
        <div className="overflow-x-auto rounded-md border border-line bg-surface" tabIndex={0} aria-label="Permission matrix table, scrolls sideways on small screens">
          <table className="w-full min-w-[980px] border-collapse text-left text-sm" data-testid="perm-table">
            <thead className="bg-sunken text-xs text-muted">
              <tr>
                <th scope="col" className="sticky left-0 z-10 min-w-[320px] bg-sunken px-3 py-2 font-medium">Permission</th>
                {roles.map((r) => (
                  <th key={r.key} scope="col" className="px-2 py-2 text-center font-medium" data-testid={`col-${r.key}`}>
                    <div>{r.short}</div>
                    <div className="text-2xs font-normal text-faint">{r.scope === 'platform' ? 'global' : r.scope === 'dataset' ? 'this dataset' : 'visitor'}</div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {groups.map((g) => (
                <Fragment key={g}>
                  <tr><th scope="rowgroup" colSpan={roles.length + 1} className="bg-sunken/60 px-3 py-1.5 text-left text-xs font-semibold uppercase tracking-wide text-muted">{g}</th></tr>
                  {caps.filter((c) => c.group === g).map((c) => {
                    const st = STATUS[c.status]
                    return (
                      <tr key={c.key} className="border-t border-line align-top" data-testid={`cap-${c.key}`} data-status={c.status} data-scope={c.scope}>
                        <th scope="row" className="sticky left-0 bg-surface px-3 py-2.5 text-left font-normal">
                          <div className="font-medium">{c.label}</div>
                          <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-2xs">
                            <span className="text-muted">{c.resource} · {c.action}</span>
                            <span className="rounded border border-line px-1 py-0.5 text-muted" data-testid="scope-badge">{SCOPE_LABEL[c.scope]}</span>
                            <span className={clsx('rounded border px-1 py-0.5', st.cls)} title={st.hint} data-testid="status-badge">{st.text}</span>
                            <span className="text-faint">{LAYER[c.layer]}</span>
                          </div>
                          {c.min_dataset_role && <div className="mt-1 text-xs text-muted">Needs dataset role: <strong>{c.min_dataset_role}</strong> or higher</div>}
                          {c.conditions.length > 0 && <div className="mt-1 text-xs text-sev-medium" data-testid="conditions">Conditional on: {c.conditions.map((x: J) => x.label).join('; ')}</div>}
                          {c.notes && <p className="mt-1 text-xs leading-relaxed text-muted">{c.notes}</p>}
                          {c.db_evidence.length > 0 && (
                            <div className="mt-1 text-xs text-muted" data-testid="db-evidence">
                              {c.db_evidence.map((e: J) => <span key={e.policy} className="mr-2">Rule <code>{e.policy}</code>: {e.present === undefined ? 'live check unavailable' : e.present ? 'present in the database' : <strong className="text-sev-high">MISSING in the database</strong>}</span>)}
                            </div>
                          )}
                          {c.routes.length > 0 && (
                            <details className="mt-1 text-xs text-muted"><summary className="cursor-pointer">Endpoints ({c.routes.length})</summary>
                              <ul className="mt-1 space-y-0.5">{c.routes.map((r: J) => <li key={r.method + r.path}><code>{r.method} {r.path}</code> – {r.requires.kind === 'dataset' ? `dataset ${r.requires.need}` : r.requires.kind.replace('_', ' ')}</li>)}</ul>
                            </details>
                          )}
                        </th>
                        {roles.map((r) => {
                          const w = c.who[r.key] as J; const V = VERDICT[w.state as State]
                          return (
                            <td key={r.key} className="px-2 py-2.5 text-center" data-testid={`cell-${c.key}-${r.key}`} data-state={w.state}>
                              <span className={clsx('inline-flex items-center gap-1 text-xs', V.cls)} title={w.why}><V.Icon size={13} aria-hidden /><span>{V.text}</span></span>
                            </td>
                          )
                        })}
                      </tr>
                    )
                  })}
                </Fragment>
              ))}
              {caps.length === 0 && <tr><td colSpan={roles.length + 1} className="px-3 py-6 text-center text-muted">Nothing in this scope.</td></tr>}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-xs text-muted">Dataset roles are checked against one dataset at a time. A platform role (even Super Admin) never counts as a dataset role. Hover a verdict for the reason.</p>
      </section>

      <section aria-label="Conditions on every account" className="mb-8">
        <h2 className="mb-2 text-sm font-semibold">Conditions that apply to every signed-in request</h2>
        <div className="grid gap-3 md:grid-cols-2">
          {m.account_conditions.map((c: J) => (
            <div key={c.key} className="rounded-md border border-line bg-surface px-4 py-3" data-testid={`cond-${c.key}`}>
              <div className="text-sm font-medium">{c.label}</div>
              <p className="mt-1 text-xs leading-relaxed text-muted">{c.effect}</p>
              <p className="mt-1 text-2xs text-faint">Enforced by: {c.enforced_by.join(', ')}{c.setting ? ` · setting: ${c.setting}` : ''}</p>
            </div>
          ))}
        </div>
      </section>

      <section aria-label="Restrictions" className="mb-8">
        <h2 className="mb-2 text-sm font-semibold">Restrictions explained</h2>
        <div className="space-y-3">
          {m.restrictions.map((r: J) => (
            <div key={r.key} className="rounded-md border border-line bg-surface px-4 py-3" data-testid={`restriction-${r.key}`}>
              <div className="text-sm font-medium">{r.title}</div>
              <p className="mt-1 text-sm leading-relaxed text-muted">{r.text}</p>
              <p className="mt-1 text-2xs text-faint">Enforced by: {r.enforced_by.join(', ')}</p>
            </div>
          ))}
        </div>
      </section>

      <section aria-label="Live account check" className="mb-8" data-testid="admins-census">
        <h2 className="mb-2 text-sm font-semibold">Administrator accounts right now</h2>
        {!m.admins.available ? <p className="text-sm text-muted">Could not be read from the database ({m.admins.error}).</p> : (
          <div className="rounded-md border border-line bg-surface px-4 py-3 text-sm">
            <p>{m.admins.admin_accounts} account{m.admins.admin_accounts === 1 ? '' : 's'} hold role “admin”. {!m.super_admin_configured && <strong className="text-sev-high">SUPER_ADMIN_EMAIL is not set, so the admin panel is closed to everyone.</strong>}</p>
            {m.admins.other_admins.length > 0
              ? <div className="mt-2 text-sev-medium" role="alert"><strong>Unexpected: </strong>{m.admins.other_admins.map((o: J) => o.email).join(', ')} {m.admins.other_admins.length === 1 ? 'is' : 'are'} not the pinned account. They get no admin access (the panel answers 404), but the role should be removed (demote it from Users, or set it back to client).</div>
              : <p className="mt-1 text-muted">All of them are the pinned Super Admin.</p>}
          </div>
        )}
      </section>

      <section aria-label="Database rules" className="mb-8" data-testid="db-section">
        <h2 className="mb-2 text-sm font-semibold">Database rules (live)</h2>
        {!db.available ? (
          <p className="rounded-md border border-line bg-surface px-4 py-3 text-sm text-muted" data-testid="db-unavailable">The database rules could not be read ({db.error}). Apply migration 0011 and check the service key. No results are shown rather than guessed ones.</p>
        ) : (
          <ul className="divide-y divide-line rounded-md border border-line bg-surface">
            {db.checks.map((c: J) => (
              <li key={c.key} className="flex flex-wrap items-start gap-x-3 gap-y-1 px-4 py-2.5 text-sm" data-testid={`dbcheck-${c.key}`} data-status={c.status}>
                <span className={clsx('inline-flex min-w-[64px] items-center gap-1 font-medium', c.status === 'pass' ? 'text-accent' : 'text-sev-high')}>{c.status === 'pass' ? <Check size={14} aria-hidden /> : <TriangleAlert size={14} aria-hidden />}{c.status === 'pass' ? 'Matches' : 'MISMATCH'}</span>
                <span className="min-w-0 flex-1">{c.label}<span className="block text-xs text-muted">Observed: {c.observed}</span></span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-label="Enforced outside the backend" className="mb-8">
        <h2 className="mb-2 text-sm font-semibold">Enforced by external services (cannot be verified from here)</h2>
        <div className="grid gap-3 md:grid-cols-3">
          {m.external.map((x: J) => (
            <div key={x.key} className="rounded-md border border-line bg-surface px-4 py-3" data-testid={`external-${x.key}`}>
              <div className="text-sm font-medium">{x.title}</div>
              <p className="mt-1 text-xs leading-relaxed text-muted">{x.text}</p>
              <p className="mt-1 text-2xs text-faint">How to verify: {x.verify}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}
