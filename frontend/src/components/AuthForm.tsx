import { Eye, EyeOff } from 'lucide-react'
import { forwardRef, InputHTMLAttributes, useState } from 'react'

export const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

/** A password field with a show/hide toggle. */
export const PasswordInput = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & { label: string; error?: string | null; hint?: string }>(
  function PasswordInput({ label, error, hint, id, ...rest }, ref) {
    const [show, setShow] = useState(false)
    const fid = id ?? `pw-${label.replace(/\W+/g, '-').toLowerCase()}`
    return (
      <div className="flex flex-col gap-1">
        <label htmlFor={fid} className="label">{label}</label>
        <div className="relative">
          <input ref={ref} id={fid} type={show ? 'text' : 'password'} className="input pr-10" aria-invalid={!!error} aria-describedby={error ? `${fid}-err` : hint ? `${fid}-hint` : undefined} {...rest} />
          <button type="button" onClick={() => setShow(!show)} aria-label={show ? 'Hide password' : 'Show password'} aria-pressed={show}
            className="absolute inset-y-0 right-0 flex w-10 items-center justify-center text-muted hover:text-ink">
            {show ? <EyeOff size={16} /> : <Eye size={16} />}
          </button>
        </div>
        {error ? <p id={`${fid}-err`} role="alert" className="text-xs text-sev-high">{error}</p> : hint ? <p id={`${fid}-hint`} className="text-xs text-muted">{hint}</p> : null}
      </div>
    )
  },
)

export function TextField({ label, error, id, ...rest }: InputHTMLAttributes<HTMLInputElement> & { label: string; error?: string | null }) {
  const fid = id ?? `f-${label.replace(/\W+/g, '-').toLowerCase()}`
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={fid} className="label">{label}</label>
      <input id={fid} className="input" aria-invalid={!!error} aria-describedby={error ? `${fid}-err` : undefined} {...rest} />
      {error && <p id={`${fid}-err`} role="alert" className="text-xs text-sev-high">{error}</p>}
    </div>
  )
}

export function GoogleButton({ onClick, disabled, children }: { onClick: () => void; disabled?: boolean; children: string }) {
  return (
    <button type="button" className="btn w-full" onClick={onClick} disabled={disabled}>
      <svg width="16" height="16" viewBox="0 0 48 48" aria-hidden><path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.9 6.1C12.4 13.6 17.7 9.5 24 9.5z" /><path fill="#4285F4" d="M46.5 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.7c-.6 3-2.2 5.5-4.7 7.2l7.6 5.9c4.4-4.1 6.9-10.1 6.9-17.6z" /><path fill="#FBBC05" d="M10.5 28.7a14.5 14.5 0 0 1 0-9.4l-7.9-6.1a24 24 0 0 0 0 21.6l7.9-6.1z" /><path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.6-5.9c-2.1 1.4-4.9 2.3-8.3 2.3-6.3 0-11.6-4.1-13.5-9.8l-7.9 6.1C6.5 42.6 14.6 48 24 48z" /></svg>
      {children}
    </button>
  )
}

export function Divider({ children }: { children: string }) {
  return <div className="flex items-center gap-3 text-xs text-faint" role="separator"><span className="h-px flex-1 bg-line" />{children}<span className="h-px flex-1 bg-line" /></div>
}

/** Password rules enforced before the request is sent (Supabase applies its own minimum on top). */
export function passwordProblem(pw: string): string | null {
  if (pw.length < 8) return 'Use at least 8 characters.'
  if (!/[A-Za-z]/.test(pw) || !/\d/.test(pw)) return 'Include at least one letter and one number.'
  return null
}
