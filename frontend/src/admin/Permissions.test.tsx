import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fakeAuth, json, renderWithAuth } from '@/test/auth'
import AdminApp from './AdminApp'
import fixture from './permissions.fixture.json'

const BOSS = { id: 'u-boss', email: 'boss@example.com', full_name: 'Boss', role: 'admin' as const, super_admin: true }
const clone = () => JSON.parse(JSON.stringify(fixture))

function api(data: any = clone(), fail = false) {
  const calls: { method: string; url: string }[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push({ method: init?.method ?? 'GET', url: String(url) })
    const path = new URL(String(url), 'http://x').pathname.replace(/^.*\/api/, '')
    if (path === '/admin/permissions') return fail ? json({ error: { title: 'boom' } }, 500) : json(data)
    if (path.startsWith('/admin/overview')) return json({ error: { title: 'not under test' } }, 500)
    return json({ platform: { maintenance: { enabled: false } } })
  }))
  return calls
}
const go = async () => { renderWithAuth(<AdminApp />, fakeAuth({ status: 'signedIn', user: BOSS, userKey: 'u-boss' })); await userEvent.click(await screen.findByRole('link', { name: 'Roles & permissions' })); await screen.findByTestId('permissions-page') }
afterEach(() => { vi.unstubAllGlobals(); window.history.replaceState({}, '', '/') })
const cell = (cap: string, role: string) => screen.getByTestId(`cell-${cap}-${role}`)

