import { ArrowLeft, BarChart3, FileText, Loader2, ShieldCheck, Sparkles } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { FormEvent, useEffect, useState } from 'react'
import { ApiError, J, request } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { useApp } from '@/lib/state'
import { Divider, EMAIL_RE, GoogleButton, passwordProblem, PasswordInput, TextField } from '@/components/AuthForm'
import { ErrorNote } from '@/components/ui'
import InstallApp from '@/components/InstallApp'

type Mode = 'login' | 'register' | 'forgot'

const FEATURES = [
  { icon: BarChart3, text: 'Profile any CSV in seconds: quality, distributions, relationships, outliers.' },
  { icon: Sparkles, text: 'An AI analyst that only states what the computed numbers support.' },
  { icon: FileText, text: 'Shareable reports, and your analyses saved to your own account.' },
  { icon: ShieldCheck, text: 'Your datasets stay private. Share one only when you choose to.' },
]

/** Sign in / register / forgot password / set a new password. Shown when accounts are on and nobody is signed in. */
export default function AuthPage() {
  const auth = useAuth()
  const { resumeProject } = useApp()
  const [mode, setMode] = useState<Mode>('login')
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [remember, setRemember] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [info, setInfo] = useState<string | null>(null)
  const [touched, setTouched] = useState(false)
  const [demoError, setDemoError] = useState<unknown>(null)
  const [demoBusy, setDemoBusy] = useState(false)

  const cfg = useQuery<J>({ queryKey: ['config'], queryFn: () => request('/config'), retry: false, staleTime: 30_000 })
  const plat = cfg.data?.platform
  const canRegister = plat?.registration_enabled !== false
  const googleOn = plat?.google_auth_enabled !== false
  const demoOn = plat?.features?.demo !== false
  useEffect(() => { if (!canRegister && mode === 'register') setMode('login') }, [canRegister, mode])
  const recovery = auth.recovery
  const switchMode = (m: Mode) => {
    if (m === 'register' && !canRegister) return
    setMode(m); setError(null); setInfo(null); setTouched(false); setPassword(''); setConfirm(''); auth.clearNotice() }

  const problems = {
    name: mode === 'register' && name.trim().length < 2 ? 'Enter your full name.' : null,
    email: !EMAIL_RE.test(email.trim()) ? 'Enter a valid email address.' : null,
    password: mode === 'register' || recovery ? passwordProblem(password) : mode === 'login' && !password ? 'Enter your password.' : null,
    confirm: (mode === 'register' || recovery) && confirm !== password ? 'The passwords do not match.' : null,
  }
  const show = (k: keyof typeof problems) => (touched ? problems[k] : null)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setTouched(true); setError(null); setInfo(null)
    const relevant = recovery ? [problems.password, problems.confirm] : mode === 'forgot' ? [problems.email] : mode === 'login' ? [problems.email, problems.password] : [problems.name, problems.email, problems.password, problems.confirm]
    if (relevant.some(Boolean)) return
    setBusy(true)
    try {
      const r = recovery ? await auth.updatePassword(password)
        : mode === 'login' ? await auth.signIn(email, password, remember)
        : mode === 'register' ? await auth.signUp(name, email, password)
        : await auth.sendPasswordReset(email)
      if (r.error) setError(r.error)
      else if (r.info) setInfo(r.info)
    } finally { setBusy(false) }
  }

  const google = async () => {
    setError(null); setBusy(true)
    const r = await auth.signInWithGoogle(remember)
    if (r.error) { setError(r.error); setBusy(false) } // on success the browser leaves for Google
  }

  const demo = async () => {
    setDemoError(null); setDemoBusy(true)
    try {
      const r = await request('/datasets/demo', {})
      resumeProject({ id: r.id, name: r.name, rows: r.rows, columns: r.columns, role: 'viewer', readOnly: true })
    } catch (e) { setDemoError(e); setDemoBusy(false) }
  }

  const title = recovery ? 'Set a new password' : mode === 'login' ? 'Welcome back' : mode === 'register' ? 'Create your account' : 'Reset your password'
  const subtitle = recovery ? 'Choose a new password for your account.' : mode === 'login' ? 'Sign in to open your projects.' : mode === 'register' ? 'Save your analyses and share datasets with colleagues.' : 'Enter your email and we will send you a reset link.'
  const done = info && (mode === 'register' || mode === 'forgot') && !recovery

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[1.05fr_1fr]">
      <aside className="hidden flex-col justify-between bg-sunken px-12 py-12 lg:flex">
        <div className="flex items-center gap-2">
          <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden><rect width="32" height="32" rx="6" fill="rgb(var(--accent))" /><rect x="7" y="17" width="4" height="8" fill="white" /><rect x="14" y="11" width="4" height="14" fill="white" /><rect x="21" y="6" width="4" height="19" fill="white" /></svg>
          <span className="text-lg font-semibold tracking-tight">EDA Analyst</span>
        </div>
        <div className="max-w-md">
          <h2 className="serif text-3xl leading-tight">Understand your data before you model it.</h2>
          <ul className="mt-8 space-y-4">
            {FEATURES.map((f) => (
              <li key={f.text} className="flex gap-3 text-sm text-muted"><f.icon size={18} className="mt-0.5 shrink-0 text-accent" aria-hidden />{f.text}</li>
            ))}
          </ul>
        </div>
        <p className="text-xs text-faint">Statistics are computed in Python. The AI explains them; it never invents numbers.</p>
      </aside>

      <main className="flex min-h-screen items-center justify-center px-4 py-10 sm:px-8">
        <div className="w-full max-w-sm">
          <div className="mb-6 flex items-center gap-2 lg:hidden">
            <svg width="22" height="22" viewBox="0 0 32 32" aria-hidden><rect width="32" height="32" rx="6" fill="rgb(var(--accent))" /><rect x="7" y="17" width="4" height="8" fill="white" /><rect x="14" y="11" width="4" height="14" fill="white" /><rect x="21" y="6" width="4" height="19" fill="white" /></svg>
            <span className="text-[15px] font-semibold tracking-tight">EDA Analyst</span>
          </div>

          {auth.notice && <p role="status" className="mb-4 rounded-md border border-sev-medium/40 bg-sev-medium/10 px-3 py-2 text-sm">{auth.notice}</p>}

          {done ? (
            <div role="status" data-testid="auth-done">
              <h1 className="text-xl font-semibold tracking-tight">{mode === 'register' ? 'Check your email' : 'Check your inbox'}</h1>
              <p className="mt-2 text-sm text-muted">{info}</p>
              <button className="btn mt-6 w-full" onClick={() => switchMode('login')}><ArrowLeft size={14} />Back to sign in</button>
            </div>
          ) : (
            <form onSubmit={submit} noValidate aria-labelledby="auth-title" className="space-y-4">
              {plat?.maintenance?.enabled && <p role="status" data-testid="maintenance-banner" className="rounded-md border border-sev-medium/40 bg-sev-medium/10 px-3 py-2 text-sm">{plat.maintenance.message || 'The platform is in maintenance mode.'} Only the administrator can sign in right now.</p>}
              <div>
                <h1 id="auth-title" className="text-xl font-semibold tracking-tight">{title}</h1>
                <p className="mt-1 text-sm text-muted">{subtitle}</p>
              </div>

              {!recovery && mode !== 'forgot' && googleOn && (
                <>
                  <GoogleButton onClick={google} disabled={busy}>{mode === 'login' ? 'Continue with Google' : 'Sign up with Google'}</GoogleButton>
                  <Divider>or with email</Divider>
                </>
              )}

              {mode === 'register' && !recovery && <TextField label="Full name" value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" error={show('name')} />}
              {!recovery && <TextField label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" inputMode="email" error={show('email')} />}
              {mode !== 'forgot' && (
                <PasswordInput label={recovery ? 'New password' : 'Password'} value={password} onChange={(e) => setPassword(e.target.value)}
                  autoComplete={mode === 'login' && !recovery ? 'current-password' : 'new-password'} error={show('password')}
                  hint={mode === 'register' || recovery ? 'At least 8 characters, with a letter and a number.' : undefined} />
              )}
              {(mode === 'register' || recovery) && <PasswordInput label="Confirm password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" error={show('confirm')} />}

              {mode === 'login' && !recovery && (
                <div className="flex items-center justify-between text-sm">
                  <label className="flex items-center gap-2 text-muted"><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />Remember me</label>
                  <button type="button" className="font-medium text-accent hover:underline" onClick={() => switchMode('forgot')}>Forgot password?</button>
                </div>
              )}

              {error && <p role="alert" className="rounded-md border border-sev-high/40 bg-sev-high/10 px-3 py-2 text-sm">{error}</p>}
              {info && recovery && <p role="status" className="rounded-md border border-accent/40 bg-accent-soft px-3 py-2 text-sm">{info}</p>}

              <button type="submit" className="btn btn-primary w-full" disabled={busy}>
                {busy && <Loader2 size={14} className="animate-spin" aria-hidden />}
                {recovery ? 'Update password' : mode === 'login' ? 'Sign in' : mode === 'register' ? 'Create account' : 'Send reset link'}
              </button>

              {!recovery && (
                <p className="text-center text-sm text-muted">
                  {mode === 'login' ? (canRegister ? <>New here? <button type="button" className="font-medium text-accent hover:underline" onClick={() => switchMode('register')}>Create an account</button></> : <span data-testid="registration-closed">New registrations are currently closed.</span>)
                    : <>{mode === 'register' ? 'Already have an account? ' : ''}<button type="button" className="font-medium text-accent hover:underline" onClick={() => switchMode('login')}>{mode === 'register' ? 'Sign in' : 'Back to sign in'}</button></>}
                </p>
              )}
            </form>
          )}

          {!recovery && !done && demoOn && (
            <div className="mt-8 border-t border-line pt-5">
              <button className="btn w-full" onClick={demo} disabled={demoBusy}>{demoBusy && <Loader2 size={14} className="animate-spin" aria-hidden />}Explore the demo dataset</button>
              <p className="mt-2 text-center text-xs text-faint">No account needed. The demo is read-only and shared, so nothing you do is saved.</p>
              {!!demoError && <div className="mt-3"><ErrorNote error={demoError as ApiError} /></div>}
            </div>
          )}

          {!recovery && !done && (
            <div className="mt-4">
              <InstallApp />
            </div>
          )}
        </div>
      </main>
    </div>
  )
}
