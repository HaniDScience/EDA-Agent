import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import clsx from 'clsx'
import { RefreshCw } from 'lucide-react'
import { useEffect, useState } from 'react'
import ConfirmDialog from '@/components/ConfirmDialog'
import { ErrorNote, PageHeader, Segmented, Spinner } from '@/components/ui'
import { ApiError, J, request } from '@/lib/api'
import { bytes, int } from '@/lib/format'
import MonitoringChart, { Pt } from '../MonitoringChart'

type Range = '1h' | '6h' | '24h' | '7d' | '30d'
const RANGES: { value: Range; label: string }[] = [{ value: '1h', label: '1 hour' }, { value: '6h', label: '6 hours' }, { value: '24h', label: '24 hours' }, { value: '7d', label: '7 days' }, { value: '30d', label: '30 days' }]
const REFRESH = [{ value: '0', label: 'Off' }, { value: '15', label: 'Every 15 s' }, { value: '30', label: 'Every 30 s' }, { value: '60', label: 'Every minute' }]
const errText = (e: unknown) => (e instanceof ApiError ? [e.title, e.detail].filter(Boolean).join(' – ') : 'Something went wrong.')
const hm = (ms: number) => new Date(ms).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
const md = (ms: number) => new Date(ms).toLocaleDateString([], { month: 'short', day: 'numeric' })
const mdh = (ms: number) => `${md(ms)} ${hm(ms)}`
const ms = (v: number | null | undefined) => (v === null || v === undefined ? '–' : v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${v < 10 ? v.toFixed(1) : Math.round(v)} ms`)
const secs = (v: number | null | undefined) => (v === null || v === undefined ? '–' : v >= 60 ? `${(v / 60).toFixed(1)} min` : `${Number(v).toFixed(1)} s`)
const dur = (s: number) => (s >= 86400 ? `${Math.floor(s / 86400)}d ${Math.floor((s % 86400) / 3600)}h` : s >= 3600 ? `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m` : s >= 60 ? `${Math.floor(s / 60)}m` : `${s}s`)
const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '–')

function Tile({ label, value, note, tone, id }: { label: string; value: string; note?: string; tone?: 'ok' | 'warn' | 'bad'; id?: string }) {
  return (
    <div className="min-w-0 rounded-md border border-line bg-surface px-4 py-3" data-testid={id ? `tile-${id}` : 'tile'}>
      <div className="text-xs text-muted">{label}</div>
      <div className={clsx('mt-1 truncate text-xl font-semibold tabular-nums tracking-tight', tone === 'warn' && 'text-sev-medium', tone === 'bad' && 'text-sev-high', tone === 'ok' && 'text-accent')}>{value}</div>
      {note && <div className="mt-0.5 text-xs text-faint">{note}</div>}
    </div>
  )
}

function Scope({ kind, children }: { kind: 'instance' | 'platform'; children: React.ReactNode }) {
  return (
    <div className={clsx('mb-3 flex flex-wrap items-center gap-2 rounded-md border px-3 py-2 text-xs', kind === 'instance' ? 'border-sev-medium/40 bg-sev-medium/10' : 'border-accent/40 bg-accent-soft')} data-testid={`scope-${kind}`}>
      <span className="rounded bg-surface px-1.5 py-0.5 font-semibold">{kind === 'instance' ? 'This server instance' : 'Whole platform'}</span>
      <span className="text-muted">{children}</span>
    </div>
  )
}

const STATE: Record<string, [string, 'ok' | 'warn' | 'bad' | undefined]> = {
  ok: ['Working', 'ok'], idle: ['No calls yet', undefined], failing: ['Failing', 'bad'], switched_off: ['Switched off', 'warn'], not_configured: ['Not configured', undefined],
}

function AiPanel({ a }: { a: J }) {
  const [label, tone] = STATE[a.state] ?? [a.state, undefined]
  return (
    <section aria-label="AI provider" className="rounded-md border border-line bg-surface px-4 py-3" data-testid="ai-panel">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold">AI provider</h3>
        <span className={clsx('rounded px-2 py-0.5 text-xs font-medium', tone === 'ok' && 'bg-accent-soft text-accent', tone === 'warn' && 'bg-sev-medium/15', tone === 'bad' && 'bg-sev-high/15 text-sev-high', !tone && 'bg-sunken text-muted')} data-testid="ai-state" data-state={a.state}>{label}</span>
      </div>
      <p className="mt-1 text-sm text-muted" data-testid="ai-why">{a.why}</p>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
        <div><dt className="text-faint">Provider</dt><dd>{a.key_configured ? `${a.provider}${a.model ? ` (${a.model})` : ''}` : 'none'}</dd></div>
        <div><dt className="text-faint">Calls since start</dt><dd className="tabular-nums">{int(a.calls_since_start)} · {int(a.errors_since_start)} failed</dd></div>
        <div><dt className="text-faint">Last success</dt><dd>{when(a.last_ok_at)}</dd></div>
        <div><dt className="text-faint">Last failure</dt><dd>{a.last_error_at ? `${when(a.last_error_at)} (${a.last_error_type})` : '–'}</dd></div>
      </dl>
      <p className="mt-2 text-2xs text-faint">Status comes from real calls made by this instance. There is no test call: it would spend tokens on every refresh. Counts reset when the server restarts.</p>
    </section>
  )
}

function Errors({ range, refreshMs, onNotice }: { range: Range; refreshMs: number | false; onNotice: (m: string) => void }) {
  const qc = useQueryClient()
  const [kind, setKind] = useState('')
  const [status, setStatus] = useState('')
  const [route, setRoute] = useState('')
  const [debounced, setDebounced] = useState('')
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState('')
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { const t = setTimeout(() => setDebounced(route.trim()), 350); return () => clearTimeout(t) }, [route])
  const qs = new URLSearchParams({ range, limit: '50', ...(kind && { kind }), ...(status && { status }), ...(debounced && { route: debounced }) }).toString()
  const q = useQuery<J>({ queryKey: ['admin', 'mon-errors', qs], queryFn: () => request(`/admin/monitoring/errors?${qs}`), retry: false, placeholderData: keepPreviousData, refetchInterval: refreshMs, refetchIntervalInBackground: false })
  const clear = useMutation({
    mutationFn: () => request('/admin/monitoring/errors/clear', { reason: reason.trim() || null }),
    onSuccess: (r: J) => { setAsking(false); setReason(''); setErr(null); void qc.invalidateQueries({ queryKey: ['admin', 'mon-errors'] }); onNotice(`Cleared ${int(r.cleared)} entr${r.cleared === 1 ? 'y' : 'ies'} from this instance's error log.`) },
    onError: (e: unknown) => setErr(errText(e)),
  })
  const d = q.data
  return (
    <section aria-label="Error log" data-testid="error-log">
      <div className="mb-2 flex flex-wrap items-end gap-2">
        <h3 className="mr-auto text-sm font-semibold">Recent server errors</h3>
        <label className="text-xs text-muted">Kind<select aria-label="Error kind" className="input mt-1 block" value={kind} onChange={(e) => setKind(e.target.value)}><option value="">All</option><option value="request">Request (5xx)</option><option value="analysis">Analysis</option><option value="ai">AI provider</option></select></label>
        <label className="text-xs text-muted">Status<select aria-label="Error status" className="input mt-1 block" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Any</option>{['500', '502', '503', '504'].map((s) => <option key={s}>{s}</option>)}</select></label>
        <label className="text-xs text-muted">Route<input aria-label="Route contains" className="input mt-1 block w-40" placeholder="contains…" value={route} onChange={(e) => setRoute(e.target.value)} maxLength={80} /></label>
        <button className="btn" onClick={() => { setErr(null); setAsking(true) }} disabled={!d?.items?.length && !d?.held}>Clear log</button>
      </div>
      {q.error ? <ErrorNote error={q.error} /> : !d ? <Spinner label="Loading errors" /> : (
        <>
          <p className="mb-2 text-xs text-faint" data-testid="error-scope">Kept in this server's memory only (last {int(d.capacity)}), since it started {when(d.since)}. Lost on restart; not shared between instances. Messages and request contents are never stored.</p>
          <div className="overflow-x-auto rounded-md border border-line bg-surface">
            <table className="w-full min-w-[640px] text-left text-sm">
              <thead className="border-b border-line text-xs text-muted"><tr><th className="px-3 py-2 font-medium">Time</th><th className="px-3 py-2 font-medium">Kind</th><th className="px-3 py-2 font-medium">Where</th><th className="px-3 py-2 font-medium">Status</th><th className="px-3 py-2 font-medium">Error</th><th className="px-3 py-2 font-medium">Request id</th></tr></thead>
              <tbody>
                {d.items.length === 0 && <tr><td colSpan={6} className="px-3 py-6 text-center text-muted" data-testid="no-errors">No errors recorded by this instance in this period.</td></tr>}
                {d.items.map((e: J) => (
                  <tr key={e.id} className="border-b border-line last:border-0" data-testid="err-row">
                    <td className="whitespace-nowrap px-3 py-2 tabular-nums">{when(e.at)}</td>
                    <td className="px-3 py-2">{e.kind}</td>
                    <td className="px-3 py-2 font-mono text-xs">{e.route ? `${e.method} ${e.route}` : e.detail ?? '–'}</td>
                    <td className="px-3 py-2 tabular-nums">{e.status ?? '–'}</td>
                    <td className="px-3 py-2 font-mono text-xs">{e.exception ?? e.code ?? '–'}</td>
                    <td className="px-3 py-2 font-mono text-xs text-muted">{e.request_id ?? '–'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {d.total > d.items.length && <p className="mt-1 text-xs text-muted">Showing the newest {d.items.length} of {int(d.total)}.</p>}
        </>
      )}
      {asking && (
        <ConfirmDialog title="Clear this instance's error log?" confirmLabel="Clear log" busyLabel="Clearing…" busy={clear.isPending} error={err} onCancel={() => setAsking(false)} onConfirm={() => clear.mutate()}>
          <p>This removes the {int(d?.held ?? 0)} entries kept in this server's memory. They cannot be restored. The action is recorded in the audit log.</p>
          <label className="mt-3 block text-xs text-muted">Reason (optional)<textarea className="input mt-1 block h-16" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        </ConfirmDialog>
      )}
    </section>
  )
}

export default function Monitoring() {
  const [range, setRange] = useState<Range>('24h')
  const [refresh, setRefresh] = useState('30')
  const [notice, setNotice] = useState<string | null>(null)
  const refreshMs = refresh === '0' ? false : Number(refresh) * 1000
  const q = useQuery<J>({ queryKey: ['admin', 'monitoring', range], queryFn: () => request(`/admin/monitoring/summary?range=${range}`), retry: false, placeholderData: keepPreviousData,
                          refetchInterval: refreshMs, refetchIntervalInBackground: false })
  const qc = useQueryClient()
  if (q.isLoading) return <Spinner label="Loading monitoring" />
  if (q.error && !q.data) return <ErrorNote error={q.error as Error} />
  const s = q.data!, i = s.instance, p = s.platform, t = i.totals, cur = i.current ?? {}
  const long = range === '7d' || range === '30d'
  const xi = (v: number) => (i.window_seconds > 86400 ? mdh(v * 1000) : hm(v * 1000))
  const xp = (v: number) => (p.bucket === 'day' ? md(v) : long ? mdh(v) : hm(v))
  const live = i.live
  const st = s.health.status as 'ok' | 'degraded' | 'down'
  const reqPts: Pt[] = i.series.map((r: J) => ({ t: r.at, ok: Math.max(0, r.requests - r.errors_4xx - r.errors_5xx), client: r.errors_4xx, server: r.errors_5xx }))
  const latPts: Pt[] = i.series.map((r: J) => ({ t: r.at, p50: r.p50_ms, p95: r.p95_ms }))
  const resPts: Pt[] = i.resources.map((r: J) => ({ t: r.at, cpu: r.cpu_percent ?? null, mem: r.host_memory_percent ?? null }))
  const rssPts: Pt[] = i.resources.map((r: J) => ({ t: r.at, rss: r.rss_mb ?? null }))
  const usrPts: Pt[] = i.series.map((r: J) => ({ t: r.at, users: r.active_users }))
  const prbPts: Pt[] = (i.probes.database as J[]).map((r, k) => ({ t: r.at, db: r.ms, storage: (i.probes.storage as J[])[k]?.ms ?? null }))
  const plat: J[] = p.available ? p.series : []
  const upPts: Pt[] = plat.map((r) => ({ t: new Date(r.at).getTime(), uploads: r.uploads }))
  const anPts: Pt[] = plat.map((r) => ({ t: new Date(r.at).getTime(), ready: r.analyses_ready, failed: r.analyses_failed }))
  const acPts: Pt[] = plat.map((r) => ({ t: new Date(r.at).getTime(), active: r.active_users, signups: r.signups }))
  const w = p.window ?? {}, n = p.now ?? {}, db = p.database ?? {}
  return (
    <div data-testid="monitoring">
      <PageHeader title="Monitoring" description="How the platform is running right now. Every number is measured: figures from this server process are kept apart from figures read from the database." />
      <div className="mb-4 flex flex-wrap items-end gap-3" data-testid="controls">
        <div><div className="label mb-1">Time range</div><Segmented<Range> label="Time range" value={range} onChange={setRange} options={RANGES} /></div>
        <label className="text-xs text-muted"><span className="label mb-1 block">Auto-refresh</span><select aria-label="Auto-refresh" className="input" value={refresh} onChange={(e) => setRefresh(e.target.value)}>{REFRESH.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></label>
        <button className="btn" onClick={() => void qc.invalidateQueries({ queryKey: ['admin'] })} disabled={q.isFetching} aria-label="Refresh now"><RefreshCw size={14} className={clsx(q.isFetching && 'animate-spin')} aria-hidden />Refresh</button>
        <span className="text-xs text-faint" data-testid="last-updated" role="status">{q.error ? 'Last refresh failed; showing the previous reading. ' : ''}Updated {when(s.generated_at)}{refreshMs ? ` · refreshes every ${refresh} s while this tab is open` : ' · auto-refresh is off'}</span>
      </div>
      {notice && <p role="status" className="mb-3 rounded-md border border-accent/40 bg-accent-soft px-3 py-2 text-sm" data-testid="notice">{notice}</p>}

      <div role="status" data-testid="health-banner" data-status={st} className={clsx('mb-5 rounded-md border px-4 py-3', st === 'ok' && 'border-accent/40 bg-accent-soft', st === 'degraded' && 'border-sev-medium/50 bg-sev-medium/10', st === 'down' && 'border-sev-high/50 bg-sev-high/10')}>
        <div className="text-sm font-semibold">{st === 'ok' ? 'All checks passing' : st === 'degraded' ? 'Degraded' : 'Down'}</div>
        {s.health.reasons.length > 0 ? <ul className="mt-1 list-disc pl-5 text-sm">{s.health.reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>
          : <p className="mt-0.5 text-xs text-muted">The database and storage answered, and this instance's recent error rate and response times are within limits. Checked {when(s.health.checked_at)}.</p>}
      </div>

      {/* ------------------------------------------------------------ instance */}
      <section aria-label="This server instance" data-testid="instance-section" className="mb-8">
        <h2 className="mb-2 text-base font-semibold">This server instance</h2>
        <Scope kind="instance">Measured by this server process (instance {i.instance_id}) since it started {when(i.started_at)}, so it covers {dur(i.covered_seconds)} of the {RANGES.find((r) => r.value === range)!.label} range{i.limited_to_seconds ? ` (an instance keeps at most ${dur(i.limited_to_seconds)})` : ''}. Resets on restart. With several instances, each has its own numbers.</Scope>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Tile id="uptime" label="Uptime" value={dur(i.uptime_seconds)} note={`version ${s.version} · ${s.env}`} />
          <Tile id="requests" label="API requests" value={int(t.requests)} note={`${int(t.errors_4xx)} client errors · ${int(t.errors_5xx)} server errors · ${int(i.in_flight)} in flight`} />
          <Tile id="errors" label="Server error rate" value={t.error_rate_5xx === null ? '–' : `${(t.error_rate_5xx * 100).toFixed(2)}%`} note="5xx responses ÷ requests" tone={t.error_rate_5xx > 0.05 ? 'bad' : undefined} />
          <Tile id="latency" label="Response time p50 / p95" value={`${ms(t.p50_ms)} / ${ms(t.p95_ms)}`} note={`avg ${ms(t.avg_ms)} · estimated from a histogram`} />
          <Tile id="cpu" label="CPU (this process)" value={cur.cpu_percent === undefined ? 'n/a' : `${cur.cpu_percent.toFixed(1)}%`} note="share of one core, latest reading" />
          <Tile id="memory" label="Memory (this process)" value={cur.rss_mb === undefined ? 'n/a' : `${int(cur.rss_mb)} MB`} note={cur.host_memory_percent === undefined ? undefined : `host ${cur.host_memory_percent}% used of ${int(cur.host_memory_total_mb)} MB`} />
          <Tile id="database" label="Database check" value={live.database.status === 'ok' ? ms(live.database.latency_ms) : 'Failed'} note={live.database.status === 'ok' ? 'round trip just now' : live.database.error} tone={live.database.status === 'ok' ? 'ok' : 'bad'} />
          <Tile id="storage" label="File storage check" value={live.storage.status === 'ok' ? ms(live.storage.latency_ms) : 'Failed'} note={live.storage.status === 'ok' ? 'round trip just now' : live.storage.error} tone={live.storage.status === 'ok' ? 'ok' : 'bad'} />
          <Tile id="disk" label="Local disk (this instance)" value={cur.disk_used_percent === undefined ? 'n/a' : `${cur.disk_used_percent}% used`} note={cur.disk_free_mb === undefined ? undefined : `${int(cur.disk_free_mb)} MB free · scratch space, not user storage`} tone={cur.disk_used_percent > 90 ? 'warn' : undefined} />
          <Tile id="users" label="Signed-in users seen" value={int(t.distinct_users)} note="distinct, by this instance" />
          <Tile id="uploads" label="Uploads accepted" value={int(t.uploads)} note="by this instance" />
          <Tile id="cache" label="Datasets in memory" value={int(i.cache.in_memory)} note={`${int(i.cache.running_jobs)} analyses running · capacity ${int(i.cache.capacity)}`} />
        </div>
        <div className="mt-4 grid gap-3 lg:grid-cols-2">
          <MonitoringChart id="requests" title="Requests" scope="instance" kind="bars" points={reqPts} fmtX={(v) => xi(v)} empty="No API requests have been recorded in this period yet."
            series={[{ key: 'ok', label: 'Successful', tone: 'accent' }, { key: 'client', label: 'Client errors (4xx)', tone: 'medium' }, { key: 'server', label: 'Server errors (5xx)', tone: 'high' }]} note={`One bar = ${dur(i.step_seconds)}. The dashboard's own refreshes are not counted.`} />
          <MonitoringChart id="latency" title="Response time" scope="instance" kind="lines" points={latPts} unit=" ms" fmtX={(v) => xi(v)} fmtY={(v) => String(Math.round(v))} empty="No requests yet, so no response times."
            series={[{ key: 'p50', label: 'Median (p50)', tone: 'accent' }, { key: 'p95', label: 'p95', tone: 'high' }]} note="Estimated from a latency histogram (interpolated inside each bucket)." />
          <MonitoringChart id="resources" title="CPU and host memory" scope="instance" kind="lines" points={resPts} unit="%" fmtX={(v) => xi(v)} empty="No process readings yet (the sampler takes one every few seconds)."
            series={[{ key: 'cpu', label: 'CPU of this process', tone: 'accent' }, { key: 'mem', label: 'Host memory used', tone: 'medium' }]} note="Host memory is what the container reports; it may not equal your plan's limit." />
          <MonitoringChart id="rss" title="Process memory" scope="instance" kind="lines" points={rssPts} unit=" MB" fmtX={(v) => xi(v)} fmtY={(v) => String(Math.round(v))} empty="No process readings yet." series={[{ key: 'rss', label: 'Resident memory', tone: 'accent' }]} />
          <MonitoringChart id="users" title="Signed-in users seen per interval" scope="instance" kind="lines" points={usrPts} fmtX={(v) => xi(v)} empty="No signed-in requests yet." series={[{ key: 'users', label: 'Distinct users', tone: 'accent' }]} note="Distinct accounts that made a request through this instance. Not a platform-wide count." />
          <MonitoringChart id="probes" title="Database and storage round trip" scope="instance" kind="lines" points={prbPts} unit=" ms" fmtX={(v) => xi(v)} fmtY={(v) => String(Math.round(v))} empty="No checks recorded yet."
            series={[{ key: 'db', label: 'Database', tone: 'accent' }, { key: 'storage', label: 'File storage', tone: 'medium' }]} note="From this instance to Supabase, including network time." />
        </div>
        <div className="mt-4 grid gap-3 lg:grid-cols-[1.4fr_1fr]">
          <section aria-label="Routes" className="min-w-0 rounded-md border border-line bg-surface" data-testid="routes-table">
            <h3 className="px-4 pt-3 text-sm font-semibold">Busiest routes</h3>
            <div className="overflow-x-auto"><table className="mt-2 w-full min-w-[420px] text-left text-sm"><thead className="border-y border-line text-xs text-muted"><tr><th className="px-4 py-1.5 font-medium">Route</th><th className="px-2 py-1.5 text-right font-medium">Requests</th><th className="px-2 py-1.5 text-right font-medium">5xx</th><th className="px-2 py-1.5 text-right font-medium">Avg</th><th className="px-4 py-1.5 text-right font-medium">Slowest</th></tr></thead>
              <tbody>{i.routes.length === 0 && <tr><td colSpan={5} className="px-4 py-5 text-center text-muted">No requests yet.</td></tr>}
                {i.routes.map((r: J) => <tr key={r.route} className="border-b border-line last:border-0" data-testid="route-row"><td className="px-4 py-1.5 font-mono text-xs">{r.route}</td><td className="px-2 py-1.5 text-right tabular-nums">{int(r.requests)}</td><td className={clsx('px-2 py-1.5 text-right tabular-nums', r.errors_5xx > 0 && 'text-sev-high')}>{int(r.errors_5xx)}</td><td className="px-2 py-1.5 text-right tabular-nums">{ms(r.avg_ms)}</td><td className="px-4 py-1.5 text-right tabular-nums">{ms(r.max_ms)}</td></tr>)}</tbody></table></div>
            <p className="px-4 pb-3 pt-1 text-2xs text-faint">Route patterns only: no ids, query strings or user data.</p>
          </section>
          <AiPanel a={i.ai} />
        </div>
        <div className="mt-6"><Errors range={range} refreshMs={refreshMs} onNotice={setNotice} /></div>
      </section>

      {/* ------------------------------------------------------------ platform */}
      <section aria-label="Whole platform" data-testid="platform-section">
        <h2 className="mb-2 text-base font-semibold">Whole platform</h2>
        <Scope kind="platform">Read from the database for the selected range. Durable, and the same whichever server answers. Request volume, latency, CPU and error logs are <strong>not</strong> available here: they only exist per instance (above).</Scope>
        {!p.available ? <p role="alert" className="rounded-md border border-sev-high/40 bg-sev-high/10 px-3 py-2 text-sm" data-testid="platform-unavailable">The database could not be read ({p.error}), so platform-wide figures are unavailable. The instance figures above are still live.</p> : (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Tile id="p-online" label="Users online now" value={int(n.online_users)} note={`active in the last ${dur(s.platform.online_timeout_seconds ?? 300)} · ${int(n.seen_24h)} in 24 h`} />
              <Tile id="p-uploads" label="Uploads" value={int(w.uploads)} note={`${bytes(w.upload_bytes ?? 0)} in this range`} />
              <Tile id="p-ready" label="Analyses completed" value={int(w.analyses_ready)} note={`${int(w.analyses_failed)} failed or interrupted`} tone={w.analyses_failed > 0 ? 'warn' : undefined} />
              <Tile id="p-rate" label="Analysis failure rate" value={w.analyses_ready + w.analyses_failed ? `${((w.analyses_failed * 100) / (w.analyses_ready + w.analyses_failed)).toFixed(1)}%` : '–'} note="failed ÷ (completed + failed)" />
              <Tile id="p-time" label="Time to analyse (avg / p95)" value={`${secs(w.analysis_seconds_avg)} / ${secs(w.analysis_seconds_p95)}`} note="upload to finished, includes any wait" />
              <Tile id="p-now" label="Analyses running now" value={int(n.analyzing)} note={n.stuck_analyzing ? `${int(n.stuck_analyzing)} for over 30 minutes` : 'none stuck'} tone={n.stuck_analyzing ? 'bad' : undefined} />
              <Tile id="p-dbsize" label="Database size" value={bytes(db.size_bytes ?? 0)} note={`${int(db.connections)} connections open`} />
              <Tile id="p-signups" label="New accounts" value={int(n.signups)} note={`${int(n.users_active)} active accounts in total`} />
            </div>
            <div className="mt-4 grid gap-3 lg:grid-cols-2">
              <MonitoringChart id="uploads" title="Uploads" scope="platform" kind="bars" points={upPts} fmtX={xp} empty="No uploads in this range." series={[{ key: 'uploads', label: 'Uploads', tone: 'accent' }]} note={`One bar = one ${p.bucket}.`} />
              <MonitoringChart id="analyses" title="Analyses" scope="platform" kind="bars" points={anPts} fmtX={xp} empty="No analyses finished or failed in this range." series={[{ key: 'ready', label: 'Completed', tone: 'accent' }, { key: 'failed', label: 'Failed / interrupted', tone: 'high' }]} note="Failures are placed at the time the dataset was marked failed." />
              <MonitoringChart id="active" title="Users with recorded activity" scope="platform" kind="lines" points={acPts} fmtX={xp} empty="No recorded user activity in this range." series={[{ key: 'active', label: 'Distinct users', tone: 'accent' }, { key: 'signups', label: 'New accounts', tone: 'medium' }]}
                note="Users with a recorded event (an upload or delete) in the interval. Online-user history is not stored, so none is shown." />
            </div>
          </>
        )}
      </section>
    </div>
  )
}
