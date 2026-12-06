import { useEffect } from 'react'
import { authFetch } from '@/lib/api'

/** Tells the backend this signed-in person is here (about once a minute, only while the tab is visible). Failures are ignored. */
export function usePresence(enabled: boolean) {
  useEffect(() => {
    if (!enabled) return
    const beat = () => { if (document.visibilityState === 'visible') void authFetch('/presence/heartbeat', { method: 'POST' }).catch(() => undefined) }
    beat()
    const t = setInterval(beat, 60_000)
    document.addEventListener('visibilitychange', beat)
    return () => { clearInterval(t); document.removeEventListener('visibilitychange', beat) }
  }, [enabled])
}
