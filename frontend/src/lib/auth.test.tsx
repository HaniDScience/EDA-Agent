import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthProvider, friendlyAuthError, useAuth, AuthCtx } from './auth'
import { setAuthHooks } from './api'

const h = vi.hoisted(() => {
  const state = { configured: true, session: null as any, listeners: [] as Array<(e: string, s: any) => void> }
  const auth = {
    getSession: vi.fn(async () => ({ data: { session: state.session } })),
    refreshSession: vi.fn(async () => ({ data: { session: state.session } })),
    onAuthStateChange: vi.fn((cb: any) => { state.listeners.push(cb); return { data: { subscription: { unsubscribe: vi.fn() } } } }),
    signInWithPassword: vi.fn(async () => ({ error: null })),
    signInWithOAuth: vi.fn(async () => ({ error: null })),
    signUp: vi.fn(async () => ({ data: { session: null }, error: null })),
    signOut: vi.fn(async () => ({ error: null })),
    resetPasswordForEmail: vi.fn(async () => ({ error: null })),
    updateUser: vi.fn(async () => ({ error: null })),
  }
  return { state, auth }
})
vi.mock('./supabase', () => ({
  getSupabase: () => ({ auth: h.auth }),
  get supabaseConfigured() { return h.state.configured },
  setRememberChoice: vi.fn(), rememberChoice: () => true,
}))

const resp = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }))
const SESSION = { access_token: 'jwt-123', user: { id: 'u-1' } }
const ME = { user: { id: 'u-1', email: 'hani@example.com', full_name: 'Hani', role: 'client' } }

let me: () => Promise<Response>
let configMode = 'supabase'
let fetchMock: ReturnType<typeof vi.fn>
let auth: AuthCtx

function Probe() {
  auth = useAuth()
  return <div data-testid="s">{auth.status}|{auth.userKey}|{auth.user?.email ?? ''}|{auth.notice ?? ''}|{String(auth.recovery)}</div>
}
const mount = () => render(
  <QueryClientProvider client={new QueryClient()}><AuthProvider><Probe /></AuthProvider></QueryClientProvider>,
)
const status = () => screen.getByTestId('s').textContent!.split('|')

beforeEach(() => {
  h.state.configured = true; h.state.session = null; h.state.listeners.length = 0; configMode = 'supabase'
  me = () => resp(ME)
  fetchMock = vi.fn((url: string) => String(url).endsWith('/api/config') ? resp({ auth: { mode: configMode } }) : String(url).endsWith('/api/me') ? me() : resp({}))
  vi.stubGlobal('fetch', fetchMock)
  Object.values(h.auth).forEach((f) => (f as any).mockClear?.())
})
afterEach(() => { vi.unstubAllGlobals(); setAuthHooks(null) })

describe('AuthProvider bootstrap', () => {
  it('local mode has no login', async () => {
    configMode = 'local'; mount()
    await waitFor(() => expect(status()[0]).toBe('local'))
    expect(status()[1]).toBe('local'); expect(h.auth.onAuthStateChange).not.toHaveBeenCalled()
  })

  it('reports an unreachable backend', async () => {
    fetchMock.mockImplementation(() => Promise.reject(new TypeError('fail'))); mount()
    await waitFor(() => expect(status()[0]).toBe('unreachable'))
  })

  it('waits for a sleeping backend, says it is starting, then carries on', async () => {
    let calls = 0
    fetchMock.mockImplementation(async (url: string) => {
      if (String(url).endsWith('/api/config')) {
        calls += 1
        if (calls < 4) { await new Promise((r) => setTimeout(r, 30)); return new Response('waking', { status: 503 }) }
        return resp({ auth: { mode: configMode } })
      }
      return resp({})
    })
    mount()
    expect(status()[0]).toBe('loading')
    await waitFor(() => expect(auth.starting).toBe(true))
    expect(status()[0]).toBe('loading')
    await waitFor(() => expect(status()[0]).toBe('signedOut'))
    expect(auth.starting).toBe(false)
    expect(calls).toBe(4)
  })

  it('a backend that never wakes ends on the unreachable screen, not an endless spinner', async () => {
    fetchMock.mockImplementation(async () => new Response('down', { status: 503 })); mount()
    await waitFor(() => expect(status()[0]).toBe('unreachable'), { timeout: 3000 })
    expect(auth.starting).toBe(false)
  })

  it('accounts mode without frontend settings is a clear configuration error', async () => {
    h.state.configured = false; mount()
    await waitFor(() => expect(status()[0]).toBe('misconfigured'))
  })

  it('shows signed-out when there is no stored session', async () => {
    mount(); await waitFor(() => expect(status()[0]).toBe('signedOut')); expect(status()[1]).toBe('anon')
  })

  it('restores a stored session and loads the verified profile with the token', async () => {
    h.state.session = SESSION; mount()
    await waitFor(() => expect(status()[0]).toBe('signedIn'))
    expect(status()[1]).toBe('u-1'); expect(status()[2]).toBe('hani@example.com')
    const call = fetchMock.mock.calls.find((c) => String(c[0]).endsWith('/api/me'))!
    expect(new Headers((call[1] as RequestInit).headers).get('Authorization')).toBe('Bearer jwt-123')
  })

  it('a suspended account lands on the suspended state', async () => {
    h.state.session = SESSION; me = () => resp({ error: { code: 'account_suspended', title: 'This account is suspended' } }, 403); mount()
    await waitFor(() => expect(status()[0]).toBe('suspended'))
  })

  it('an expired / rejected token signs out locally with a message', async () => {
    h.state.session = SESSION; me = () => resp({ error: { code: 'token_expired', title: 'Your session has expired' } }, 401); mount()
    await waitFor(() => expect(status()[0]).toBe('signedOut'))
    expect(status()[3]).toMatch(/expired/i); expect(h.auth.signOut).toHaveBeenCalledWith({ scope: 'local' })
  })
})

