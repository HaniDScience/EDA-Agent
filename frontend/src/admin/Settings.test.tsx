import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fakeAuth, json, renderWithAuth } from '@/test/auth'
import AdminApp from './AdminApp'

const VALUES = { registration_enabled: true, google_auth_enabled: true, max_upload_mb: 200, default_storage_quota_mb: 2000, online_timeout_seconds: 300, maintenance_mode: false,
  maintenance_message: 'Back soon.', account_deletion_grace_days: 30, ai_analyst_enabled: true, report_export_enabled: true, demo_enabled: true }
const DEFS = [['registration_enabled', 'Access', 'New registrations'], ['google_auth_enabled', 'Access', 'Google sign-in'], ['maintenance_mode', 'Availability', 'Maintenance mode'], ['maintenance_message', 'Availability', 'Maintenance message'],
  ['ai_analyst_enabled', 'Features', 'AI Analyst'], ['report_export_enabled', 'Features', 'Report export'], ['demo_enabled', 'Features', 'Public demo dataset'],
  ['max_upload_mb', 'Limits', 'Largest upload (MB)'], ['default_storage_quota_mb', 'Limits', 'Default storage quota (MB)'], ['account_deletion_grace_days', 'Accounts', 'Account deletion grace period (days)'], ['online_timeout_seconds', 'Accounts', 'Online-user window (seconds)']]
const payload = (values = VALUES, changed: string[] = []) => ({
  values, effective: { max_upload_mb: values.max_upload_mb },
  bounds: { max_upload_mb: [1, 200], default_storage_quota_mb: [0, 1048576], online_timeout_seconds: [120, 86400], account_deletion_grace_days: [1, 365], maintenance_message: [1, 500] },
  definitions: DEFS.map(([key, group, label]) => ({ key, group, label, how: `how ${key} is enforced` })),
  external: [{ key: 'google_provider', label: 'Google sign-in credentials', state: 'external', detail: 'Not visible to this app.', where: 'Supabase dashboard > Authentication > Providers > Google' },
             { key: 'ai_provider', label: 'AI provider', state: 'not configured', detail: 'No API key is set.', where: 'Server environment: ANTHROPIC_API_KEY' }],
  not_enforced: [{ key: 'activity_log_retention_days', label: 'Activity log retention (days)', note: 'Stored but not enforced yet.' }],
  updated_at: '2026-03-01T10:00:00Z', updated_by: 'boss@example.com', changed, notes: [] })
const BOSS = { id: 'u-boss', email: 'boss@example.com', full_name: 'Boss', role: 'admin' as const, super_admin: true }

function api(onPatch?: (body: any) => Response) {
  const calls: { method: string; url: string; body?: any }[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'; const body = init?.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ method, url: String(url), body })
    const path = String(url).replace(/^.*\/api/, '')
    if (method === 'PATCH') { if (onPatch) return Promise.resolve(onPatch(body)); const { reason, ...ch } = body; return json(payload({ ...VALUES, ...ch }, Object.keys(ch))) }
    if (path.startsWith('/admin/settings')) return json(payload())
    if (path.startsWith('/admin/overview')) return json({ error: { title: 'not under test' } }, 500)
    return json({ platform: { maintenance: { enabled: false } } })
  }))
  return calls
}
const go = async () => { renderWithAuth(<AdminApp />, fakeAuth({ status: 'signedIn', user: BOSS, userKey: 'u-boss' })); await userEvent.click(await screen.findByRole('link', { name: 'Settings' })) }
afterEach(() => { vi.unstubAllGlobals(); window.history.replaceState({}, '', '/') })

