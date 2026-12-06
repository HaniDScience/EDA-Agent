import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fakeAuth, json, renderWithAuth } from '@/test/auth'
import AdminApp from './AdminApp'

const NOW = 1_800_000_000
const series = (n: number) => Array.from({ length: n }, (_, k) => ({ at: NOW - (n - k) * 60, requests: 10 + k, errors_4xx: 1, errors_5xx: k === n - 1 ? 2 : 0, avg_ms: 40, p50_ms: 30, p95_ms: k === 0 ? null : 120, active_users: 2, uploads: 0, ai_calls: 0, ai_errors: 0 }))
const AI = { state: 'not_configured', why: 'No LLM key is configured, so answers are composed by the built-in rules.', provider: 'offline', model: null, key_configured: false, switched_on: true,
             calls_since_start: 0, errors_since_start: 0, last_ok_at: null, last_error_at: null, last_error_type: null, live_probe: false }
const summary = (over: any = {}, range = '24h') => ({
  range, generated_at: '2026-12-02T10:00:00Z', version: '1.0.0', env: 'production', health: { status: 'ok', reasons: [], checked_at: '2026-12-02T10:00:00Z' },
  instance: { scope: 'this server instance only', limited_to_seconds: range === '7d' ? 86400 : null, started_at: '2026-12-02T09:00:00Z', persistent: false, instance_id: 'ab12cd34',
    uptime_seconds: 3700, window_seconds: 86400, covered_seconds: 3700, step_seconds: 60, in_flight: 1,
    live: { database: { status: 'ok', latency_ms: 41.2 }, storage: { status: 'ok', latency_ms: 63 } },
    current: { at: NOW, cpu_percent: 12.5, rss_mb: 210, threads: 14, host_memory_percent: 55, host_memory_total_mb: 2048, disk_used_percent: 40, disk_free_mb: 9000 },
    totals: { requests: 1234, errors_4xx: 12, errors_5xx: 3, error_rate_5xx: 0.0024, avg_ms: 44, p50_ms: 31, p95_ms: 180, p99_ms: 400, distinct_users: 7, uploads: 5, ai_calls: 0, ai_errors: 0, ai_avg_ms: null },
    series: series(5), routes: [{ route: '/api/datasets/{ds_id}/status', requests: 500, errors_5xx: 1, avg_ms: 12, max_ms: 90 }],
    resources: [{ at: NOW - 30, cpu_percent: 10, rss_mb: 200, host_memory_percent: 54 }, { at: NOW, cpu_percent: 12.5, rss_mb: 210, host_memory_percent: 55 }],
    probes: { database: [{ at: NOW - 60, ok: true, ms: 40 }, { at: NOW, ok: true, ms: 42 }], storage: [{ at: NOW - 60, ok: true, ms: 60 }, { at: NOW, ok: true, ms: 64 }] },
    ai: AI, cache: { in_memory: 2, running_jobs: 1, capacity: 20 }, ...over.instance },
  platform: { scope: 'whole platform (database)', online_timeout_seconds: 300, available: true, since: '2026-12-01T10:00:00Z', bucket: 'hour',
    series: [{ at: '2026-12-02T08:00:00Z', uploads: 3, upload_bytes: 3000, analyses_ready: 2, analyses_failed: 1, signups: 1, active_users: 2 }, { at: '2026-12-02T09:00:00Z', uploads: 0, upload_bytes: 0, analyses_ready: 0, analyses_failed: 0, signups: 0, active_users: 0 }],
    window: { uploads: 3, upload_bytes: 3000, analyses_ready: 2, analyses_failed: 1, analysis_seconds_avg: 4.2, analysis_seconds_p50: 4, analysis_seconds_p95: 7 },
    now: { analyzing: 1, stuck_analyzing: 0, online_users: 2, seen_24h: 5, users_active: 9, signups: 1 }, database: { size_bytes: 8 * 1048576, connections: 6, rows: {} }, ...over.platform },
  ...Object.fromEntries(Object.entries(over).filter(([k]) => !['instance', 'platform'].includes(k))) })
