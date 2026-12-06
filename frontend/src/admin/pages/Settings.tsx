import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { useEffect, useState } from 'react'
import ConfirmDialog from '@/components/ConfirmDialog'
import { ErrorNote, PageHeader, Spinner } from '@/components/ui'
import { ApiError, J, request } from '@/lib/api'
import { int } from '@/lib/format'

const GROUPS = ['Access', 'Availability', 'Features', 'Limits', 'Accounts']
const BOOLEAN = new Set(['registration_enabled', 'google_auth_enabled', 'maintenance_mode', 'ai_analyst_enabled', 'report_export_enabled', 'demo_enabled'])
const NUMBER_UNIT: Record<string, string> = { max_upload_mb: 'MB', default_storage_quota_mb: 'MB (0 = no limit)', account_deletion_grace_days: 'days', online_timeout_seconds: 'seconds' }
const date = (v?: string | null) => (v ? new Date(v).toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' }) : '—')
const errText = (e: unknown) => (e instanceof ApiError ? [e.title, e.detail, e.hint].filter(Boolean).join(' – ') : 'Something went wrong.')
const show = (k: string, v: unknown) => (BOOLEAN.has(k) ? (v ? 'On' : 'Off') : k === 'maintenance_message' ? `“${String(v)}”` : k === 'default_storage_quota_mb' && v === 0 ? 'No limit' : `${typeof v === 'number' ? int(v) : String(v)}${k in NUMBER_UNIT ? ` ${NUMBER_UNIT[k].split(' ')[0]}` : ''}`)

/** Settings where turning the switch the "wrong" way affects people straight away, so the confirmation says so. */
const RISK: Record<string, (v: unknown) => string | null> = {
  maintenance_mode: (v) => (v ? 'Everyone except you will be locked out until you turn this off.' : null),
  registration_enabled: (v) => (!v ? 'Nobody new can create an account.' : null),
  google_auth_enabled: (v) => (!v ? 'Google sign-in stops working for everyone except you, including existing users.' : null),
  ai_analyst_enabled: (v) => (!v ? 'The AI Analyst stops answering questions.' : null),
  report_export_enabled: (v) => (!v ? 'Nobody can download or preview reports.' : null),
  demo_enabled: (v) => (!v ? 'The public demo disappears for visitors.' : null),
  account_deletion_grace_days: () => 'Only deletions scheduled from now on use the new period.',
}

function Switch({ on, onChange, label }: { on: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} onClick={() => onChange(!on)}
      className={clsx('relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors', on ? 'border-accent bg-accent' : 'border-strong bg-sunken')}>
      <span className={clsx('inline-block h-4 w-4 rounded-full bg-white shadow transition-transform', on ? 'translate-x-6' : 'translate-x-1')} />
    </button>
  )
}

