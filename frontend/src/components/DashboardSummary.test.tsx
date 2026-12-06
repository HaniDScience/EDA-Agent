import { screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DashboardSummary from './DashboardSummary'
import { fakeAuth, json, renderWithAuth } from '@/test/auth'

const stub = (status: number, body: unknown) => vi.stubGlobal('fetch', vi.fn(() => json(body, status)))
afterEach(() => { vi.unstubAllGlobals(); localStorage.clear() })

const base = {
  totals: { datasets: 2, analyses_completed: 1, shared_with_me: 1, storage_used_bytes: 5_000_000, storage_quota_bytes: 500_000_000 },
  recent_projects: [], shared: [{ id: 's1', name: 'team.csv', status: 'ready', rows: 10, columns: 2, created_at: '2026-01-01T00:00:00Z', analyzed_at: null, analysis_version: 1, error: null, warnings: 0, role: 'viewer' }],
  recent_activity: [{ at: '2026-01-02T00:00:00Z', event: 'dataset.uploaded', dataset_id: 'a', dataset_name: 'mine.csv' }],
}

describe('DashboardSummary', () => {
  it('shows totals, storage against the quota, shared datasets and activity', async () => {
    stub(200, base)
    renderWithAuth(<DashboardSummary />, fakeAuth({ status: 'signedIn' }))
    await waitFor(() => expect(screen.getByTestId('dashboard')).toBeTruthy())
    expect(screen.getByText('Datasets').nextSibling?.textContent).toBe('2')
    expect(screen.getByRole('progressbar', { name: 'Storage used' }).getAttribute('aria-valuenow')).toBe('1')
    expect(screen.getByText('team.csv')).toBeTruthy()
    expect(screen.getByText('View only', { exact: false })).toBeTruthy()
    expect(screen.getByText('Uploaded')).toBeTruthy()
    expect(screen.getByText('mine.csv')).toBeTruthy()
  })

  it('says so when an administrator has turned uploads off for this account (quota 0)', async () => {
    stub(200, { ...base, totals: { ...base.totals, storage_quota_bytes: 0 } })
    renderWithAuth(<DashboardSummary />, fakeAuth({ status: 'signedIn' }))
    expect((await screen.findByTestId('uploads-off')).textContent).toContain('turned off')
  })

  it('renders nothing when the request fails', async () => {
    stub(401, { error: { title: 'Sign in' } })
    renderWithAuth(<DashboardSummary />, fakeAuth())
    await new Promise((r) => setTimeout(r, 50))
    expect(screen.queryByTestId('dashboard')).toBeNull()
  })
})