describe('platform settings page', () => {
  it('lists every setting under its group as enforced, and keeps provider-side and not-enforced items apart', async () => {
    api(); await go()
    for (const [k] of DEFS) expect((await screen.findByTestId(`setting-${k}`)).textContent).toContain('Enforced')
    expect(screen.getByTestId('external').textContent).toContain('Supabase dashboard'); expect(screen.getByTestId('external').textContent).not.toContain('Enforced')
    expect(screen.getByTestId('not-enforced').textContent).toContain('not enforced yet')
    expect(screen.getByTestId('last-updated').textContent).toContain('boss@example.com')
    expect(screen.queryByTestId('maintenance-on')).toBeNull()
  })

  it('shows nothing to save until something changes, then summarises previous → new values and sends only the changes', async () => {
    const calls = api(); await go()
    await screen.findByTestId('setting-max_upload_mb')
    expect((screen.getByTestId('save-bar') as HTMLElement).hidden).toBe(true)
    await userEvent.click(screen.getByRole('switch', { name: 'Public demo dataset' }))
    const box = screen.getByLabelText('Largest upload (MB)'); await userEvent.clear(box); await userEvent.type(box, '50')
    await userEvent.click(screen.getByRole('button', { name: 'Review and save…' }))
    const dlg = screen.getByRole('alertdialog'); const sum = within(dlg).getByTestId('change-summary').textContent!
    expect(sum).toContain('Public demo dataset: On → Off'); expect(sum).toContain('Largest upload (MB): 200 MB → 50 MB'); expect(sum).toContain('The public demo disappears')
    await userEvent.type(within(dlg).getByLabelText(/Reason/), 'trim it'); await userEvent.click(within(dlg).getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.find((c) => c.method === 'PATCH')).toMatchObject({ url: expect.stringContaining('/admin/settings'), body: { demo_enabled: false, max_upload_mb: 50, reason: 'trim it' } }))
    expect(Object.keys(calls.find((c) => c.method === 'PATCH')!.body).sort()).toEqual(['demo_enabled', 'max_upload_mb', 'reason'])
    expect((await screen.findByTestId('notice')).textContent).toContain('2 settings changed and in effect now; no restart needed')
  })

  it('warns, in the confirmation, about the consequence of maintenance mode', async () => {
    api(); await go(); await screen.findByTestId('setting-maintenance_mode')
    await userEvent.click(screen.getByRole('switch', { name: 'Maintenance mode' })); await userEvent.click(screen.getByRole('button', { name: 'Review and save…' }))
    expect(screen.getByTestId('change-summary').textContent).toContain('Everyone except you will be locked out')
  })

  it('blocks values outside the allowed range before calling the server', async () => {
    api(); await go(); await screen.findByTestId('setting-max_upload_mb')
    const box = screen.getByLabelText('Largest upload (MB)'); await userEvent.clear(box); await userEvent.type(box, '999')
    expect(within(screen.getByTestId('setting-max_upload_mb')).getByRole('alert').textContent).toContain('from 1 to 200')
    expect((screen.getByRole('button', { name: 'Review and save…' }) as HTMLButtonElement).disabled).toBe(true)
    await userEvent.clear(box); await userEvent.type(box, 'abc')
    expect(within(screen.getByTestId('setting-max_upload_mb')).getByRole('alert')).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: 'Discard' }))
    expect((screen.getByLabelText('Largest upload (MB)') as HTMLInputElement).value).toBe('200')
  })

  it('shows the server’s refusal in the dialog and keeps the changes', async () => {
    api(() => new Response(JSON.stringify({ error: { title: 'Largest upload (MB) must be a whole number from 1 to 200', hint: 'To allow more, raise MAX_UPLOAD_MB on the server and restart it.' } }), { status: 422 }))
    await go(); await screen.findByTestId('setting-demo_enabled')
    await userEvent.click(screen.getByRole('switch', { name: 'Public demo dataset' })); await userEvent.click(screen.getByRole('button', { name: 'Review and save…' }))
    await userEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Save changes' }))
    expect((await screen.findByRole('alert')).textContent).toContain('raise MAX_UPLOAD_MB')
    expect(screen.getByRole('alertdialog')).toBeTruthy()
  })
})
