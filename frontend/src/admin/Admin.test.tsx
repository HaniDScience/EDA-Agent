import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from '@/App'
import AccountMenu from '@/components/AccountMenu'
import { fakeAuth, json, renderWithAuth } from '@/test/auth'
import AdminApp from './AdminApp'

const day = (i: number, n = 0) => ({ day: `2026-11-${String(i + 1).padStart(2, '0')}`, count: n })
const OVERVIEW = {
  online_timeout_seconds: 300,
  users: { total: 42, active: 40, suspended: 2, pending_deletion: 1, admins: 1, new_7d: 5, new_30d: 11, online_now: 3, seen_24h: 9, seen_7d: 20, seen_30d: 30, presence_tracked_since: '2026-11-20T10:00:00Z' },
  datasets: { total: 17, ready: 14, analyzing: 1, failed: 1, interrupted: 1, storage_bytes: 52_428_800, total_rows: 123456, new_7d: 4, shared: 3 },
  events_24h: 77,
  signups_by_day: Array.from({ length: 30 }, (_, i) => day(i, i === 29 ? 4 : 0)), uploads_by_day: Array.from({ length: 30 }, (_, i) => day(i, i % 2)),
  recent_activity: [{ id: 1, at: '2026-11-25T10:00:00Z', event: 'dataset.uploaded', actor_email: 'alice@example.com', target: { type: 'dataset', id: 'd1' } }],
  health: { status: 'ok', version: '1.0.0', auth_mode: 'supabase', ai_provider: 'offline',
    checks: { database: { status: 'ok', latency_ms: 12 }, storage: { status: 'ok', latency_ms: 30 } },
    instance: { uptime_seconds: 7300, memory_mb: 210.5 }, cache: { in_memory: 2, running_jobs: 1, capacity: 8 } },
}
const AUDIT = { items: [{ id: 5, at: '2026-11-25T10:00:00Z', action: 'users.suspend', actor: { id: 'a', email: 'boss@example.com' }, target: { type: 'user', id: 'u9' }, details: { before: { status: 'active' }, after: { status: 'suspended' } } }], has_more: true, offset: 0, limit: 25 }

const admin = { id: 'a', email: 'boss@example.com', full_name: 'Boss', role: 'admin' as const, super_admin: true }
const client = { id: 'c', email: 'alice@example.com', full_name: 'Alice', role: 'client' as const }
const signedIn = (user: typeof admin | typeof client) => fakeAuth({ status: 'signedIn', user, userKey: user.id })

function stubApi(routes: Record<string, unknown> = {}) {
  const calls: string[] = []
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    calls.push(String(url))
    const hit = Object.entries(routes).find(([k]) => String(url).includes(k))
    return hit ? json(hit[1]) : json({ error: { title: 'Not found', code: 'not_found' } }, 404)
  }))
  return calls
}
afterEach(() => { vi.unstubAllGlobals(); localStorage.clear(); window.history.replaceState({}, '', '/') })

describe('Admin overview', () => {
  it('shows the figures the API returned and where the presence numbers come from', async () => {
    stubApi({ '/admin/overview': OVERVIEW })
    renderWithAuth(<AdminApp />, signedIn(admin))
    await waitFor(() => expect(screen.getAllByTestId('tile').length).toBe(8))
    const tile = (name: string) => screen.getByText(name).parentElement!.textContent!
    expect(tile('Registered users')).toContain('42'); expect(tile('Registered users')).toContain('5 new in 7 days')
    expect(tile('Online now')).toContain('3'); expect(tile('Online now')).toContain('5 min')
    expect(tile('Total datasets')).toContain('17'); expect(tile('Completed analyses')).toContain('14')
    expect(tile('Storage consumed')).toContain('50'); expect(tile('Suspended users')).toContain('2')
    expect(screen.getByTestId('presence-note').textContent).toContain('Nov 20, 2026')
    expect(within(screen.getByTestId('recent-activity')).getByText('alice@example.com')).toBeTruthy()
    const h = screen.getByTestId('health').textContent!
    expect(h).toContain('All systems operational'); expect(h).toContain('OK · 12 ms'); expect(h).toContain('2h 1m'); expect(h).toContain('2 of 8')
  })

  it('says so plainly when no presence has been recorded, and when a dependency is failing', async () => {
    const o = { ...OVERVIEW, users: { ...OVERVIEW.users, presence_tracked_since: null, online_now: 0 }, recent_activity: [],
      health: { ...OVERVIEW.health, status: 'degraded', checks: { database: { status: 'ok', latency_ms: 5 }, storage: { status: 'error', latency_ms: 900, detail: 'ReadTimeout' } } } }
    stubApi({ '/admin/overview': o })
    renderWithAuth(<AdminApp />, signedIn(admin))
    await waitFor(() => screen.getByTestId('presence-note'))
    expect(screen.getByTestId('presence-note').textContent).toContain('No presence has been recorded yet')
    expect(screen.getByTestId('health').textContent).toContain('Failing (ReadTimeout)')
    expect(screen.getByText('No activity recorded yet.')).toBeTruthy()
  })

  it('shows an error, not zeros, when the API refuses', async () => {
    stubApi({})
    renderWithAuth(<AdminApp />, signedIn(admin))
    await waitFor(() => expect(screen.getByRole('alert')).toBeTruthy())
    expect(screen.queryAllByTestId('tile').length).toBe(0)
  })
})

