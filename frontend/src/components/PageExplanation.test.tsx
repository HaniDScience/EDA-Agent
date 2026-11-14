import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import PageExplanation from './PageExplanation'

let scoped: { data?: unknown; error?: unknown; isLoading?: boolean }
const seen: unknown[] = []
vi.mock('@/lib/hooks', async (orig) => ({
  ...(await orig<typeof import('@/lib/hooks')>()),
  useScoped: (kind: string, params: unknown) => { seen.push([kind, params]); return scoped },
}))
vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(JSON.stringify({ ai: { enabled: false } }), { status: 200, headers: { 'Content-Type': 'application/json' } }))))

const wrap = (ui: React.ReactNode) => render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>)

beforeEach(() => { seen.length = 0 })

describe('PageExplanation', () => {
  it('renders the three plain-English sections from the computed explanation', () => {
    scoped = { data: { meaning: ['The mean (37.8) is close to the median (37).'], takeaway: 'Roughly symmetric.', caution: 'Describes this sample only.', evidence: [{ label: 'mean', value: '37.8' }], mode: 'rules' } }
    wrap(<PageExplanation page="distributions" focus={{ column: 'age' }} />)
    expect(screen.getByText('What does this mean?')).toBeTruthy()
    expect(screen.getByText('Key takeaway')).toBeTruthy()
    expect(screen.getByText('What should we be careful about?')).toBeTruthy()
    expect(screen.getByText(/close to the median/)).toBeTruthy()
    expect(seen[0]).toEqual(['explain', { page: 'distributions', focus: { column: 'age' } }])
  })
  it('renders nothing when the explanation is unavailable', () => {
    scoped = { error: new Error('x') }
    const { container } = wrap(<PageExplanation page="overview" />)
    expect(container.textContent).toBe('')
  })
})
