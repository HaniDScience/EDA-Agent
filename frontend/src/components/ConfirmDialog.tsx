import { useEffect, useRef } from 'react'

/** Small modal that asks before something irreversible. Escape and the backdrop cancel; focus starts on the safe choice. */
export default function ConfirmDialog({ title, children, confirmLabel, busy, error, onConfirm, onCancel }: {
  title: string; children: React.ReactNode; confirmLabel: string; busy?: boolean; error?: string | null; onConfirm: () => void; onCancel: () => void
}) {
  const cancel = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    cancel.current?.focus()
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape' && !busy) onCancel() }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [busy, onCancel])
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center p-0 sm:items-center sm:p-4" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title">
      <button className="overlay absolute inset-0 bg-black/40" aria-label="Dismiss dialog" tabIndex={-1} onClick={() => { if (!busy) onCancel() }} />
      <div className="drawer relative w-full max-w-md rounded-t-lg border border-strong bg-surface p-5 shadow-2xl sm:rounded-lg">
        <h2 id="confirm-title" className="text-base font-semibold">{title}</h2>
        <div className="mt-2 text-sm leading-relaxed text-muted">{children}</div>
        {error && <p role="alert" className="mt-3 text-sm text-sev-high">{error}</p>}
        <div className="mt-5 flex justify-end gap-2">
          <button ref={cancel} className="btn" onClick={onCancel} disabled={busy}>Cancel</button>
          <button className="btn border-sev-high bg-sev-high text-white hover:bg-sev-high hover:opacity-90" onClick={onConfirm} disabled={busy}>{busy ? 'Deleting…' : confirmLabel}</button>
        </div>
      </div>
    </div>
  )
}
