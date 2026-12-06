import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fakeAuth, json, renderWithAuth } from '@/test/auth'
import AdminApp from './AdminApp'

const mk = (over: Record<string, unknown> = {}) => ({
  id: 'u-alice', email: 'alice@example.com', full_name: 'Alice Test', role: 'client', status: 'active', state: 'active', created_at: '2026-01-02T00:00:00Z',
  last_seen_at: null, last_meaningful_at: null, suspended_at: null, suspended_reason: null, deletion_requested_at: null, deletion_scheduled_for: null,
  storage_quota_bytes: null, dataset_count: 2, storage_bytes: 1048576, shared_with_me: 1, ...over,
})
const BOSS = { id: 'u-boss', email: 'boss@example.com', full_name: 'Boss', role: 'admin' as const, super_admin: true }
const auth = () => fakeAuth({ status: 'signedIn', user: BOSS, userKey: 'u-boss' })

function api(users: Record<string, unknown>[], onPost?: (path: string, body: any) => Response | Promise<Response>) {
  const calls: { method: string; url: string; body?: any }[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ method, url: String(url), body })
    const path = String(url).replace(/^.*\/api/, '')
    if (method === 'POST' && onPost) return Promise.resolve(onPost(path, body))
    if (path.startsWith('/admin/overview')) return json({ error: { title: 'not under test' } }, 500)
    if (path.startsWith('/admin/audit')) return json({ items: [], has_more: false, offset: 0, limit: 10 })
    const one = path.match(/^\/admin\/users\/([^/?]+)$/)
    if (one) { const u = users.find((x) => x.id === one[1]); return u ? json(u) : json({ error: { title: 'Not found' } }, 404) }
    if (path.startsWith('/admin/users')) return json({ total: users.length, items: users, limit: 25, offset: 0 })
    return json({})
  }))
  return calls
}
const go = async () => { renderWithAuth(<AdminApp />, auth()); await userEvent.click(await screen.findByRole('link', { name: 'Users' })) }
afterEach(() => { vi.unstubAllGlobals(); window.history.replaceState({}, '', '/') })

describe('user list', () => {
  it('shows each user with role, status, registration, last activity, datasets and storage', async () => {
    api([mk(), mk({ id: 'u-bob', email: 'bob@example.com', full_name: null, role: 'admin', state: 'suspended', last_seen_at: new Date().toISOString(), dataset_count: 0, storage_bytes: 0 })])
    await go()
    const rows = await screen.findAllByTestId('user-row')
    expect(rows).toHaveLength(2)
    expect(rows[0].textContent).toContain('alice@example.com'); expect(rows[0].textContent).toContain('Client'); expect(rows[0].textContent).toContain('Active')
    expect(rows[0].textContent).toContain('Jan 2, 2026'); expect(rows[0].textContent).toContain('Never'); expect(rows[0].textContent).toContain('1.0 MB')
    expect(rows[1].textContent).toContain('Administrator'); expect(rows[1].textContent).toContain('Suspended'); expect(rows[1].textContent).toContain('just now')
    expect(screen.getByTestId('users-count').textContent).toBe('Showing 1–2 of 2')
  })

  it('sends search, role, status and sort to the API and starts again from the first page', async () => {
    const calls = api([mk()])
    await go(); await screen.findAllByTestId('user-row')
    await userEvent.type(screen.getByLabelText('Search'), 'ali')
    await waitFor(() => expect(calls.some((c) => c.url.includes('search=ali'))).toBe(true))
    await userEvent.selectOptions(screen.getByLabelText('Role'), 'admin')
    await userEvent.selectOptions(screen.getByLabelText('Status'), 'pending_deletion')
    await userEvent.selectOptions(screen.getByLabelText('Sort'), 'storage_desc')
    await waitFor(() => expect(calls.some((c) => /role=admin/.test(c.url) && /status=pending_deletion/.test(c.url) && /sort=storage_desc/.test(c.url) && /offset=0/.test(c.url))).toBe(true))
  })

  it('has an empty state for filters that match nobody', async () => {
    api([])
    await go()
    expect((await screen.findByTestId('users-empty')).textContent).toContain('No users yet')
  })
})

