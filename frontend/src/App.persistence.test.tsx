import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { AppProvider } from './lib/state'
import { DATASET_KEY, VIEW_KEY } from './lib/session'

// Replace the heavy dashboard pages with stubs; the shell, state, upload flow and persistence are real.
const PAGE_MODULES = ['Overview', 'Quality', 'Variables', 'Distributions', 'Numerical', 'Categorical', 'Relationships', 'Correlations', 'Outliers', 'Anomalies', 'TimeSeries', 'Insights', 'Analyst', 'Report']
vi.mock('@/pages/Overview', async () => ({ default: (await import('@/test/stubs')).makeStub('overview') }))
vi.mock('@/pages/Quality', async () => ({ default: (await import('@/test/stubs')).makeStub('quality') }))
vi.mock('@/pages/Variables', async () => ({ default: (await import('@/test/stubs')).makeStub('variables') }))
vi.mock('@/pages/Distributions', async () => ({ default: (await import('@/test/stubs')).makeStub('distributions') }))
vi.mock('@/pages/Numerical', async () => ({ default: (await import('@/test/stubs')).makeStub('numerical') }))
vi.mock('@/pages/Categorical', async () => ({ default: (await import('@/test/stubs')).makeStub('categorical') }))
vi.mock('@/pages/Relationships', async () => ({ default: (await import('@/test/stubs')).makeStub('relationships') }))
vi.mock('@/pages/Correlations', async () => ({ default: (await import('@/test/stubs')).makeStub('correlations') }))
vi.mock('@/pages/Outliers', async () => ({ default: (await import('@/test/stubs')).makeStub('outliers') }))
vi.mock('@/pages/Anomalies', async () => ({ default: (await import('@/test/stubs')).makeStub('anomalies') }))
vi.mock('@/pages/TimeSeries', async () => ({ default: (await import('@/test/stubs')).makeStub('timeseries') }))
vi.mock('@/pages/Insights', async () => ({ default: (await import('@/test/stubs')).makeStub('insights') }))
vi.mock('@/pages/Analyst', async () => ({ default: (await import('@/test/stubs')).makeStub('analyst') }))
vi.mock('@/pages/Report', async () => ({ default: (await import('@/test/stubs')).makeStub('report') }))
void PAGE_MODULES

const DS = { id: 'ds1', name: 'demo.csv', rows: 10, columns: 3 }
const BUNDLE = { dataset: { rows: 10, total_rows: 10, filtered: false }, sampling: { sampled: false }, timeseries: { active: true } }

interface Backend { datasetStatus: number; analysisStatus: string; calls: string[] }
let backend: Backend

function json(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }))
}
const notFound = { error: { code: 'dataset_not_found', title: 'Dataset not found', detail: 'It expired or the server restarted.', hint: 'Upload it again.' } }

beforeEach(() => {
  backend = { datasetStatus: 200, analysisStatus: 'done', calls: [] }
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    const path = String(url).replace(/^\/api/, '')
    backend.calls.push(`${method} ${path}`)
    if (path === '/config') return json({ limits: { max_upload_mb: 200 }, ai: { enabled: false } })
    if (path === '/datasets/demo' && method === 'POST') return json({ ...DS, load: {} })
    if (path === '/datasets' && method === 'POST') return json({ ...DS, load: {} })
    if (path === `/datasets/${DS.id}/status`) {
      if (backend.datasetStatus === 404) return json(notFound, 404)
      if (backend.datasetStatus === 0) return Promise.reject(new TypeError('network down'))
      return json({ id: DS.id, name: DS.name, status: backend.analysisStatus, progress: backend.analysisStatus === 'done' ? 1 : 0.4, steps: [] })
    }
    if (path === `/datasets/${DS.id}/analysis`) return backend.datasetStatus === 404 ? json(notFound, 404) : json(BUNDLE)
    return json({})
  }))
})
afterEach(() => { vi.unstubAllGlobals() })

/** Mounting a fresh provider on the same localStorage is what a browser refresh looks like to the app. */
function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><AppProvider><App /></AppProvider></QueryClientProvider>)
}
const page = () => screen.getByTestId('page').textContent
const uploadCalls = () => backend.calls.filter((c) => c === 'POST /datasets' || c === 'POST /datasets/demo')

async function loadDemo(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: /try a synthetic customer dataset/i }))
  await screen.findByTestId('page', undefined, { timeout: 5000 })
}