export default function Settings() {
  const qc = useQueryClient()
  const q = useQuery<J>({ queryKey: ['admin', 'settings'], queryFn: () => request('/admin/settings'), retry: false })
  const [draft, setDraft] = useState<Record<string, any> | null>(null)
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  useEffect(() => { if (q.data && draft === null) setDraft({ ...q.data.values }) }, [q.data, draft])

  const save = useMutation({
    mutationFn: (changes: Record<string, unknown>) => request('/admin/settings', { ...changes, reason: reason.trim() || null }, { method: 'PATCH' }),
    onSuccess: (r: J) => {
      qc.setQueryData(['admin', 'settings'], r)
      void qc.invalidateQueries({ queryKey: ['admin'] }); void qc.invalidateQueries({ queryKey: ['config'] })
      setDraft({ ...r.values }); setAsking(false); setReason(''); setErr(null)
      setNotice(r.changed.length ? `Saved. ${r.changed.length} setting${r.changed.length === 1 ? '' : 's'} changed and in effect now; no restart needed.` : 'Nothing was different, so nothing changed.')
    },
    onError: (e: unknown) => setErr(errText(e)),
  })

  if (q.isLoading || draft === null && !q.error) return <Spinner label="Loading settings" />
  if (q.error || !q.data || draft === null) return <ErrorNote error={q.error as Error} />
  const s = q.data, saved: Record<string, any> = s.values, b: Record<string, [number, number]> = s.bounds
  const changes: Record<string, unknown> = Object.fromEntries(Object.keys(saved).filter((k) => draft[k] !== saved[k]).map((k) => [k, draft[k]]))
  const dirty = Object.keys(changes)
  const label = (k: string) => s.definitions.find((d: J) => d.key === k)?.label ?? k
  const problem = (k: string): string | null => {
    const v = draft[k]
    if (k === 'maintenance_message') { const n = String(v ?? '').trim().length; return n < 1 || n > b[k][1] ? `Enter 1 to ${b[k][1]} characters.` : null }
    if (k in b && (typeof v !== 'number' || !Number.isInteger(v) || v < b[k][0] || v > b[k][1])) return `Enter a whole number from ${int(b[k][0])} to ${int(b[k][1])}.`
    return null
  }
  const problems = dirty.map(problem).filter(Boolean)

  const control = (k: string) => {
    if (BOOLEAN.has(k)) return <Switch on={!!draft[k]} label={label(k)} onChange={(v) => setDraft({ ...draft, [k]: v })} />
    if (k === 'maintenance_message') return <textarea className="input block h-20 w-full" maxLength={b[k][1]} aria-label={label(k)} value={draft[k]} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />
    return (
      <div className="flex items-center gap-2">
        <input className="input w-28" inputMode="numeric" aria-label={label(k)} value={draft[k] === null || Number.isNaN(draft[k]) ? '' : String(draft[k])}
          onChange={(e) => { const t = e.target.value.trim(); setDraft({ ...draft, [k]: /^\d+$/.test(t) ? Number(t) : t === '' ? NaN : (t as unknown) }) }} />
        <span className="text-xs text-muted">{NUMBER_UNIT[k]}</span>
      </div>
    )
  }

  return (
    <div className="pb-24">
      <PageHeader title="Platform settings" description="Global switches and limits. Each one is enforced by the backend (or the database) and applies immediately, without a restart." />
      {saved.maintenance_mode && <p role="status" data-testid="maintenance-on" className="mb-3 rounded-md border border-sev-medium/40 bg-sev-medium/10 px-3 py-2 text-sm">Maintenance mode is ON: everyone except you is locked out.</p>}
      {notice && <p role="status" data-testid="notice" className="mb-3 rounded-md border border-accent/40 bg-accent-soft px-3 py-2 text-sm">{notice}</p>}
      <p className="mb-4 text-xs text-faint" data-testid="last-updated">Last changed {date(s.updated_at)}{s.updated_by ? ` by ${s.updated_by}` : ''}.</p>

      {GROUPS.map((g) => {
        const defs = s.definitions.filter((d: J) => d.group === g)
        if (!defs.length) return null
        return (
          <section key={g} aria-label={g} className="mb-5">
            <h2 className="mb-2 text-sm font-semibold">{g}</h2>
            <ul className="divide-y divide-line rounded-md border border-line bg-surface">
              {defs.map((d: J) => (
                <li key={d.key} data-testid={`setting-${d.key}`} className="grid gap-3 px-4 py-3 sm:grid-cols-[1fr_auto] sm:items-start">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2 text-sm font-medium">{d.label}<span className="rounded border border-accent/40 bg-accent-soft px-1.5 py-px text-2xs font-medium text-accent">Enforced</span>{draft[d.key] !== saved[d.key] && <span className="text-2xs font-medium text-sev-medium">unsaved</span>}</div>
                    <p className="mt-0.5 text-xs text-muted">{d.how}</p>
                    {d.key in b && d.key !== 'maintenance_message' && <p className="mt-0.5 text-2xs text-faint">Allowed: {int(b[d.key][0])} to {int(b[d.key][1])}.</p>}
                    {problem(d.key) && draft[d.key] !== saved[d.key] && <p role="alert" className="mt-1 text-xs text-sev-high">{problem(d.key)}</p>}
                  </div>
                  <div className={clsx(d.key === 'maintenance_message' ? 'sm:w-80' : 'sm:justify-self-end')}>{control(d.key)}</div>
                </li>
              ))}
            </ul>
          </section>
        )
      })}

      <section aria-label="Needs external configuration" className="mb-5" data-testid="external">
        <h2 className="text-sm font-semibold">Needs configuration outside this page</h2>
        <p className="mb-2 text-xs text-muted">These are set with your providers or the server environment. The page shows what it can see, and cannot change them.</p>
        <ul className="divide-y divide-line rounded-md border border-dashed border-strong bg-surface">
          {s.external.map((x: J) => (
            <li key={x.key} className="px-4 py-3 text-sm">
              <div className="flex flex-wrap items-center gap-2 font-medium">{x.label}<span className="rounded bg-sunken px-1.5 py-px text-2xs font-medium text-muted">{x.state}</span></div>
              <p className="mt-0.5 text-xs text-muted">{x.detail}</p>
              <p className="mt-0.5 text-xs text-faint">{x.where}</p>
            </li>
          ))}
        </ul>
      </section>

      <section aria-label="Not enforced yet" className="mb-5" data-testid="not-enforced">
        <h2 className="text-sm font-semibold">Stored but not enforced yet</h2>
        <ul className="mt-2 divide-y divide-line rounded-md border border-dashed border-strong bg-surface">
          {s.not_enforced.map((x: J) => <li key={x.key} className="px-4 py-3 text-sm"><span className="font-medium">{x.label}</span><p className="mt-0.5 text-xs text-muted">{x.note}</p></li>)}
        </ul>
      </section>

      <div className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-surface/95 px-4 py-3 backdrop-blur lg:left-[220px]" data-testid="save-bar" hidden={dirty.length === 0}>
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-2">
          <span className="text-sm">{dirty.length} unsaved change{dirty.length === 1 ? '' : 's'}</span>
          <div className="flex gap-2">
            <button className="btn" onClick={() => { setDraft({ ...saved }); setErr(null) }}>Discard</button>
            <button className="btn btn-primary" disabled={problems.length > 0} onClick={() => { setErr(null); setAsking(true) }}>Review and save…</button>
          </div>
        </div>
      </div>

      {asking && (
        <ConfirmDialog title="Save these changes?" confirmLabel="Save changes" busyLabel="Saving…" danger={false} busy={save.isPending} error={err} onCancel={() => { setAsking(false); setErr(null) }} onConfirm={() => save.mutate(changes)}>
          <ul className="space-y-2" data-testid="change-summary">
            {dirty.map((k) => {
              const risk = RISK[k]?.(draft[k])
              return <li key={k}><span className="font-medium text-ink">{label(k)}:</span> {show(k, saved[k])} → <strong>{show(k, draft[k])}</strong>{risk && <div className="text-xs text-sev-medium">{risk}</div>}</li>
            })}
          </ul>
          <label className="mt-3 block text-xs text-muted">Reason (optional, recorded in the audit log)<textarea className="input mt-1 block h-16" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        </ConfirmDialog>
      )}
    </div>
  )
}