describe('roles & permissions page', () => {
  it('shows all seven roles as columns, with global vs per-dataset labels', async () => {
    api(); await go()
    for (const r of ['super_admin', 'admin', 'client', 'owner', 'editor', 'viewer', 'anonymous']) expect(screen.getByTestId(`col-${r}`)).toBeTruthy()
    expect(screen.getByTestId('col-super_admin').textContent).toMatch(/global/); expect(screen.getByTestId('col-owner').textContent).toMatch(/this dataset/)
    for (const r of ['super_admin', 'admin', 'client', 'owner', 'editor', 'viewer']) expect(screen.getByTestId(`role-${r}`)).toBeTruthy()
    expect(screen.getByTestId('role-owner').textContent).toMatch(/One dataset only/); expect(screen.getByTestId('role-client').textContent).toMatch(/Global/)
  })

  it('renders verdicts exactly as the API says, as text (not colour alone)', async () => {
    api(); await go()
    expect(cell('ds_delete', 'owner').textContent).toBe('Allowed'); expect(cell('ds_delete', 'editor').textContent).toBe('Denied')
    expect(cell('ds_view', 'viewer').textContent).toBe('Allowed'); expect(cell('ds_view', 'super_admin').textContent).toBe('Denied')
    expect(cell('ds_ai', 'viewer').textContent).toBe('Denied'); expect(cell('ds_ai', 'editor').textContent).toBe('Conditional')
    expect(cell('au_view', 'super_admin').textContent).toBe('Allowed'); expect(cell('au_view', 'admin').textContent).toBe('Denied'); expect(cell('au_view', 'owner').textContent).toBe('Not applicable')
    expect(cell('promote_admin', 'super_admin').textContent).toBe('Denied')
    expect(cell('ds_view', 'super_admin').getAttribute('data-state')).toBe('no')
  })

  it('marks scope, status, conditions and database-only features', async () => {
    api(); await go()
    const row = (k: string) => screen.getByTestId(`cap-${k}`)
    expect(row('ds_view').getAttribute('data-scope')).toBe('dataset'); expect(row('au_view').getAttribute('data-scope')).toBe('platform')
    expect(within(row('ds_view')).getByTestId('scope-badge').textContent).toBe('Per dataset'); expect(within(row('au_view')).getByTestId('scope-badge').textContent).toBe('Global')
    expect(within(row('ds_ai')).getByTestId('conditions').textContent).toMatch(/AI Analyst switch/)
    expect(within(row('share_invite')).getByTestId('status-badge').textContent).toBe('Database only'); expect(within(row('promote_admin')).getByTestId('status-badge').textContent).toBe('Unavailable')
    expect(row('promote_admin').textContent).toMatch(/Command line/); expect(within(row('share_invite')).getByTestId('db-evidence').textContent).toMatch(/invitations_insert.*present in the database/)
    expect(row('ds_delete').textContent).toMatch(/Needs dataset role: owner or higher/)
  })

  it('filters by scope', async () => {
    api(); await go()
    await userEvent.click(screen.getByRole('button', { name: 'Per dataset' }))
    expect(screen.queryByTestId('cap-au_view')).toBeNull(); expect(screen.getByTestId('cap-ds_view')).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: 'Global' }))
    expect(screen.queryByTestId('cap-ds_view')).toBeNull(); expect(screen.getByTestId('cap-au_view')).toBeTruthy()
  })

  it('explains restrictions, account-wide conditions and external services', async () => {
    api(); await go()
    for (const k of ['pinned', 'cli_only', 'protected', 'no_contents', 'dataset_roles', 'self_service']) expect(screen.getByTestId(`restriction-${k}`)).toBeTruthy()
    expect(screen.getByTestId('restriction-cli_only').textContent).toMatch(/command-line only/i); expect(screen.getByTestId('restriction-pinned').textContent).toMatch(/SUPER_ADMIN_EMAIL/)
    for (const k of ['suspended', 'maintenance', 'google', 'registration']) expect(screen.getByTestId(`cond-${k}`)).toBeTruthy()
    for (const k of ['auth_settings', 'bucket', 'service_key']) expect(screen.getByTestId(`external-${k}`)).toBeTruthy()
  })

  it('is strictly read-only: no inputs, no forms, and only one GET is ever sent', async () => {
    const calls = api(); await go()
    const page = screen.getByTestId('permissions-page')
    expect(page.querySelectorAll('input, textarea, select, form').length).toBe(0)
    expect(within(page).queryAllByRole('checkbox').length).toBe(0)
    await userEvent.click(screen.getByRole('button', { name: 'Global' }))
    expect(calls.filter((c) => c.url.includes('permissions')).map((c) => c.method)).toEqual(['GET'])
    expect(calls.filter((c) => c.method !== 'GET')).toEqual([])
  })

  it('reports live database results and highlights a mismatch', async () => {
    const d = clone(); d.database.checks[2] = { ...d.database.checks[2], status: 'fail', observed: 'update: columns role, full_name' }
    api(d); await go()
    expect(screen.getByTestId('dbcheck-rls_all').getAttribute('data-status')).toBe('pass')
    const bad = screen.getByTestId(`dbcheck-${d.database.checks[2].key}`)
    expect(bad.getAttribute('data-status')).toBe('fail'); expect(bad.textContent).toMatch(/MISMATCH/); expect(bad.textContent).toMatch(/role, full_name/)
  })

  it('says plainly when the database could not be read, and shows no invented results', async () => {
    const d = clone(); d.database = { available: false, error: 'SupabaseError', checks: [], tables: [] }
    api(d); await go()
    expect(screen.getByTestId('db-unavailable').textContent).toMatch(/could not be read.*SupabaseError.*No results are shown/)
    expect(screen.queryAllByTestId(/^dbcheck-/).length).toBe(0)
  })

  it('flags a missing database rule and routes missing from the matrix', async () => {
    const d = clone(); d.capabilities.find((c: any) => c.key === 'share_invite').db_evidence[0].present = false; d.uncatalogued_routes = ['GET /api/brand-new']
    api(d); await go()
    expect(screen.getAllByTestId('db-evidence').map((e) => e.textContent).join(' ')).toMatch(/MISSING/); expect(screen.getByTestId('perm-uncatalogued').textContent).toMatch(/GET \/api\/brand-new/)
  })

  it('warns about extra admin accounts and about a missing pin', async () => {
    const d = clone(); d.admins = { available: true, admin_accounts: 2, pinned_configured: true, pinned_present: true, other_admins: [{ id: 'x', email: 'second@example.com', status: 'active' }] }
    api(d); await go()
    expect(screen.getByTestId('admins-census').textContent).toMatch(/second@example.com.*not the pinned account/)
  })

  it('shows an error state when the API fails and offers no stale matrix', async () => {
    api(undefined, true); renderWithAuth(<AdminApp />, fakeAuth({ status: 'signedIn', user: BOSS, userKey: 'u-boss' }))
    await userEvent.click(await screen.findByRole('link', { name: 'Roles & permissions' }))
    await waitFor(() => expect(screen.queryByTestId('perm-table')).toBeNull()); expect(await screen.findByText(/boom|wrong/i)).toBeTruthy()
  })

  it('adds a nav entry and leaves the other sections in place', async () => {
    api(); renderWithAuth(<AdminApp />, fakeAuth({ status: 'signedIn', user: BOSS, userKey: 'u-boss' }))
    const names = (await screen.findAllByRole('link')).map((a) => a.textContent)
    expect(names).toEqual(expect.arrayContaining(['Overview', 'Users', 'Datasets', 'Storage', 'Settings', 'Audit log', 'Monitoring', 'Roles & permissions']))
  })
})
