import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fakeAuth, json, renderWithAuth } from '@/test/auth'
import AdminApp from './AdminApp'

const MB = 1048576
const overview = (over: Record<string, unknown> = {}, provider: Record<string, unknown> = {}) => ({
  usage: { used_bytes: 12 * MB, dataset_count: 4, users_total: 6, users_consuming: 3, average_per_consuming_user_bytes: 4 * MB, average_per_user_bytes: 2 * MB },
  quotas: { default_quota_bytes: 2000 * MB, users_with_individual_quota: 1, users_unlimited: 0, allocated_bytes: 12000 * MB, users_at_limit: 1, users_near_limit: 2 },
  limits: { configured: { default_quota_bytes: 2000 * MB, max_upload_bytes: 200 * MB, note: 'x' },
            provider: { declared_capacity_bytes: null, measured: false, over_allocated: false, note: 'Supabase does not report your plan’s capacity to this app.', ...provider } },
  growth: Array.from({ length: 30 }, (_, i) => ({ day: `2026-03-${String(i + 1).padStart(2, '0')}`, cumulative_bytes: i * MB, uploaded_bytes: MB })),
  basis: 'Storage is counted as the uploaded file size of each dataset.', ...over,
})
const user = (over: Record<string, unknown> = {}) => ({ id: 'u-alice', email: 'alice@example.com', full_name: 'Alice', status: 'active', state: 'active', dataset_count: 2, used_bytes: 8 * MB,
  individual_quota_bytes: null, effective_quota_bytes: 10 * MB, quota_source: 'default', percent_used: 80, at_limit: false, ...over })
const dataset = (over: Record<string, unknown> = {}) => ({ id: 'd1', name: 'big.csv', size_bytes: 6 * MB, rows: 10, columns: 3, status: 'ready', created_at: '2026-02-03T00:00:00Z', owner: { id: 'u-alice', email: 'alice@example.com', name: null }, shares: { viewers: 0, editors: 0 }, ...over })
const BOSS = { id: 'u-boss', email: 'boss@example.com', full_name: 'Boss', role: 'admin' as const, super_admin: true }

function api(opts: { ov?: any; users?: any[]; datasets?: any[]; put?: (path: string, body: any) => Response } = {}) {
  const calls: { method: string; url: string; body?: any }[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ method, url: String(url), body })
    const path = String(url).replace(/^.*\/api/, '')
    if (method === 'PUT') return Promise.resolve(opts.put ? opts.put(path, body) : new Response(JSON.stringify({ ...user(), over_quota: false }), { status: 200 }))
    if (path.startsWith('/admin/storage/overview')) return json(opts.ov ?? overview())
    const one = path.match(/^\/admin\/storage\/users\/([^/?]+)$/)
    if (one) return json((opts.users ?? [user()]).find((x) => x.id === one[1]) ?? { error: { title: 'Not found' } }, 200)
    if (path.startsWith('/admin/storage/users')) { const items = opts.users ?? [user()]; return json({ total: items.length, total_used_bytes: 8 * MB, items, limit: 25, offset: 0 }) }
    if (path.startsWith('/admin/datasets')) { const items = opts.datasets ?? [dataset()]; return json({ total: items.length, total_bytes: 6 * MB, items, limit: 25, offset: 0 }) }
    if (path.startsWith('/admin/overview')) return json({ error: { title: 'not under test' } }, 500)
    return json({})
  }))
  return calls
}
const go = async () => { renderWithAuth(<AdminApp />, fakeAuth({ status: 'signedIn', user: BOSS, userKey: 'u-boss' })); await userEvent.click(await screen.findByRole('link', { name: 'Storage' })) }
afterEach(() => { vi.unstubAllGlobals(); window.history.replaceState({}, '', '/') })

describe('storage overview', () => {
  it('shows real totals, averages and growth, and the basis for the numbers', async () => {
    api(); await go()
    const tiles = (await screen.findAllByTestId('tile')).map((t) => t.textContent!)
    expect(tiles[0]).toContain('12.0 MB'); expect(tiles[0]).toContain('4 datasets')
    expect(tiles[1]).toContain('3 of 6'); expect(tiles[2]).toContain('4.0 MB'); expect(tiles[3]).toContain('1 / 2')
    expect(screen.getByTestId('growth')).toBeTruthy()
    expect(screen.getByTestId('basis').textContent).toContain('uploaded file size')
  })

  it('keeps limits you configured visibly apart from provider capacity, which is labelled as not measured', async () => {
    api(); await go()
    const cfg = await screen.findByTestId('limits-configured'), prov = screen.getByTestId('limits-provider')
    expect(cfg.textContent).toContain('Limits you configured'); expect(cfg.textContent).toContain('2.0 GB')
    expect(prov.textContent).toContain('not declared'); expect(prov.textContent).toContain('PROVIDER_STORAGE_CAPACITY_MB')
    expect(screen.queryByTestId('over-allocated')).toBeNull()
  })

  it('labels a declared capacity as declared, not measured, and warns when quotas promise more than it', async () => {
    api({ ov: overview({}, { declared_capacity_bytes: 1000 * MB, over_allocated: true }) }); await go()
    const prov = await screen.findByTestId('limits-provider')
    expect(prov.textContent).toContain('declared by you, not measured'); expect(prov.textContent).toContain('1000.0 MB')
    expect(screen.getByTestId('over-allocated')).toBeTruthy()
  })
})