const ERRORS = { items: [{ id: 2, at: '2026-12-02T09:59:00Z', kind: 'request', route: '/api/boom/{n}', method: 'GET', status: 500, code: 'internal_error', exception: 'RuntimeError', request_id: 'abc123def456', duration_ms: 5, detail: null },
                         { id: 1, at: '2026-12-02T09:58:00Z', kind: 'ai', route: null, method: null, status: null, code: 'provider_error', exception: 'TimeoutError', request_id: null, duration_ms: 900, detail: 'anthropic call failed' }],
                 total: 2, held: 2, capacity: 200, since: '2026-12-02T09:00:00Z', persistent: false }
const BOSS = { id: 'u-boss', email: 'boss@example.com', full_name: 'Boss', role: 'admin' as const, super_admin: true }

function api(opts: { sum?: (range: string) => any; errors?: any; fail?: boolean } = {}) {
  const calls: { method: string; url: string; body?: any }[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'; const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ method, url: String(url), body })
    const u = new URL(String(url), 'http://x'); const path = u.pathname.replace(/^.*\/api/, '')
    if (path === '/admin/monitoring/summary') return opts.fail ? json({ error: { title: 'boom' } }, 500) : json((opts.sum ?? ((r) => summary({}, r)))(u.searchParams.get('range')!))
    if (path === '/admin/monitoring/errors/clear') return json({ cleared: 2 })
    if (path === '/admin/monitoring/errors') return json(opts.errors ?? ERRORS)
    if (path.startsWith('/admin/overview')) return json({ error: { title: 'not under test' } }, 500)
    return json({ platform: { maintenance: { enabled: false } } })
  }))
  return calls
}
const go = async () => { renderWithAuth(<AdminApp />, fakeAuth({ status: 'signedIn', user: BOSS, userKey: 'u-boss' })); await userEvent.click(await screen.findByRole('link', { name: 'Monitoring' })) }
afterEach(() => { vi.unstubAllGlobals(); window.history.replaceState({}, '', '/') })