describe('user detail and actions', () => {
  const open = async () => { await go(); await userEvent.click(await screen.findByRole('button', { name: 'Open alice@example.com' })) }

  it('shows account details and only counts for data (no dataset names)', async () => {
    api([mk({ last_seen_at: '2026-11-20T10:00:00Z', last_meaningful_at: '2026-11-19T09:00:00Z' })])
    await open()
    const f = (await screen.findByTestId('user-fields')).textContent!
    for (const t of ['Registered', 'Jan 2, 2026', 'Last active', 'Nov 20, 2026', 'Datasets owned2', 'Storage used1.0 MB', 'Shared with them1', 'Platform default']) expect(f).toContain(t)
    expect(screen.getByText(/Only counts and sizes are shown here/)).toBeTruthy()
  })

  it('offers actions that fit the account state, and never an administrator grant', async () => {
    for (const [over, want, notWant] of [
      [{}, ['Suspend…', 'Delete account…'], ['Reactivate…', 'Cancel deletion…']],
      [{ state: 'suspended' }, ['Reactivate…', 'Delete account…'], ['Suspend…', 'Cancel deletion…']],
      [{ state: 'pending_deletion', deletion_scheduled_for: new Date(Date.now() + 10 * 86400000).toISOString() }, ['Cancel deletion…'], ['Delete account…', 'Suspend…', 'Reactivate…']],
    ] as const) {
      api([mk(over)])
      const { unmount } = renderWithAuth(<AdminApp />, auth())
      await userEvent.click(await screen.findByRole('link', { name: 'Users' }))
      await userEvent.click(await screen.findByRole('button', { name: 'Open alice@example.com' }))
      await screen.findByTestId('user-fields')
      for (const w of want) expect(screen.getByRole('button', { name: w })).toBeTruthy()
      for (const n of notWant) expect(screen.queryByRole('button', { name: n })).toBeNull()
      expect(screen.queryByRole('button', { name: /make.*admin|grant|promote/i })).toBeNull()
      unmount(); vi.unstubAllGlobals(); window.history.replaceState({}, '', '/')
    }
  })

  it('shows the deletion banner with the purge date and days left', async () => {
    api([mk({ state: 'pending_deletion', status: 'suspended', deletion_scheduled_for: new Date(Date.now() + 29.5 * 86400000).toISOString() })])
    await open()
    const b = (await screen.findByTestId('deletion-banner')).textContent!
    expect(b).toContain('permanent deletion'); expect(b).toMatch(/30 days left/)
  })

  it('an administrator account can lose admin access but the panel has no way to grant it', async () => {
    api([mk({ role: 'admin' })])
    await open()
    expect(await screen.findByRole('button', { name: 'Remove administrator access…' })).toBeTruthy()
  })

  it('your own account has no actions', async () => {
    api([mk({ id: 'u-boss', email: 'boss@example.com', role: 'admin' })])
    await go(); await userEvent.click(await screen.findByRole('button', { name: 'Open boss@example.com' }))
    expect((await screen.findByTestId('self-note')).textContent).toContain('your own account')
    expect(screen.queryByRole('button', { name: /Suspend|Delete|Reactivate|Remove administrator/ })).toBeNull()
  })

  it('suspending asks first, sends the reason, and shows the new state', async () => {
    const calls = api([mk()], (path) => (path.endsWith('/suspend') ? json(mk({ state: 'suspended', status: 'suspended', suspended_reason: 'spam' })) : json({})))
    await open()
    await userEvent.click(await screen.findByRole('button', { name: 'Suspend…' }))
    expect(calls.some((c) => c.method === 'POST')).toBe(false)               // nothing happens until confirmed
    await userEvent.type(screen.getByLabelText(/Reason/), 'spam')
    await userEvent.click(screen.getByRole('button', { name: 'Suspend account' }))
    expect((await screen.findByTestId('notice')).textContent).toContain('Access ended immediately')
    expect(calls.find((c) => c.method === 'POST')).toMatchObject({ url: expect.stringContaining('/admin/users/u-alice/suspend'), body: { reason: 'spam' } })
    expect(screen.getByRole('button', { name: 'Reactivate…' })).toBeTruthy()
  })

  it('cancel in the dialog does nothing', async () => {
    const calls = api([mk()])
    await open()
    await userEvent.click(await screen.findByRole('button', { name: 'Suspend…' }))
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('alertdialog')).toBeNull(); expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('deleting needs the exact email typed, mentions the 30-day grace period, and sends the confirmation', async () => {
    const calls = api([mk()], (path) => (path.endsWith('/delete') ? json(mk({ state: 'pending_deletion', status: 'suspended', deletion_scheduled_for: new Date(Date.now() + 30 * 86400000).toISOString() })) : json({})))
    await open()
    await userEvent.click(await screen.findByRole('button', { name: 'Delete account…' }))
    const dlg = screen.getByRole('alertdialog')
    expect(dlg.textContent).toContain('30-day grace period'); expect(dlg.textContent).toContain('2 datasets')
    const confirm = within(dlg).getByRole('button', { name: 'Delete account' }) as HTMLButtonElement
    expect(confirm.disabled).toBe(true)
    await userEvent.type(within(dlg).getByRole('textbox'), 'alice@exampl')
    expect(confirm.disabled).toBe(true)
    await userEvent.type(within(dlg).getByRole('textbox'), 'e.com')
    expect(confirm.disabled).toBe(false)
    await userEvent.click(confirm)
    expect((await screen.findByTestId('notice')).textContent).toContain('Deletion scheduled')
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ confirm_email: 'alice@example.com' })
    expect(screen.getByTestId('deletion-banner')).toBeTruthy()
  })

  it('shows the server’s reason when an action is refused and keeps the dialog open', async () => {
    api([mk()], () => json({ error: { title: 'The account changed while you were working', detail: 'Reload.' } }, 409))
    await open()
    await userEvent.click(await screen.findByRole('button', { name: 'Suspend…' }))
    await userEvent.click(screen.getByRole('button', { name: 'Suspend account' }))
    expect((await screen.findByRole('alert')).textContent).toContain('changed while you were working')
    expect(screen.getByRole('alertdialog')).toBeTruthy()
  })
})
