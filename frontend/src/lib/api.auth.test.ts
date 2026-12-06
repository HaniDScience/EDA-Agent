import { afterEach, describe, expect, it, vi } from 'vitest'
import { authFetch, request, setAuthHooks } from './api'
import { clearSession, loadDataset, saveDataset, setSessionNamespace } from './session'

const res = (status: number, body: unknown = {}) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
afterEach(() => { setAuthHooks(null); vi.unstubAllGlobals(); setSessionNamespace('local') })

function hooks(over = {}) {
  return { getToken: vi.fn(async () => 'tok-1'), refresh: vi.fn(async () => 'tok-2'), onUnauthorized: vi.fn(), onSuspended: vi.fn(), ...over }
}

describe('authFetch', () => {
  it('adds the bearer token and sends nothing when there is no session', async () => {
    const f = vi.fn(async () => res(200)); vi.stubGlobal('fetch', f)
    setAuthHooks(hooks()); await authFetch('/projects')
    expect(new Headers((f.mock.calls[0] as any)[1].headers).get('Authorization')).toBe('Bearer tok-1')
    setAuthHooks(hooks({ getToken: async () => null })); await authFetch('/projects')
    expect(new Headers((f.mock.calls[1] as any)[1].headers).get('Authorization')).toBeNull()
  })

  it('refreshes once on 401 and retries with the new token', async () => {
    const f = vi.fn().mockResolvedValueOnce(res(401, { error: { code: 'token_expired' } })).mockResolvedValueOnce(res(200, { ok: true }))
    vi.stubGlobal('fetch', f); const h = hooks(); setAuthHooks(h)
    expect(await request('/projects')).toEqual({ ok: true })
    expect(h.refresh).toHaveBeenCalledTimes(1); expect(h.onUnauthorized).not.toHaveBeenCalled()
    expect(new Headers((f.mock.calls[1] as any)[1].headers).get('Authorization')).toBe('Bearer tok-2')
  })

  it('signs the user out when the refresh fails or the retry is still refused', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => res(401))); const h = hooks({ refresh: vi.fn(async () => null) }); setAuthHooks(h)
    await expect(request('/projects')).rejects.toMatchObject({ status: 401 })
    expect(h.onUnauthorized).toHaveBeenCalled()
    const h2 = hooks(); setAuthHooks(h2)
    await expect(request('/projects')).rejects.toMatchObject({ status: 401 })
    expect(h2.refresh).toHaveBeenCalledTimes(1); expect(h2.onUnauthorized).toHaveBeenCalled()   // no endless retry loop
  })

  it('does not treat an anonymous 401 as an expired session', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => res(401))); const h = hooks({ getToken: async () => null }); setAuthHooks(h)
    await expect(request('/projects')).rejects.toBeTruthy()
    expect(h.onUnauthorized).not.toHaveBeenCalled(); expect(h.refresh).not.toHaveBeenCalled()
  })

  it('reports a suspended account', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => res(403, { error: { code: 'account_suspended', title: 'This account is suspended' } }))); const h = hooks(); setAuthHooks(h)
    await expect(request('/projects')).rejects.toMatchObject({ status: 403, code: 'account_suspended' })
    expect(h.onSuspended).toHaveBeenCalled()
  })

  it('does not call it suspension when a viewer is merely forbidden from one action', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => res(403, { error: { code: 'forbidden', title: 'This needs editor access' } }))); const h = hooks(); setAuthHooks(h)
    await expect(request('/x', {})).rejects.toMatchObject({ status: 403 })
    expect(h.onSuspended).not.toHaveBeenCalled()
  })
})

describe('per-account session storage', () => {
  it('never restores one account\'s dataset for another', () => {
    setSessionNamespace('user-a'); saveDataset({ id: 'aaa', name: 'a.csv', rows: 1, columns: 1, role: 'owner', readOnly: false })
    setSessionNamespace('user-b'); expect(loadDataset()).toBeNull(); saveDataset({ id: 'bbb', name: 'b.csv', rows: 2, columns: 2 })
    setSessionNamespace('user-a'); expect(loadDataset()?.id).toBe('aaa')
    setSessionNamespace('anon'); expect(loadDataset()).toBeNull()
    clearSession(); setSessionNamespace('user-a'); expect(loadDataset()?.id).toBe('aaa')   // clearing 'anon' left user-a alone
  })

  it('does not persist role or read-only flags (they are re-derived from the server)', () => {
    setSessionNamespace('u'); saveDataset({ id: 'x1', name: 'n', rows: 1, columns: 1, role: 'editor', readOnly: false })
    expect(JSON.parse(localStorage.getItem('eda.session.dataset:u')!)).toEqual({ id: 'x1', name: 'n', rows: 1, columns: 1 })
  })

  it('local mode keeps the original keys', () => {
    setSessionNamespace('local'); saveDataset({ id: 'l1', name: 'n', rows: 1, columns: 1 })
    expect(localStorage.getItem('eda.session.dataset')).not.toBeNull()
  })
})
