import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { vi } from 'vitest'
import { AuthContext, AuthCtx, LOCAL_AUTH } from '@/lib/auth'
import { AppProvider } from '@/lib/state'

export function fakeAuth(over: Partial<AuthCtx> = {}): AuthCtx {
  return {
    ...LOCAL_AUTH, status: 'signedOut', userKey: 'anon',
    signIn: vi.fn(async () => ({})), signUp: vi.fn(async () => ({})), signInWithGoogle: vi.fn(async () => ({})),
    sendPasswordReset: vi.fn(async () => ({ info: 'If an account exists for that email, a reset link is on its way.' })),
    updatePassword: vi.fn(async () => ({ info: 'Your password has been updated.' })), signOut: vi.fn(async () => undefined), retry: vi.fn(),
    ...over,
  }
}

export function renderWithAuth(ui: React.ReactNode, auth: AuthCtx) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AuthContext.Provider value={auth}><AppProvider>{ui}</AppProvider></AuthContext.Provider>
    </QueryClientProvider>,
  )
}

export const json = (body: unknown, status = 200) =>
  Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }))