describe('Audit log page', () => {
  it('lists entries, sends filters to the API and pages with offset', async () => {
    const calls = stubApi({ '/admin/overview': OVERVIEW, '/admin/audit': AUDIT })
    renderWithAuth(<AdminApp />, signedIn(admin))
    await userEvent.click(await screen.findByRole('link', { name: 'Audit log' }))
    const row = await screen.findByTestId('audit-row')
    expect(row.textContent).toContain('users.suspend'); expect(row.textContent).toContain('boss@example.com'); expect(row.textContent).toContain('"suspended"')
    expect(window.location.pathname).toBe('/admin/audit')
    await userEvent.type(screen.getByLabelText('Action'), 'users')
    await waitFor(() => expect(calls.some((c) => c.includes('action=users'))).toBe(true))
    await userEvent.click(screen.getByRole('button', { name: 'Older' }))
    await waitFor(() => expect(calls.some((c) => c.includes('offset=25'))).toBe(true))
  })
  it('has an empty state', async () => {
    stubApi({ '/admin/overview': OVERVIEW, '/admin/audit': { items: [], has_more: false, offset: 0, limit: 25 } })
    renderWithAuth(<AdminApp />, signedIn(admin))
    await userEvent.click(await screen.findByRole('link', { name: 'Audit log' }))
    expect((await screen.findByTestId('audit-empty')).textContent).toContain('No administrative actions recorded yet')
  })
})

describe('who can see the admin area', () => {
  it('the account menu offers the Admin panel only to the super admin', async () => {
    const { unmount } = renderWithAuth(<AccountMenu />, signedIn(client))
    await userEvent.click(screen.getByRole('button', { name: /Account/ }))
    expect(screen.queryByRole('link', { name: /Admin panel/ })).toBeNull()
    unmount()
    renderWithAuth(<AccountMenu />, signedIn(admin))
    await userEvent.click(screen.getByRole('button', { name: /Account/ }))
    expect(screen.getByRole('link', { name: /Admin panel/ }).getAttribute('href')).toBe('/admin')
  })

  it('opening /admin as an ordinary client draws the normal app, sends no admin request and resets the URL', async () => {
    const calls = stubApi({})
    window.history.pushState({}, '', '/admin')
    renderWithAuth(<App />, signedIn(client))
    await waitFor(() => expect(window.location.pathname).toBe('/'))
    expect(screen.queryByTestId('admin-app')).toBeNull()
    expect(calls.some((c) => c.includes('/admin/'))).toBe(false)
  })

  it('a signed-in administrator who is not THE super admin gets the normal app too', async () => {
    stubApi({})
    window.history.pushState({}, '', '/admin')
    renderWithAuth(<App />, signedIn({ ...admin, super_admin: false } as typeof admin))
    await waitFor(() => expect(window.location.pathname).toBe('/'))
    expect(screen.queryByTestId('admin-app')).toBeNull()
  })

  it('the super admin at /admin gets the panel', async () => {
    stubApi({ '/admin/overview': OVERVIEW })
    window.history.pushState({}, '', '/admin')
    renderWithAuth(<App />, signedIn(admin))
    expect(await screen.findByTestId('admin-app')).toBeTruthy()
  })

  it('local mode has no admin panel', async () => {
    stubApi({})
    window.history.pushState({}, '', '/admin')
    renderWithAuth(<App />, fakeAuth({ status: 'local', userKey: 'local' }))
    await waitFor(() => expect(window.location.pathname).toBe('/'))
    expect(screen.queryByTestId('admin-app')).toBeNull()
  })
})