describe('AuthProvider actions and events', () => {
  it('sign out is deliberate: it clears the user without an "expired" notice', async () => {
    h.state.session = SESSION; mount(); await waitFor(() => expect(status()[0]).toBe('signedIn'))
    await act(async () => { await auth.signOut() })
    expect(h.auth.signOut).toHaveBeenCalled(); expect(status()[0]).toBe('signedOut'); expect(status()[1]).toBe('anon'); expect(status()[3]).toBe('')
  })

  it('being signed out elsewhere or by expiry tells the person', async () => {
    h.state.session = SESSION; mount(); await waitFor(() => expect(status()[0]).toBe('signedIn'))
    await act(async () => { h.state.listeners.forEach((l) => l('SIGNED_OUT', null)); await new Promise((r) => setTimeout(r, 5)) })
    expect(status()[0]).toBe('signedOut'); expect(status()[3]).toMatch(/signed out/i)
  })

  it('a password-recovery link switches the app to the set-new-password state', async () => {
    mount(); await waitFor(() => expect(status()[0]).toBe('signedOut'))
    h.state.session = SESSION
    await act(async () => { h.state.listeners.forEach((l) => l('PASSWORD_RECOVERY', SESSION)); await new Promise((r) => setTimeout(r, 5)) })
    expect(status()[4]).toBe('true')
    await act(async () => { await auth.updatePassword('new-password-1') })
    expect(h.auth.updateUser).toHaveBeenCalledWith({ password: 'new-password-1' }); expect(status()[4]).toBe('false')
  })

  it('maps sign-in failures to friendly text', async () => {
    mount(); await waitFor(() => expect(status()[0]).toBe('signedOut'))
    h.auth.signInWithPassword.mockResolvedValueOnce({ error: { message: 'Invalid login credentials', status: 400 } } as any)
    let r: any; await act(async () => { r = await auth.signIn('a@b.co', 'x', true) })
    expect(r.error).toBe('Incorrect email or password.')
  })

  it('registration with email confirmation tells the person to check their email, and passes the name as metadata', async () => {
    mount(); await waitFor(() => expect(status()[0]).toBe('signedOut'))
    let r: any; await act(async () => { r = await auth.signUp('Hani Ajami', 'hani@example.com', 'pw-pw-pw-1') })
    expect(r.info).toMatch(/Check your email/)
    expect(h.auth.signUp).toHaveBeenCalledWith(expect.objectContaining({ options: expect.objectContaining({ data: { full_name: 'Hani Ajami' } }) }))
  })

  it('a password reset gives the same answer whether or not the address exists', async () => {
    mount(); await waitFor(() => expect(status()[0]).toBe('signedOut'))
    let known: any, unknown: any
    await act(async () => { known = await auth.sendPasswordReset('known@x.com') })
    h.auth.resetPasswordForEmail.mockResolvedValueOnce({ error: { message: 'User not found', status: 400 } } as any)
    await act(async () => { unknown = await auth.sendPasswordReset('nobody@x.com') })
    expect(known).toEqual(unknown); expect(known.info).toMatch(/If an account exists/)
  })

  it('Google sign-in redirects back to this app', async () => {
    mount(); await waitFor(() => expect(status()[0]).toBe('signedOut'))
    await act(async () => { await auth.signInWithGoogle(true) })
    expect(h.auth.signInWithOAuth).toHaveBeenCalledWith({ provider: 'google', options: { redirectTo: window.location.origin } })
  })
})

describe('friendlyAuthError', () => {
  it.each([
    [{ message: 'Invalid login credentials' }, 'Incorrect email or password.'],
    [{ message: 'Email not confirmed' }, 'verify your email'],
    [{ message: 'Database error saving new user' }, 'Registration is currently unavailable'],
    [{ message: 'x', status: 429 }, 'Too many attempts'],
    [{ message: 'Password should be at least 6 characters', code: 'weak_password' }, 'stronger password'],
    [{ message: 'User is banned' }, 'suspended'],
  ])('%j', (err, expected) => expect(friendlyAuthError(err)).toContain(expected))
})
