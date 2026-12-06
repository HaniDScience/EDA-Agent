import { useQueryClient } from '@tanstack/react-query'
import type { Session } from '@supabase/supabase-js'
import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { API_BASE, ApiError, request, setAuthHooks } from './api'
import { setSessionNamespace } from './session'
import { fetchWhileWaking } from './wake'
import { getSupabase, setRememberChoice, supabaseConfigured } from './supabase'

export interface AuthUser { id: string; email: string; full_name: string; role: 'admin' | 'client'; super_admin?: boolean }

/**
 * loading       checking the backend mode and any stored sign-in
 * local         single-user development mode: no accounts
 * signedOut     accounts mode, nobody signed in (only the public demo is available)
 * signedIn      a verified token and an active profile
 * suspended     the account exists but an administrator has suspended it
 * unreachable   the backend did not answer
 * misconfigured accounts mode but the frontend has no Supabase settings
 * maintenance   an administrator turned maintenance mode on (the message is in maintenanceMessage); the super admin is never put here
 */
export type AuthStatus = 'loading' | 'local' | 'signedOut' | 'signedIn' | 'suspended' | 'unreachable' | 'misconfigured' | 'maintenance'

export interface AuthResult { error?: string; info?: string }

export interface AuthCtx {
  status: AuthStatus
  /** The app can decide what to show (not loading / unreachable / misconfigured / suspended). */
  ready: boolean
  /** True while loading has taken long enough that the backend is probably waking from sleep (free hosting). */
  starting: boolean
  user: AuthUser | null
  /** Namespace for stored view state and query caches: the user id, 'anon', or 'local'. */
  userKey: string
  notice: string | null
  maintenanceMessage?: string | null
  clearNotice: () => void
  recovery: boolean
  signIn: (email: string, password: string, remember: boolean) => Promise<AuthResult>
  signUp: (fullName: string, email: string, password: string) => Promise<AuthResult>
  signInWithGoogle: (remember: boolean) => Promise<AuthResult>
  sendPasswordReset: (email: string) => Promise<AuthResult>
  updatePassword: (password: string) => Promise<AuthResult>
  signOut: () => Promise<void>
  retry: () => void
}

/** Without a provider (unit tests, embedded use) the app behaves as local single-user mode. */
const LOCAL: AuthCtx = {
  status: 'local', ready: true, starting: false, user: null, userKey: 'local', notice: null, clearNotice: () => undefined, recovery: false,
  signIn: async () => ({}), signUp: async () => ({}), signInWithGoogle: async () => ({}), sendPasswordReset: async () => ({}),
  updatePassword: async () => ({}), signOut: async () => undefined, retry: () => undefined,
}
const Ctx = createContext<AuthCtx>(LOCAL)
export const AuthContext = Ctx  // (exported so tests can supply a fake)
export const LOCAL_AUTH = LOCAL
export const useAuth = () => useContext(Ctx)