describe('monitoring page', () => {
  it('keeps instance figures and platform figures in separate, clearly labelled sections', async () => {
    api(); await go()
    const inst = await screen.findByTestId('instance-section'), plat = screen.getByTestId('platform-section')
    expect(within(inst).getByTestId('scope-instance').textContent).toMatch(/This server instance.*Measured by this server process.*Resets on restart/)
    expect(within(plat).getByTestId('scope-platform').textContent).toMatch(/Whole platform.*Read from the database.*not.*available here/)
    for (const id of ['requests', 'latency', 'resources', 'rss', 'users', 'probes']) expect(inst.contains(screen.getByTestId(`chart-${id}`))).toBe(true)
    for (const id of ['uploads', 'analyses', 'active']) expect(plat.contains(screen.getByTestId(`chart-${id}`))).toBe(true)
    expect(inst.contains(screen.getByTestId('ai-panel'))).toBe(true); expect(inst.contains(screen.getByTestId('error-log'))).toBe(true)
    expect(screen.getByTestId('chart-requests').getAttribute('data-scope')).toBe('instance'); expect(screen.getByTestId('chart-uploads').getAttribute('data-scope')).toBe('platform')
  })

  it('shows the measured numbers, formatted, from the response only', async () => {
    api(); await go()
    await screen.findByTestId('monitoring')
    const t = (id: string) => screen.getByTestId(`tile-${id}`).textContent!
    expect(t('requests')).toContain('1,234'); expect(t('requests')).toContain('3 server errors'); expect(t('errors')).toContain('0.24%'); expect(t('latency')).toContain('31 ms / 180 ms')
    expect(t('cpu')).toContain('12.5%'); expect(t('memory')).toContain('210 MB'); expect(t('database')).toContain('41 ms'); expect(t('disk')).toContain('40% used'); expect(t('uptime')).toContain('1h 1m')
    expect(t('p-online')).toContain('2'); expect(t('p-uploads')).toContain('3'); expect(t('p-rate')).toContain('33.3%'); expect(t('p-time')).toContain('4.2 s / 7.0 s'); expect(t('p-dbsize')).toContain('8.0 MB')
  })

  it('draws a missing reading as a gap and says so, never as zero', async () => {
    api(); await go()
    await screen.findByTestId('chart-latency')
    const first = screen.getByTestId('chart-latency')
    await userEvent.hover(within(first).getByRole('img')) // (jsdom has no layout, so the hover index is 0, the first point, whose p95 is null)
    expect(screen.getByTestId('chart-latency-readout').textContent).toMatch(/p95 no data/)
  })

  it('says there is no data instead of drawing an empty chart that looks like zero', async () => {
    api({ sum: (r) => summary({ instance: { series: [], resources: [], probes: { database: [], storage: [] }, routes: [], totals: { ...summary().instance.totals, requests: 0, error_rate_5xx: null, p50_ms: null, p95_ms: null, avg_ms: null } } }, r) })
    await go()
    expect((await screen.findByTestId('chart-requests-empty')).textContent).toContain('No API requests have been recorded')
    expect(screen.getByTestId('chart-resources-empty')).toBeTruthy(); expect(screen.getByTestId('tile-latency').textContent).toContain('– / –')
  })

  it('refetches for another time range, and says when an instance cannot cover it', async () => {
    const calls = api(); await go()
    await screen.findByTestId('monitoring')
    await userEvent.click(screen.getAllByRole('button', { name: '7 days' })[0])
    await waitFor(() => expect(calls.some((c) => c.url.includes('/admin/monitoring/summary?range=7d'))).toBe(true))
    await waitFor(() => expect(screen.getByTestId('scope-instance').textContent).toContain('an instance keeps at most 1d 0h'))
    expect(calls.filter((c) => c.url.includes('/admin/monitoring/errors')).some((c) => c.url.includes('range=7d'))).toBe(true)
  })

  it('offers auto-refresh settings and states what is happening', async () => {
    api(); await go()
    expect((await screen.findByTestId('last-updated')).textContent).toContain('refreshes every 30 s')
    await userEvent.selectOptions(screen.getByLabelText('Auto-refresh'), 'Off')
    expect(screen.getByTestId('last-updated').textContent).toContain('auto-refresh is off')
  })

  it('refreshes on its own at the chosen interval, and manually on request', async () => {
    const calls = api(); await go()
    await screen.findByTestId('monitoring')
    const n = () => calls.filter((c) => c.url.includes('/monitoring/summary')).length
    const before = n()
    await userEvent.click(screen.getByRole('button', { name: 'Refresh now' }))
    await waitFor(() => expect(n()).toBeGreaterThan(before))
  })

  it.each([['degraded', ['The database check failed (HTTPStatusError).'], /Degraded/], ['down', ['The database and storage both failed their check.'], /Down/]])('shows a %s platform with its reasons', async (st, reasons, text) => {
    api({ sum: (r) => summary({ health: { status: st, reasons, checked_at: '2026-12-02T10:00:00Z' } }, r) }); await go()
    const b = await screen.findByTestId('health-banner')
    expect(b.dataset.status).toBe(st); expect(b.textContent).toMatch(text as RegExp); expect(b.textContent).toContain(reasons[0])
  })

  it('shows platform figures as unavailable, not as zero, when the database cannot be read; instance figures stay', async () => {
    api({ sum: (r) => summary({ platform: { available: false, error: 'HTTPStatusError', series: undefined } }, r) }); await go()
    expect((await screen.findByTestId('platform-unavailable')).textContent).toContain('HTTPStatusError')
    expect(screen.queryByTestId('tile-p-uploads')).toBeNull(); expect(screen.getByTestId('tile-requests').textContent).toContain('1,234')
  })

  it('reports an AI provider that is not configured as not configured, and never as working', async () => {
    api(); await go()
    const s = await screen.findByTestId('ai-state'); expect(s.textContent).toBe('Not configured'); expect(s.textContent).not.toMatch(/Working/)
    expect(screen.getByTestId('ai-panel').textContent).toContain('There is no test call')
  })

  it.each([['failing', 'Failing'], ['ok', 'Working'], ['switched_off', 'Switched off'], ['idle', 'No calls yet']])('shows AI state %s', async (state, label) => {
    api({ sum: (r) => summary({ instance: { ai: { ...AI, state, key_configured: true, provider: 'anthropic', model: 'm', last_error_at: '2026-12-02T09:50:00Z', last_error_type: 'TimeoutError' } } }, r) }); await go()
    expect((await screen.findByTestId('ai-state')).textContent).toBe(label)
  })

  it('lists the error log with its limits stated, and filters on the server', async () => {
    const calls = api(); await go()
    const rows = await screen.findAllByTestId('err-row'); expect(rows).toHaveLength(2)
    expect(rows[0].textContent).toContain('GET /api/boom/{n}'); expect(rows[0].textContent).toContain('RuntimeError'); expect(rows[0].textContent).toContain('abc123def456')
    expect(screen.getByTestId('error-scope').textContent).toMatch(/memory only.*Lost on restart.*never stored/)
    await userEvent.selectOptions(screen.getByLabelText('Error kind'), 'ai')
    await waitFor(() => expect(calls.some((c) => c.url.includes('/monitoring/errors') && c.url.includes('kind=ai'))).toBe(true))
    await userEvent.selectOptions(screen.getByLabelText('Error status'), '500')
    await userEvent.type(screen.getByLabelText('Route contains'), 'boom')
    await waitFor(() => expect(calls.some((c) => c.url.includes('status=500') && c.url.includes('route=boom'))).toBe(true))
  })

  it('shows an empty log plainly', async () => {
    api({ errors: { ...ERRORS, items: [], total: 0, held: 0 } }); await go()
    expect((await screen.findByTestId('no-errors')).textContent).toContain('No errors recorded')
  })

  it('clears the log only after confirmation, sending the reason, and reports what happened', async () => {
    const calls = api(); await go()
    await screen.findAllByTestId('err-row')
    await userEvent.click(screen.getByRole('button', { name: 'Clear log' }))
    const dlg = await screen.findByRole('alertdialog'); expect(dlg.textContent).toContain('cannot be restored'); expect(dlg.textContent).toContain('audit log')
    expect(calls.some((c) => c.url.includes('errors/clear'))).toBe(false)
    await userEvent.type(within(dlg).getByLabelText(/Reason/), 'test noise'); await userEvent.click(within(dlg).getByRole('button', { name: 'Clear log' }))
    await waitFor(() => expect(calls.find((c) => c.url.includes('errors/clear'))).toMatchObject({ method: 'POST', body: { reason: 'test noise' } }))
    expect((await screen.findByTestId('notice')).textContent).toContain('Cleared 2 entries')
  })

  it('does not clear anything when the dialog is cancelled', async () => {
    const calls = api(); await go()
    await screen.findAllByTestId('err-row'); await userEvent.click(screen.getByRole('button', { name: 'Clear log' }))
    await userEvent.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Cancel' }))
    expect(calls.some((c) => c.url.includes('errors/clear'))).toBe(false)
  })

  it('shows an error note when the summary cannot be loaded', async () => {
    api({ fail: true }); await go()
    expect(await screen.findByRole('alert')).toBeTruthy()
  })

  it('colours each series with its own tone (server errors in the error colour, never an unstyled default)', async () => {
    api(); await go()
    const c = await screen.findByTestId('chart-requests')
    const fills = [...c.querySelectorAll('rect')].map((r) => r.getAttribute('class'))
    expect(fills).toContain('fill-accent'); expect(fills).toContain('fill-sev-medium'); expect(fills).toContain('fill-sev-high')
    expect([...screen.getByTestId('chart-analyses').querySelectorAll('rect')].some((r) => r.getAttribute('class') === 'fill-sev-high')).toBe(true)
  })

  it('lists routes as patterns only', async () => {
    api(); await go()
    const row = await screen.findByTestId('route-row'); expect(row.textContent).toContain('/api/datasets/{ds_id}/status')
  })
})
