import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setSessionNamespace } from '@/lib/session'
import { fakeAuth, json, renderWithAuth } from '@/test/auth'
import AuthPage from './AuthPage'

beforeEach(() => { vi.stubGlobal('fetch', vi.fn(() => json({}))) })
afterEach(() => vi.unstubAllGlobals())

const type = async (label: RegExp | string, text: string) => { await userEvent.type(typeof label === 'string' ? screen.getByLabelText(label) : screen.getByLabelText(label), text) }

describe('sign in', () => {
  it('validates before calling the server', async () => {
    const auth = fakeAuth(); renderWithAuth(<AuthPage />, auth)
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(screen.getByText('Enter a valid email address.')).toBeTruthy()
    expect(screen.getByText('Enter your password.')).toBeTruthy()
    expect(auth.signIn).not.toHaveBeenCalled()
  })

  it('signs in with the typed credentials and the remember-me choice', async () => {
    const auth = fakeAuth(); renderWithAuth(<AuthPage />, auth)
    await type('Email', 'me@example.com'); await type(/^Password/, 'hunter2hunter2')
    await userEvent.click(screen.getByLabelText('Remember me'))
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(auth.signIn).toHaveBeenCalledWith('me@example.com', 'hunter2hunter2', false)
  })

  it('shows the server error and keeps the form', async () => {
    const auth = fakeAuth({ signIn: vi.fn(async () => ({ error: 'Incorrect email or password.' })) }); renderWithAuth(<AuthPage />, auth)
    await type('Email', 'me@example.com'); await type(/^Password/, 'whatever123')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect((await screen.findByRole('alert')).textContent).toContain('Incorrect email or password.')
    expect((screen.getByLabelText('Email') as HTMLInputElement).value).toBe('me@example.com')
  })

  it('has a working password visibility toggle', async () => {
    renderWithAuth(<AuthPage />, fakeAuth())
    const pw = screen.getByLabelText(/^Password/) as HTMLInputElement
    expect(pw.type).toBe('password')
    await userEvent.click(screen.getByRole('button', { name: 'Show password' }))
    expect(pw.type).toBe('text')
    await userEvent.click(screen.getByRole('button', { name: 'Hide password' }))
    expect(pw.type).toBe('password')
  })

  it('offers Google sign-in', async () => {
    const auth = fakeAuth(); renderWithAuth(<AuthPage />, auth)
    await userEvent.click(screen.getByRole('button', { name: /Continue with Google/ }))
    expect(auth.signInWithGoogle).toHaveBeenCalledWith(true)
  })

  it('shows an expired-session notice', () => {
    renderWithAuth(<AuthPage />, fakeAuth({ notice: 'Your session has expired. Please sign in again.' }))
    expect(screen.getByRole('status').textContent).toContain('session has expired')
  })
})

describe('registration', () => {
  const open = async (auth = fakeAuth()) => { renderWithAuth(<AuthPage />, auth); await userEvent.click(screen.getByRole('button', { name: 'Create an account' })); return auth }

  it('requires name, email, a reasonable password and a matching confirmation', async () => {
    const auth = await open()
    await type('Full name', 'A'); await type('Email', 'bad'); await type(/^Password/, 'short'); await type('Confirm password', 'different')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    for (const m of ['Enter your full name.', 'Enter a valid email address.', 'Use at least 8 characters.', 'The passwords do not match.']) expect(screen.getByText(m)).toBeTruthy()
    expect(auth.signUp).not.toHaveBeenCalled()
  })

  it('rejects a password without a number', async () => {
    const auth = await open()
    await type('Full name', 'Hani Ajami'); await type('Email', 'hani@example.com'); await type(/^Password/, 'onlyletters'); await type('Confirm password', 'onlyletters')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    expect(screen.getByText('Include at least one letter and one number.')).toBeTruthy()
    expect(auth.signUp).not.toHaveBeenCalled()
  })

  it('submits valid details and tells the person to check their email', async () => {
    const auth = await open(fakeAuth({ signUp: vi.fn(async () => ({ info: 'Check your email: we sent a confirmation link.' })) }))
    await type('Full name', 'Hani Ajami'); await type('Email', 'hani@example.com'); await type(/^Password/, 'correct-horse-9'); await type('Confirm password', 'correct-horse-9')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    expect(auth.signUp).toHaveBeenCalledWith('Hani Ajami', 'hani@example.com', 'correct-horse-9')
    expect((await screen.findByTestId('auth-done')).textContent).toContain('confirmation link')
    await userEvent.click(screen.getByRole('button', { name: /Back to sign in/ }))
    expect(screen.getByText('Welcome back')).toBeTruthy()
  })

  it('offers Google registration', async () => {
    const auth = await open()
    await userEvent.click(screen.getByRole('button', { name: /Sign up with Google/ }))
    expect(auth.signInWithGoogle).toHaveBeenCalled()
  })
})