/** Turn Supabase's messages into plain language. Wording never reveals whether an email address has an account. */
export function friendlyAuthError(e: { message?: string; status?: number; code?: string } | null | undefined): string {
  const m = (e?.message ?? '').toLowerCase()
  const code = e?.code ?? ''
  if (e?.status === 429 || m.includes('rate limit') || m.includes('too many')) return 'Too many attempts. Please wait a minute and try again.'
  if (m.includes('invalid login credentials') || code === 'invalid_credentials') return 'Incorrect email or password.'
  if (m.includes('email not confirmed') || code === 'email_not_confirmed') return 'Please verify your email address first. Check your inbox for the confirmation link.'
  if (m.includes('database error saving new user') || m.includes('registration_disabled')) return 'Registration is currently unavailable. Please contact the administrator.'
  if (m.includes('google_auth_disabled')) return 'Google sign-in is currently disabled.'
  if (m.includes('password') && (m.includes('weak') || m.includes('at least') || code === 'weak_password')) return 'Choose a stronger password (at least 8 characters, mixing letters and numbers).'
  if (m.includes('banned') || m.includes('suspended')) return 'This account is suspended. Please contact the administrator.'
  if (m.includes('network') || m.includes('failed to fetch')) return 'Could not reach the sign-in service. Check your connection and try again.'
  return e?.message ? 'Something went wrong: ' + e.message : 'Something went wrong. Please try again.'
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const [status, setStatus] = useState<AuthStatus>('loading')
  const [user, setUser] = useState<AuthUser | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [recovery, setRecovery] = useState(false)
  const [maintenanceMessage, setMaintenanceMessage] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [starting, setStarting] = useState(false)
  const userRef = useRef<AuthUser | null>(null)
  const voluntary = useRef(false)  // true while the user themself is signing out (so no "session ended" message)

  const userKey = status === 'local' ? 'local' : user?.id ?? 'anon'
  // The namespace must be set before any child reads stored state, so it is assigned during render, not in an effect.
  setSessionNamespace(status === 'loading' ? '' : userKey)

  const setUserBoth = (u: AuthUser | null) => { userRef.current = u; setUser(u) }

  /** Load the verified profile for the current session. */
  const applySession = useCallback(async (session: Session | null) => {
    if (!session) { setUserBoth(null); setStatus('signedOut'); return }
    try {
      const me = await request<{ user: AuthUser }>('/me')
      setUserBoth(me.user)
      setStatus('signedIn')
    } catch (e) {
      if (e instanceof ApiError && e.code === 'maintenance') { setUserBoth(null); setMaintenanceMessage(e.title); setStatus('maintenance'); return }
      if (e instanceof ApiError && e.code === 'account_suspended') { setUserBoth(null); setStatus('suspended'); return }
      if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
        await getSupabase().auth.signOut({ scope: 'local' }).catch(() => undefined)
        setNotice(e.status === 401 ? 'Your session has expired. Please sign in again.' : e.title)
        setUserBoth(null); setStatus('signedOut'); return
      }
      setStatus('unreachable')
    }
  }, [])

  // ----------------------------------------------------------------------------------------------- bootstrap
  useEffect(() => {
    let cancelled = false
    let unsubscribe: (() => void) | undefined
    const abort = new AbortController()
    ;(async () => {
      setStatus('loading')
      setStarting(false)
      let mode = 'local'
      try {
        // The free-plan API sleeps when idle; keep asking while it wakes up, and say so once the wait is noticeable.
        const r = await fetchWhileWaking(`${API_BASE}/api/config`, { signal: abort.signal, onSlow: () => { if (!cancelled) setStarting(true) } })
        if (!r.ok) throw new Error(String(r.status))
        mode = (await r.json())?.auth?.mode ?? 'local'
      } catch { if (!cancelled) { setStarting(false); setStatus('unreachable') } return }
      if (cancelled) return
      setStarting(false)
      if (mode !== 'supabase') { setAuthHooks(null); setStatus('local'); return }
      if (!supabaseConfigured) { setStatus('misconfigured'); return }

      const sb = getSupabase()
      setAuthHooks({
        getToken: async () => (await sb.auth.getSession()).data.session?.access_token ?? null,
        refresh: async () => (await sb.auth.refreshSession()).data.session?.access_token ?? null,
        onUnauthorized: () => {
          void sb.auth.signOut({ scope: 'local' }).then(() => { if (!voluntary.current) setNotice('Your session has expired. Please sign in again.') })
        },
        onSuspended: () => { setUserBoth(null); setStatus('suspended') },
        onMaintenance: (m) => { setUserBoth(null); setMaintenanceMessage(m); setStatus('maintenance') },
      })
      const { data } = sb.auth.onAuthStateChange((event, session) => {
        // (Supabase advises not awaiting its own calls inside this callback, so the work is deferred.)
        setTimeout(() => {
          if (cancelled) return
          if (event === 'PASSWORD_RECOVERY') { setRecovery(true); void applySession(session) }
          else if (event === 'SIGNED_IN') { if (session?.user.id !== userRef.current?.id) void applySession(session) }
          else if (event === 'SIGNED_OUT') {
            if (userRef.current && !voluntary.current) setNotice('You have been signed out. Please sign in again.')
            setUserBoth(null); setRecovery(false); setStatus('signedOut')
          }
        }, 0)
      })
      unsubscribe = () => data.subscription.unsubscribe()
      const { data: s } = await sb.auth.getSession()
      if (!cancelled) await applySession(s.session)
    })()
    return () => { cancelled = true; abort.abort(); unsubscribe?.() }
  }, [attempt, applySession])

  // Cached query results belong to one account: drop them whenever the account changes.
  const lastKey = useRef(userKey)
  useEffect(() => { if (lastKey.current !== userKey) { lastKey.current = userKey; qc.clear() } }, [userKey, qc])

  // ----------------------------------------------------------------------------------------------- actions
  const signIn = useCallback<AuthCtx['signIn']>(async (email, password, remember) => {
    setRememberChoice(remember)
    setNotice(null)
    const { error } = await getSupabase().auth.signInWithPassword({ email: email.trim(), password })
    return error ? { error: friendlyAuthError(error) } : {}
  }, [])

  const signUp = useCallback<AuthCtx['signUp']>(async (fullName, email, password) => {
    setRememberChoice(true)
    const { data, error } = await getSupabase().auth.signUp({
      email: email.trim(), password, options: { data: { full_name: fullName.trim() }, emailRedirectTo: window.location.origin },
    })
    if (error) return { error: friendlyAuthError(error) }
    // With email confirmation switched on there is no session yet. The same message is shown whether or not the address was already registered.
    return data.session ? {} : { info: 'Check your email: we sent a confirmation link. Open it to activate your account, then sign in.' }
  }, [])

  const signInWithGoogle = useCallback<AuthCtx['signInWithGoogle']>(async (remember) => {
    setRememberChoice(remember)
    const { error } = await getSupabase().auth.signInWithOAuth({ provider: 'google', options: { redirectTo: window.location.origin } })
    return error ? { error: friendlyAuthError(error) } : {}
  }, [])

  const sendPasswordReset = useCallback<AuthCtx['sendPasswordReset']>(async (email) => {
    const { error } = await getSupabase().auth.resetPasswordForEmail(email.trim(), { redirectTo: window.location.origin })
    if (error && (error.status === 429 || /rate limit/i.test(error.message))) return { error: friendlyAuthError(error) }
    // Identical answer for known and unknown addresses, so this cannot be used to discover who has an account.
    return { info: 'If an account exists for that email, a reset link is on its way.' }
  }, [])

  const updatePassword = useCallback<AuthCtx['updatePassword']>(async (password) => {
    const { error } = await getSupabase().auth.updateUser({ password })
    if (error) return { error: friendlyAuthError(error) }
    setRecovery(false)
    return { info: 'Your password has been updated.' }
  }, [])

  const signOut = useCallback(async () => {
    voluntary.current = true
    try { await getSupabase().auth.signOut() } catch { /* already signed out */ }
    voluntary.current = false
    setNotice(null); setRecovery(false); setUserBoth(null)
    setStatus(supabaseConfigured ? 'signedOut' : 'local')
    qc.clear()
  }, [qc])

  const value = useMemo<AuthCtx>(() => ({
    status, ready: status !== 'loading', starting, user, userKey, notice, maintenanceMessage, clearNotice: () => setNotice(null), recovery,
    signIn, signUp, signInWithGoogle, sendPasswordReset, updatePassword, signOut, retry: () => setAttempt((n) => n + 1),
  }), [status, starting, user, userKey, notice, maintenanceMessage, recovery, signIn, signUp, signInWithGoogle, sendPasswordReset, updatePassword, signOut])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