describe('per-user storage and quotas', () => {
  it('lists email, status, used, quota, source and percentage', async () => {
    api({ users: [user(), user({ id: 'u-bob', email: 'bob@example.com', state: 'suspended', used_bytes: 0, effective_quota_bytes: null, quota_source: 'unlimited', percent_used: null })] }); await go()
    const rows = await screen.findAllByTestId('storage-user-row')
    expect(rows[0].textContent).toContain('alice@example.com'); expect(rows[0].textContent).toContain('Active'); expect(rows[0].textContent).toContain('8.0 MB'); expect(rows[0].textContent).toContain('10.0 MB'); expect(rows[0].textContent).toContain('default'); expect(rows[0].textContent).toContain('80%')
    expect(rows[1].textContent).toContain('Suspended'); expect(rows[1].textContent).toContain('No limit')
    expect(screen.getByTestId('storage-users-count').textContent).toBe('Showing 1–2 of 2 · 8.0 MB used')
  })

  it('sends search, account, usage and sort filters to the API', async () => {
    const calls = api(); await go(); await screen.findAllByTestId('storage-user-row')
    await userEvent.type(screen.getByLabelText('Search'), 'ali')
    await waitFor(() => expect(calls.some((c) => c.url.includes('search=ali'))).toBe(true))
    await userEvent.selectOptions(screen.getByLabelText('Account'), 'suspended'); await userEvent.selectOptions(screen.getByLabelText('Usage'), 'at_limit'); await userEvent.selectOptions(screen.getByLabelText('Sort'), 'percent_desc')
    await waitFor(() => expect(calls.some((c) => /state=suspended/.test(c.url) && /usage=at_limit/.test(c.url) && /sort=percent_desc/.test(c.url) && /offset=0/.test(c.url))).toBe(true))
  })

  it('changes an individual quota with a reason and reports the result', async () => {
    const calls = api(); await go(); await screen.findAllByTestId('storage-user-row')
    await userEvent.click(screen.getByRole('button', { name: 'Change quota for alice@example.com' }))
    const dlg = screen.getByRole('alertdialog'); const save = within(dlg).getByRole('button', { name: 'Save quota' })
    expect((save as HTMLButtonElement).disabled).toBe(true)
    await userEvent.type(within(dlg).getByLabelText(/^Quota/), '50'); await userEvent.type(within(dlg).getByLabelText(/Reason/), 'asked nicely')
    await userEvent.click(save)
    await waitFor(() => expect(calls.find((c) => c.method === 'PUT')).toMatchObject({ url: expect.stringContaining('/admin/storage/users/u-alice/quota'), body: { quota_mb: 50, reason: 'asked nicely' } }))
    expect((await screen.findByTestId('notice')).textContent).toContain('quota set to 50 MB')
  })

  it('warns when the new quota is below current use, and rejects non-numbers', async () => {
    api(); await go(); await screen.findAllByTestId('storage-user-row')
    await userEvent.click(screen.getByRole('button', { name: 'Change quota for alice@example.com' }))
    const dlg = screen.getByRole('alertdialog'); const input = within(dlg).getByLabelText(/^Quota/)
    await userEvent.type(input, '2'); expect(screen.getByTestId('lowering-note').textContent).toContain('data is kept')
    await userEvent.clear(input); await userEvent.type(input, '2.5'); expect((within(dlg).getByRole('button', { name: 'Save quota' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('can return a user to the default quota (null) and shows a server refusal in the dialog', async () => {
    const calls = api({ users: [user({ individual_quota_bytes: 5 * MB, effective_quota_bytes: 5 * MB, quota_source: 'individual' })], put: () => new Response(JSON.stringify({ error: { title: 'The quota must be a whole number of MB' } }), { status: 422 }) })
    await go(); await screen.findAllByTestId('storage-user-row')
    await userEvent.click(screen.getByRole('button', { name: 'Change quota for alice@example.com' }))
    await userEvent.click(screen.getByRole('button', { name: 'Use the platform default instead' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'PUT')?.body.quota_mb).toBeNull())
    expect((await screen.findByRole('alert')).textContent).toContain('whole number')
  })
})

describe('default quota', () => {
  it('explains who it applies to, then saves', async () => {
    const calls = api(); await go(); await screen.findByTestId('limits-configured')
    await userEvent.click(screen.getByRole('button', { name: 'Change default quota…' }))
    const dlg = screen.getByRole('alertdialog'); expect(dlg.textContent).toContain('every user who has no individual quota')
    await userEvent.type(within(dlg).getByLabelText(/New default/), '1000'); await userEvent.click(within(dlg).getByRole('button', { name: 'Save default quota' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'PUT')).toMatchObject({ url: expect.stringContaining('/admin/storage/default-quota'), body: { quota_mb: 1000, reason: null } }))
    expect((await screen.findByTestId('notice')).textContent).toContain('Default quota is now 1,000 MB')
  })
})

describe('storage by dataset', () => {
  it('lists datasets largest first with owner and size, and sends filters', async () => {
    const calls = api(); await go(); await screen.findAllByTestId('storage-user-row')
    await userEvent.click(screen.getByRole('tab', { name: 'By dataset' }))
    const rows = await screen.findAllByTestId('storage-dataset-row')
    expect(rows[0].textContent).toContain('big.csv'); expect(rows[0].textContent).toContain('alice@example.com'); expect(rows[0].textContent).toContain('6.0 MB'); expect(rows[0].textContent).toContain('100%')
    expect(calls.some((c) => /\/admin\/datasets\?/.test(c.url) && /sort=size_desc/.test(c.url))).toBe(true)
    await userEvent.selectOptions(screen.getByLabelText('Status'), 'failed'); await userEvent.selectOptions(screen.getByLabelText('Sort'), 'owner_asc')
    await waitFor(() => expect(calls.some((c) => /status=failed/.test(c.url) && /sort=owner_asc/.test(c.url))).toBe(true))
  })
})