describe('forgot and reset password', () => {
  it('sends a reset link and shows the same neutral message', async () => {
    const auth = fakeAuth(); renderWithAuth(<AuthPage />, auth)
    await userEvent.click(screen.getByRole('button', { name: 'Forgot password?' }))
    await type('Email', 'someone@example.com')
    await userEvent.click(screen.getByRole('button', { name: 'Send reset link' }))
    expect(auth.sendPasswordReset).toHaveBeenCalledWith('someone@example.com')
    expect((await screen.findByTestId('auth-done')).textContent).toContain('If an account exists')
  })

  it('shows the new-password form during recovery and validates it', async () => {
    const auth = fakeAuth({ recovery: true, status: 'signedIn' }); renderWithAuth(<AuthPage />, auth)
    expect(screen.getByText('Set a new password')).toBeTruthy()
    await type('New password', 'abc'); await type('Confirm password', 'abd')
    await userEvent.click(screen.getByRole('button', { name: 'Update password' }))
    expect(auth.updatePassword).not.toHaveBeenCalled()
    await userEvent.clear(screen.getByLabelText('New password')); await userEvent.clear(screen.getByLabelText('Confirm password'))
    await type('New password', 'brand-new-pass1'); await type('Confirm password', 'brand-new-pass1')
    await userEvent.click(screen.getByRole('button', { name: 'Update password' }))
    expect(auth.updatePassword).toHaveBeenCalledWith('brand-new-pass1')
  })
})

describe('public demo', () => {
  it('starts the shared read-only demo without an account', async () => {
    const f = vi.fn((url: string) => String(url).endsWith('/datasets/demo') ? json({ id: 'demo', name: 'demo_customers.csv', rows: 640, columns: 14, read_only: true }) : json({}))
    vi.stubGlobal('fetch', f)
    setSessionNamespace('anon')   // (AuthProvider does this in the real app)
    renderWithAuth(<AuthPage />, fakeAuth())
    await userEvent.click(screen.getByRole('button', { name: 'Explore the demo dataset' }))
    await waitFor(() => expect(f).toHaveBeenCalledWith('/api/datasets/demo', expect.objectContaining({ method: 'POST' })))
    await waitFor(() => expect(JSON.parse(localStorage.getItem('eda.session.dataset:anon')!)).toEqual({ id: 'demo', name: 'demo_customers.csv', rows: 640, columns: 14 }))
    setSessionNamespace('local')
  })
})


describe('platform switches on the sign-in page', () => {
  const cfg = (platform: unknown) => vi.stubGlobal('fetch', vi.fn(() => json({ platform })))
  const base = { registration_enabled: true, google_auth_enabled: true, maintenance: { enabled: false, message: '' }, features: { demo: true } }

  it('hides sign-up when registrations are closed, and says so', async () => {
    cfg({ ...base, registration_enabled: false }); renderWithAuth(<AuthPage />, fakeAuth())
    expect((await screen.findByTestId('registration-closed')).textContent).toContain('closed')
    expect(screen.queryByRole('button', { name: 'Create an account' })).toBeNull()
  })
  it('hides the Google button when Google sign-in is off', async () => {
    cfg({ ...base, google_auth_enabled: false }); renderWithAuth(<AuthPage />, fakeAuth())
    await screen.findByRole('button', { name: 'Sign in' }); await waitFor(() => expect(screen.queryByRole('button', { name: /Google/ })).toBeNull())
  })
  it('hides the demo when it is turned off', async () => {
    cfg({ ...base, features: { demo: false } }); renderWithAuth(<AuthPage />, fakeAuth())
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Explore the demo dataset' })).toBeNull())
  })
  it('shows the maintenance message above the form', async () => {
    cfg({ ...base, maintenance: { enabled: true, message: 'Upgrading the database.' } }); renderWithAuth(<AuthPage />, fakeAuth())
    expect((await screen.findByTestId('maintenance-banner')).textContent).toContain('Upgrading the database.')
  })
  it('shows everything when all switches are on', async () => {
    cfg(base); renderWithAuth(<AuthPage />, fakeAuth())
    expect(await screen.findByRole('button', { name: /Continue with Google/ })).toBeTruthy(); expect(screen.getByRole('button', { name: 'Create an account' })).toBeTruthy()
    expect(screen.queryByTestId('maintenance-banner')).toBeNull()
  })
})

describe('maintenance screen', () => {
  it('shows the administrator’s message with try again and sign out', async () => {
    const { AccountStatus } = await import('./AccountStatus')
    const auth = fakeAuth({ status: 'maintenance', maintenanceMessage: 'Upgrading the database.' }); renderWithAuth(<AccountStatus />, auth)
    expect(screen.getByRole('alert').textContent).toContain('Upgrading the database.')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' })); expect(auth.retry).toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Sign out' })); expect(auth.signOut).toHaveBeenCalled()
  })
})