describe('session persistence across refresh', () => {
  it('stores the dataset id in localStorage once a dataset is created', async () => {
    const user = userEvent.setup()
    mount()
    await loadDemo(user)
    expect(JSON.parse(localStorage.getItem(DATASET_KEY)!)).toMatchObject({ id: 'ds1', name: 'demo.csv' })
  })

  it('restores the same dataset after a refresh without uploading or re-running the analysis', async () => {
    const user = userEvent.setup()
    const first = mount()
    await loadDemo(user)
    expect(uploadCalls()).toHaveLength(1)
    first.unmount()

    backend.calls = []
    mount()
    await screen.findByTestId('page')
    expect(screen.queryByText(/drop a csv file here/i)).toBeNull()
    expect(screen.getByText('demo.csv')).toBeTruthy()
    expect(uploadCalls()).toHaveLength(0)
  })

  it('restores the current page, its params and filters', async () => {
    const user = userEvent.setup()
    const first = mount()
    await loadDemo(user)
    await user.click(screen.getByRole('button', { name: 'add filter' }))
    await user.click(screen.getByRole('button', { name: 'Correlations' }))
    await waitFor(() => expect(page()).toBe('PAGE:correlations'))
    expect(screen.getByTestId('filters').textContent).toBe('filters:1')
    first.unmount()

    mount()
    await waitFor(() => expect(page()).toBe('PAGE:correlations'))
    expect(screen.getByTestId('filters').textContent).toBe('filters:1')

    await user.click(screen.getByRole('button', { name: 'open pair' }))
    await waitFor(() => expect(page()).toBe('PAGE:relationships'))
  })

  it('restores page params after a refresh', async () => {
    const user = userEvent.setup()
    const first = mount()
    await loadDemo(user)
    await user.click(screen.getByRole('button', { name: 'open pair' }))
    await waitFor(() => expect(page()).toBe('PAGE:relationships'))
    first.unmount()
    mount()
    await waitFor(() => expect(page()).toBe('PAGE:relationships'))
    expect(screen.getByTestId('params').textContent).toBe('params:{"x":"age","y":"income"}')
  })

  it('clears a stale dataset id and shows the upload screen when the backend no longer has it', async () => {
    localStorage.setItem(DATASET_KEY, JSON.stringify(DS))
    localStorage.setItem(VIEW_KEY, JSON.stringify({ datasetId: 'ds1', page: 'quality', params: {}, filters: [], sampleSize: null }))
    backend.datasetStatus = 404
    mount()
    expect(await screen.findByText(/drop a csv file here/i)).toBeTruthy()
    expect(localStorage.getItem(DATASET_KEY)).toBeNull()
    expect(localStorage.getItem(VIEW_KEY)).toBeNull()
  })

  it('clears the session if the backend loses the dataset while the dashboard is open', async () => {
    const user = userEvent.setup()
    const first = mount()
    await loadDemo(user)
    first.unmount()
    backend.datasetStatus = 200
    localStorage.setItem(DATASET_KEY, JSON.stringify(DS))
    // status still says done, but the analysis call reports the dataset gone (e.g. evicted in between)
    const original = globalThis.fetch as unknown as (u: string, i?: RequestInit) => Promise<Response>
    vi.stubGlobal('fetch', vi.fn((u: string, i?: RequestInit) => (String(u).endsWith('/analysis') ? json(notFound, 404) : original(u, i))))
    mount()
    expect(await screen.findByText(/drop a csv file here/i, undefined, { timeout: 5000 })).toBeTruthy()
    expect(localStorage.getItem(DATASET_KEY)).toBeNull()
  })

  it('keeps the stored id and offers a retry when the backend is unreachable', async () => {
    localStorage.setItem(DATASET_KEY, JSON.stringify(DS))
    backend.datasetStatus = 0
    const user = userEvent.setup()
    mount()
    expect(await screen.findByRole('button', { name: /try again/i })).toBeTruthy()
    expect(localStorage.getItem(DATASET_KEY)).not.toBeNull()
    backend.datasetStatus = 200
    await user.click(screen.getByRole('button', { name: /try again/i }))
    await screen.findByTestId('page')
  })

  it('resumes the progress view when the refresh happens while the analysis is still running', async () => {
    localStorage.setItem(DATASET_KEY, JSON.stringify(DS))
    backend.analysisStatus = 'running'
    mount()
    expect(await screen.findByRole('progressbar')).toBeTruthy()
    expect(screen.getByText('demo.csv')).toBeTruthy()
    expect(uploadCalls()).toHaveLength(0)
    backend.analysisStatus = 'done'
    await screen.findByTestId('page', undefined, { timeout: 5000 })
  })

  it('"New dataset" clears the persisted session and survives a refresh', async () => {
    const user = userEvent.setup()
    const first = mount()
    await loadDemo(user)
    await user.click(screen.getByRole('button', { name: /new dataset/i }))
    expect(await screen.findByText(/drop a csv file here/i)).toBeTruthy()
    expect(localStorage.getItem(DATASET_KEY)).toBeNull()
    expect(localStorage.getItem(VIEW_KEY)).toBeNull()
    first.unmount()

    mount()
    expect(await screen.findByText(/drop a csv file here/i)).toBeTruthy()
  })
})
