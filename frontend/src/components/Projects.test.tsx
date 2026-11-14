import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppProvider } from '@/lib/state'
import ProjectsList from './ProjectsList'

const P = (id: string, name: string, status = 'ready') => ({ id, name, status, rows: 1200, columns: 8, created_at: '2026-10-05T10:00:00Z', analyzed_at: '2026-10-05T10:01:00Z', analysis_version: 1, error: null, warnings: 0 })
let projects: ReturnType<typeof P>[]
let calls: string[]
let explainStatus = 200

const json = (b: unknown, s = 200) => Promise.resolve(new Response(JSON.stringify(b), { status: s, headers: { 'Content-Type': 'application/json' } }))

beforeEach(() => {
  projects = [P('a', 'sales.csv'), P('b', 'churn.csv')]; calls = []; explainStatus = 200
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'; const path = String(url).replace(/^\/api/, '')
    calls.push(`${method} ${path}`)
    if (path === '/config') return json({ ai: { enabled: false, provider: 'offline' }, limits: {} })
    if (path === '/projects') return json({ projects, count: projects.length })
    const del = path.match(/^\/projects\/(\w+)$/)
    if (del && method === 'DELETE') { projects = projects.filter((p) => p.id !== del[1]); return json({ deleted: del[1] }) }
    if (path.endsWith('/explain')) return explainStatus === 200
      ? json({ meaning: ['The mean (37.8) is close to the median (37).'], takeaway: 'Roughly symmetric.', caution: 'Describes this sample only.', evidence: [{ label: 'mean', value: '37.8' }], mode: 'rules' })
      : json({ error: { title: 'nope' } }, explainStatus)
    return json({})
  }))
  localStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

const wrap = (ui: React.ReactNode) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><AppProvider>{ui}</AppProvider></QueryClientProvider>)

describe('ProjectsList', () => {
  it('lists saved projects with size and status', async () => {
    wrap(<ProjectsList variant="page" />)
    const rows = await screen.findAllByTestId('project-row')
    expect(rows).toHaveLength(2)
    expect(within(rows[0]).getByText('sales.csv')).toBeTruthy()
    expect(within(rows[0]).getByText(/1,200 rows × 8 columns/)).toBeTruthy()
    expect(within(rows[0]).getByText('Ready')).toBeTruthy()
  })

  it('shows a helpful empty state when there are no projects', async () => {
    projects = []
    wrap(<ProjectsList variant="page" />)
    expect(await screen.findByText('No projects yet')).toBeTruthy()
    expect(screen.getByText(/Upload a dataset to create your first analysis/)).toBeTruthy()
  })

  it('hides the home variant when empty so the upload dropzone stays the focus', async () => {
    projects = []
    wrap(<ProjectsList variant="home" />)
    await waitFor(() => expect(calls).toContain('GET /projects'))
    expect(screen.queryByTestId('projects-empty')).toBeNull()
  })

  it('asks for confirmation before deleting and Cancel/Escape delete nothing', async () => {
    const user = userEvent.setup()
    wrap(<ProjectsList variant="page" />)
    await user.click(await screen.findByRole('button', { name: 'Delete sales.csv' }))
    expect(screen.getByRole('alertdialog')).toBeTruthy()
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('alertdialog')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Delete sales.csv' }))
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(calls.some((c) => c.startsWith('DELETE'))).toBe(false)
  })

  it('deleting removes only that project and clears a matching stored session', async () => {
    const user = userEvent.setup()
    localStorage.setItem('eda.session.dataset', JSON.stringify({ id: 'a', name: 'sales.csv', rows: 1200, columns: 8 }))
    wrap(<ProjectsList variant="page" />)
    await user.click(await screen.findByRole('button', { name: 'Delete sales.csv' }))
    await user.click(screen.getByRole('button', { name: 'Delete permanently' }))
    await waitFor(() => expect(screen.getAllByTestId('project-row')).toHaveLength(1))
    expect(screen.queryByText('sales.csv')).toBeNull()
    expect(screen.getByText('churn.csv')).toBeTruthy()
    expect(calls).toContain('DELETE /projects/a')
    expect(calls).not.toContain('DELETE /projects/b')
    expect(localStorage.getItem('eda.session.dataset')).toBeNull()
  })

  it('does not break the page when project history is unavailable', async () => {
    ;(fetch as any).mockImplementation(() => json({ error: { title: 'x' } }, 404))
    wrap(<ProjectsList variant="page" />)
    expect((await screen.findByRole('alert')).textContent).toMatch(/not available/i)
  })
})

