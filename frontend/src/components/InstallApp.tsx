import { useState } from 'react'
import { Download, Share } from 'lucide-react'
import { install, useInstallState } from '@/lib/install'

/**
 * "Install app" control. Shows only where it can do something: Chrome/Edge/Android (opens the browser's install
 * dialog) and iPhone/iPad Safari (explains Share > Add to Home Screen). Hidden inside the installed app and in
 * browsers that cannot install from the page.
 */
export default function InstallApp({ variant = 'page' }: { variant?: 'page' | 'menu' }) {
  const state = useInstallState()
  const [showIosHelp, setShowIosHelp] = useState(false)
  if (state !== 'available' && state !== 'ios') return null

  const cls = variant === 'menu' ? 'btn btn-quiet mt-1 w-full justify-start' : 'btn w-full'
  if (state === 'available') {
    return (
      <button type="button" className={cls} onClick={() => void install()}>
        <Download size={14} aria-hidden />Install app
      </button>
    )
  }
  return (
    <div>
      <button type="button" className={cls} aria-expanded={showIosHelp} onClick={() => setShowIosHelp((v) => !v)}>
        <Download size={14} aria-hidden />Install app
      </button>
      {showIosHelp && (
        <p className="mt-2 text-xs text-muted" role="note">
          In Safari, tap <Share size={12} className="inline align-[-2px]" aria-label="Share" /> Share, then <strong>Add to Home Screen</strong>.
        </p>
      )}
    </div>
  )
}
