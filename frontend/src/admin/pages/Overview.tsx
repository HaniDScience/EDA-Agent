import { useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { RefreshCw } from 'lucide-react'
import { J, request } from '@/lib/api'
import { bytes, int } from '@/lib/format'
import { ErrorNote, PageHeader, Spinner } from '@/components/ui'

const EVENT_LABELS: Record<string, string> = {
  'dataset.uploaded': 'Uploaded a dataset', 'dataset.deleted': 'Deleted a dataset', 'dataset.imported': 'Dataset imported', 'dataset.removed_by_admin': 'Dataset removed by an administrator',
  'admin.role_granted': 'Admin role granted', 'admin.role_revoked': 'Admin role revoked',
}
const label = (e: string) => EVENT_LABELS[e] ?? e.replace(/[._]/g, ' ')

function Tile({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: 'warn' }) {
  return (
    <div className="rounded-md border border-line bg-surface px-4 py-3" data-testid="tile">
      <div className="text-xs text-muted">{label}</div>
      <div className={clsx('mt-1 text-2xl font-semibold tabular-nums tracking-tight', tone === 'warn' && 'text-sev-medium')}>{value}</div>
      {note && <div className="mt-0.5 text-xs text-faint">{note}</div>}
    </div>
  )
}

/** Daily counts as bars (inline SVG, real series from the database). */
export function DayBars({ title, data }: { title: string; data: { day: string; count: number }[] }) {
  const max = Math.max(1, ...data.map((d) => d.count))
  const total = data.reduce((a, d) => a + d.count, 0)
  const w = 300, h = 80, bw = w / Math.max(1, data.length)
  return (
    <figure className="rounded-md border border-line bg-surface px-4 py-3">
      <figcaption className="flex items-baseline justify-between"><span className="text-sm font-semibold">{title}</span><span className="text-xs text-muted">{int(total)} in 30 days</span></figcaption>
      <svg viewBox={`0 0 ${w} ${h + 14}`} className="mt-2 w-full" role="img" aria-label={`${title}: ${total} in the last 30 days, peak ${max} per day`}>
        {data.map((d, i) => (
          <rect key={d.day} x={i * bw + 1} width={Math.max(1, bw - 2)} y={h - (d.count / max) * h} height={(d.count / max) * h} rx="1.5" className="fill-accent" opacity={d.count ? 1 : 0.2}>
            <title>{`${d.day}: ${d.count}`}</title>
          </rect>
        ))}
        <line x1="0" x2={w} y1={h + 0.5} y2={h + 0.5} className="stroke-[rgb(var(--line-strong))]" />
        <text x="0" y={h + 11} className="fill-[rgb(var(--faint))]" fontSize="8">{data[0]?.day.slice(5)}</text>
        <text x={w} y={h + 11} textAnchor="end" className="fill-[rgb(var(--faint))]" fontSize="8">{data[data.length - 1]?.day.slice(5)}</text>
      </svg>
    </figure>
  )
}

function duration(s: number) {
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60)
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`
}

function Health({ h }: { h: J }) {
  const tone = h.status === 'ok' ? 'text-accent border-accent/40 bg-accent-soft' : h.status === 'degraded' ? 'text-sev-medium border-sev-medium/40 bg-sev-medium/10' : 'text-sev-high border-sev-high/40 bg-sev-high/10'
  const rows: [string, string][] = [
    ['Version', h.version], ['Auth mode', h.auth_mode], ['AI provider', h.ai_provider], ['Uptime (this instance)', duration(h.instance.uptime_seconds)],
    ...(h.instance.memory_mb !== undefined ? [['Memory (this instance)', `${h.instance.memory_mb} MB`] as [string, string]] : []),
    ['Datasets in memory', `${h.cache.in_memory} of ${h.cache.capacity}`], ['Analyses running', String(h.cache.running_jobs)],
  ]
  return (
    <section aria-label="System health" className="rounded-md border border-line bg-surface px-4 py-3" data-testid="health">
      <div className="flex items-center justify-between"><h2 className="text-sm font-semibold">System health</h2>
        <span className={clsx('rounded border px-1.5 py-px text-2xs font-medium', tone)}>{h.status === 'ok' ? 'All systems operational' : h.status === 'degraded' ? 'Degraded' : 'Down'}</span></div>
      <ul className="mt-2 divide-y divide-line text-sm">
        {Object.entries<J>(h.checks).map(([k, c]) => (
          <li key={k} className="flex items-center justify-between py-1.5"><span className="capitalize">{k}</span>
            <span className={c.status === 'ok' ? 'text-muted' : 'text-sev-high'}>{c.status === 'ok' ? `OK · ${c.latency_ms} ms` : `Failing (${c.detail ?? 'error'})`}</span></li>
        ))}
        {rows.map(([k, v]) => <li key={k} className="flex items-center justify-between py-1.5"><span className="text-muted">{k}</span><span className="tabular-nums">{v}</span></li>)}
      </ul>
    </section>
  )
}

export default function Overview() {
  const q = useQuery<J>({ queryKey: ['admin', 'overview'], queryFn: () => request('/admin/overview'), refetchInterval: 30_000, retry: false })
  if (q.isLoading) return <Spinner label="Loading platform overview" />
  if (q.error || !q.data) return <ErrorNote error={q.error as Error} />
  const o = q.data, u = o.users, d = o.datasets
  const mins = Math.round(o.online_timeout_seconds / 60)
  const since = u.presence_tracked_since ? new Date(u.presence_tracked_since).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : null
  const statuses: [string, number, string][] = [['Ready', d.ready, 'bg-accent'], ['Analyzing', d.analyzing, 'bg-sev-low'], ['Interrupted', d.interrupted, 'bg-sev-medium'], ['Failed', d.failed, 'bg-sev-high']]
  return (
    <div>
      <PageHeader title="Platform overview" description="Live figures from the platform database and this server. Nothing on this page is estimated."
        right={<button className="btn" onClick={() => void q.refetch()} disabled={q.isFetching}><RefreshCw size={14} className={q.isFetching ? 'animate-spin' : ''} />Refresh</button>} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Tile label="Registered users" value={int(u.total)} note={`${int(u.new_7d)} new in 7 days`} />
        <Tile label="Online now" value={int(u.online_now)} note={`seen in the last ${mins} min`} />
        <Tile label="Active in 24 hours" value={int(u.seen_24h)} note={`${int(u.seen_7d)} in 7 days · ${int(u.seen_30d)} in 30 days`} />
        <Tile label="Suspended users" value={int(u.suspended)} note={u.pending_deletion ? `${u.pending_deletion} pending deletion` : undefined} tone={u.suspended ? 'warn' : undefined} />
        <Tile label="Total datasets" value={int(d.total)} note={`${int(d.new_7d)} new in 7 days · ${int(d.shared)} shared`} />
        <Tile label="Completed analyses" value={int(d.ready)} note={d.failed ? `${d.failed} failed` : undefined} />
        <Tile label="Storage consumed" value={bytes(d.storage_bytes)} note={`${int(d.total_rows)} rows in total`} />
        <Tile label="Events in 24 hours" value={int(o.events_24h)} />
      </div>
      <p className="mt-2 text-xs text-faint" data-testid="presence-note">{since ? `Online and active counts come from sign-in heartbeats, recorded since ${since}.` : 'No presence has been recorded yet, so online and active counts are zero until people use the app.'}</p>

      <div className="mt-5 grid gap-4 lg:grid-cols-2">
        <DayBars title="New registrations" data={o.signups_by_day} />
        <DayBars title="Datasets uploaded" data={o.uploads_by_day} />
      </div>

      <div className="mt-4 rounded-md border border-line bg-surface px-4 py-3">
        <h2 className="text-sm font-semibold">Dataset status</h2>
        <div className="mt-2 flex h-2 overflow-hidden rounded-full bg-sunken" role="img" aria-label={statuses.map(([n, c]) => `${n}: ${c}`).join(', ')}>
          {statuses.map(([n, c, cls]) => (c > 0 ? <div key={n} className={cls} style={{ width: `${(c / Math.max(1, d.total)) * 100}%` }} /> : null))}
        </div>
        <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted">{statuses.map(([n, c, cls]) => <li key={n} className="flex items-center gap-1.5"><span className={clsx('h-2 w-2 rounded-full', cls)} />{n} {int(c)}</li>)}</ul>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-[1.3fr_1fr]">
        <section aria-label="Recent activity" className="rounded-md border border-line bg-surface px-4 py-3" data-testid="recent-activity">
          <h2 className="text-sm font-semibold">Recent activity</h2>
          {o.recent_activity.length === 0 ? <p className="mt-2 text-sm text-muted">No activity recorded yet.</p> : (
            <ul className="mt-2 divide-y divide-line">
              {o.recent_activity.map((e: J) => (
                <li key={e.id} className="flex items-baseline justify-between gap-3 py-1.5 text-sm">
                  <span className="min-w-0 truncate"><span className="font-medium">{label(e.event)}</span> <span className="text-muted">{e.actor_email ?? 'system'}</span></span>
                  <time className="shrink-0 text-xs text-faint" dateTime={e.at}>{new Date(e.at).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}</time>
                </li>
              ))}
            </ul>
          )}
        </section>
        <Health h={o.health} />
      </div>
    </div>
  )
}
