import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fakeAuth, json, renderWithAuth } from '@/test/auth'
import AdminApp from './AdminApp'

const mk = (over: Record<string, unknown> = {}) => ({
  id: 'd1', name: 'salaries.csv', file_type: 'csv', size_bytes: 1048576, rows: 1200, columns: 8, status: 'ready', created_at: '2026-02-03T00:00:00Z', analyzed_at: '2026-02-03T00:01:00Z',
  analysis_version: 3, sample_size: null, error_title: null, owner: { id: 'u-alice', email: 'alice@example.com', name: 'Alice' }, shares: { viewers: 2, editors: 1 }, ...over,
})
const BOSS = { id: 'u-boss', email: 'boss@example.com', full_name: 'Boss', role: 'admin' as const, super_admin: true }
const auth = () => fakeAuth({ status: 'signedIn', user: BOSS, userKey: 'u-boss' })

function api(items: Record<string, unknown>[], onDelete?: (path: string, body: any) => Response) {
  const calls: { method: string; url: string; body?: any }[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ method, url: String(url), body })
    const path = String(url).replace(/^.*\/api/, '')
    if (method === 'DELETE') return Promise.resolve(onDelete ? onDelete(path, body) : new Response(JSON.stringify({ deleted: true, id: 'd1', freed_bytes: 1048576 }), { status: 200 }))
    if (path.startsWith('/admin/overview')) return json({ error: { title: 'not under test' } }, 500)
    if (path.startsWith('/admin/audit')) return json({ items: [], has_more: false, offset: 0, limit: 10 })
    const one = path.match(/^\/admin\/datasets\/([^/?]+)$/)
    if (one) { const d = items.find((x) => x.id === one[1]); return d ? json(d) : json({ error: { title: 'Not found' } }, 404) }
    if (path.startsWith('/admin/datasets')) return json({ total: items.length, total_bytes: 3145728, items, limit: 25, offset: 0 })
    return json({})
  }))
  return calls
}
const go = async () => { renderWithAuth(<AdminApp />, auth()); await userEvent.click(await screen.findByRole('link', { name: 'Datasets' })) }
afterEach(() => { vi.unstubAllGlobals(); window.history.replaceState({}, '', '/') })

describe('dataset list', () => {
  it('shows owner, file, date, size, rows, columns and status, and the total size', async () => {
    api([mk(), mk({ id: 'd2', name: 'bad.csv', status: 'failed', rows: null, columns: null, owner: { id: 'u-bob', email: 'bob@example.com', name: null } })])
    await go()
    const rows = await screen.findAllByTestId('dataset-row')
    expect(rows).toHaveLength(2)
    for (const t of ['salaries.csv', 'alice@example.com', 'Feb 3, 2026', '1.0 MB', '1,200', 'Ready']) expect(rows[0].textContent).toContain(t)
    expect(rows[1].textContent).toContain('Failed'); expect(rows[1].textContent).toContain('—')
    expect(screen.getByTestId('datasets-count').textContent).toBe('Showing 1–2 of 2 · 3.0 MB total')
  })

  it('sends search, status and sort to the API', async () => {
    const calls = api([mk()])
    await go(); await screen.findAllByTestId('dataset-row')
    await userEvent.type(screen.getByLabelText('Search'), 'sal')
    await waitFor(() => expect(calls.some((c) => c.url.includes('search=sal'))).toBe(true))
    await userEvent.selectOptions(screen.getByLabelText('Status'), 'failed')
    await userEvent.selectOptions(screen.getByLabelText('Sort'), 'size_desc')
    await waitFor(() => expect(calls.some((c) => /status=failed/.test(c.url) && /sort=size_desc/.test(c.url) && /offset=0/.test(c.url))).toBe(true))
  })

  it('filters to one owner from the address and offers a way back', async () => {
    window.history.replaceState({}, '', '/admin/datasets?owner=u-alice')
    const calls = api([mk()])
    renderWithAuth(<AdminApp />, auth())
    await screen.findByTestId('owner-filter')
    await waitFor(() => expect(calls.some((c) => c.url.includes('owner=u-alice'))).toBe(true))
  })

  it('has an empty state', async () => {
    api([]); await go()
    expect((await screen.findByTestId('datasets-empty')).textContent).toContain('No datasets')
  })
})

describe('dataset detail and deletion', () => {
  const open = async () => { await go(); await userEvent.click(await screen.findByRole('button', { name: 'Open salaries.csv' })) }

  it('shows metadata and share counts but nothing from inside the file', async () => {
    api([mk()]); await open()
    const f = await screen.findByTestId('dataset-fields')
    for (const t of ['1,200', 'csv', '2 viewers, 1 editor']) expect(f.textContent).toContain(t)
    expect(screen.getByText(/Metadata only/)).toBeTruthy()
  })

  it('needs the exact file name before delete is enabled, sends it with the reason, and returns to the list with a notice', async () => {
    const calls = api([mk()]); await open()
    await userEvent.click(await screen.findByRole('button', { name: 'Delete dataset…' }))
    const dlg = screen.getByRole('alertdialog')
    const btn = within(dlg).getByRole('button', { name: 'Delete permanently' })
    expect((btn as HTMLButtonElement).disabled).toBe(true)
    await userEvent.type(within(dlg).getByLabelText(/Type/), 'wrong.csv')
    expect((btn as HTMLButtonElement).disabled).toBe(true)
    await userEvent.clear(within(dlg).getByLabelText(/Type/)); await userEvent.type(within(dlg).getByLabelText(/Type/), 'salaries.csv')
    await userEvent.type(within(dlg).getByLabelText(/Reason/), 'policy')
    await userEvent.click(btn)
    await waitFor(() => expect(calls.find((c) => c.method === 'DELETE')?.body).toEqual({ confirm_name: 'salaries.csv', reason: 'policy' }))
    expect((await screen.findByTestId('notice')).textContent).toContain('Deleted “salaries.csv”')
  })

  it('shows the server’s refusal and keeps the dialog open', async () => {
    api([mk()], () => new Response(JSON.stringify({ error: { title: 'The dataset’s files could not be deleted', detail: 'Try again.' } }), { status: 502 }))
    await open()
    await userEvent.click(await screen.findByRole('button', { name: 'Delete dataset…' }))
    await userEvent.type(screen.getByLabelText(/Type/), 'salaries.csv')
    await userEvent.click(screen.getByRole('button', { name: 'Delete permanently' }))
    expect((await screen.findByRole('alert')).textContent).toContain('could not be deleted')
    expect(screen.getByRole('alertdialog')).toBeTruthy()
  })
})
