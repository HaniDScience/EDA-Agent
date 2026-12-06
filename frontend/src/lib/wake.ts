/**
 * Waiting for a backend that may be asleep.
 *
 * On Render's free plan the API stops after 15 minutes without requests. The next request wakes it, which takes
 * roughly 30-60 seconds; meanwhile requests hang or get a 502/503/504 from Render's proxy. fetchWhileWaking keeps
 * trying until the server answers or the deadline passes, and tells the caller once the wait has become noticeable
 * so the page can say what is happening instead of showing a bare spinner.
 */

export const wakeTiming = {
  /** After this long without an answer the caller is told the server is starting (onSlow). */
  slowAfterMs: 4000,
  /** Give up after this long in total; the caller then shows "cannot reach the server" with a retry button. */
  deadlineMs: 90_000,
  /** One attempt is abandoned after this long, then retried. */
  attemptTimeoutMs: 25_000,
  /** Pause between attempts after a failed one. */
  retryEveryMs: 3000,
}

/** Gateway answers a sleeping or still-starting server gets from the hosting proxy. Anything else is a real answer. */
const WAKING_STATUSES = new Set([502, 503, 504])

export class WakeTimeout extends Error {
  constructor() { super('The server did not answer in time.') }
}

const sleep = (ms: number, signal?: AbortSignal) => new Promise<void>((resolve, reject) => {
  const t = setTimeout(resolve, ms)
  signal?.addEventListener('abort', () => { clearTimeout(t); reject(signal.reason ?? new DOMException('Aborted', 'AbortError')) }, { once: true })
})

/**
 * fetch(url) until it returns a response that is not a gateway error. Network failures, timeouts and 502/503/504 are
 * retried until wakeTiming.deadlineMs; any other response (2xx, 4xx, 500) is returned as is. Throws WakeTimeout at the
 * deadline, or the abort reason if `signal` is aborted.
 */
export async function fetchWhileWaking(url: string, opts: { onSlow?: () => void; signal?: AbortSignal; init?: RequestInit } = {}): Promise<Response> {
  const { onSlow, signal, init } = opts
  const started = Date.now()
  const slowTimer = setTimeout(() => { if (!signal?.aborted) onSlow?.() }, wakeTiming.slowAfterMs)
  try {
    for (;;) {
      if (signal?.aborted) throw signal.reason ?? new DOMException('Aborted', 'AbortError')
      const left = wakeTiming.deadlineMs - (Date.now() - started)
      if (left <= 0) throw new WakeTimeout()
      const attempt = new AbortController()
      const stop = () => attempt.abort()
      signal?.addEventListener('abort', stop, { once: true })
      const timer = setTimeout(stop, Math.min(wakeTiming.attemptTimeoutMs, left))
      try {
        const r = await fetch(url, { ...init, signal: attempt.signal })
        if (!WAKING_STATUSES.has(r.status)) return r
      } catch (e) {
        if (signal?.aborted) throw signal.reason ?? e
        // network error or this attempt timed out: the server may still be starting
      } finally {
        clearTimeout(timer)
        signal?.removeEventListener('abort', stop)
      }
      const wait = Math.min(wakeTiming.retryEveryMs, wakeTiming.deadlineMs - (Date.now() - started))
      if (wait > 0) await sleep(wait, signal)
    }
  } finally {
    clearTimeout(slowTimer)
  }
}
