import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchWhileWaking, WakeTimeout, wakeTiming } from './wake'

const ok = (body: unknown = { ok: true }) => new Response(JSON.stringify(body), { status: 200 })
const status = (s: number) => new Response('x', { status: s })
const saved = { ...wakeTiming }

beforeEach(() => { Object.assign(wakeTiming, { slowAfterMs: 30, deadlineMs: 400, attemptTimeoutMs: 100, retryEveryMs: 10 }) })
afterEach(() => { vi.unstubAllGlobals(); Object.assign(wakeTiming, saved) })

describe('fetchWhileWaking', () => {
  it('returns the first real answer without retrying or reporting a slow start', async () => {
    const f = vi.fn(async () => ok()); vi.stubGlobal('fetch', f)
    const onSlow = vi.fn()
    const r = await fetchWhileWaking('/api/config', { onSlow })
    expect(r.status).toBe(200); expect(f).toHaveBeenCalledTimes(1)
    await new Promise((res) => setTimeout(res, 50))
    expect(onSlow).not.toHaveBeenCalled()
  })

  it('keeps retrying through gateway errors while the server wakes, and reports the slow start', async () => {
    let n = 0
    const f = vi.fn(async () => { n += 1; if (n < 4) { await new Promise((res) => setTimeout(res, 15)); return status([502, 503, 504][n - 1]) } return ok() })
    vi.stubGlobal('fetch', f)
    const onSlow = vi.fn()
    const r = await fetchWhileWaking('/api/config', { onSlow })
    expect(r.status).toBe(200); expect(f).toHaveBeenCalledTimes(4); expect(onSlow).toHaveBeenCalledTimes(1)
  })

  it('retries network failures', async () => {
    let n = 0
    vi.stubGlobal('fetch', vi.fn(async () => { n += 1; if (n < 3) throw new TypeError('Failed to fetch'); return ok() }))
    expect((await fetchWhileWaking('/api/config')).status).toBe(200)
    expect(n).toBe(3)
  })

  it('abandons a hanging attempt and tries again', async () => {
    let n = 0
    vi.stubGlobal('fetch', vi.fn((_u: string, init?: RequestInit) => {
      n += 1
      if (n === 1) return new Promise<Response>((_res, rej) => init?.signal?.addEventListener('abort', () => rej(new DOMException('Aborted', 'AbortError'))))
      return Promise.resolve(ok())
    }))
    expect((await fetchWhileWaking('/api/config')).status).toBe(200)
    expect(n).toBe(2)
  })

  it.each([400, 401, 404, 500])('returns a real %i answer at once instead of retrying', async (s) => {
    const f = vi.fn(async () => status(s)); vi.stubGlobal('fetch', f)
    expect((await fetchWhileWaking('/api/config')).status).toBe(s); expect(f).toHaveBeenCalledTimes(1)
  })

  it('gives up with WakeTimeout at the deadline', async () => {
    Object.assign(wakeTiming, { deadlineMs: 120 })
    const f = vi.fn(async () => status(503)); vi.stubGlobal('fetch', f)
    const t0 = Date.now()
    await expect(fetchWhileWaking('/api/config')).rejects.toBeInstanceOf(WakeTimeout)
    expect(Date.now() - t0).toBeLessThan(1000); expect(f.mock.calls.length).toBeGreaterThan(1)
  })

  it('stops when the caller aborts (page left or retried) and does not report a slow start afterwards', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => status(503)))
    const c = new AbortController(); const onSlow = vi.fn()
    const p = fetchWhileWaking('/api/config', { signal: c.signal, onSlow })
    c.abort()
    await expect(p).rejects.toBeTruthy()
    await new Promise((res) => setTimeout(res, 60))
    expect(onSlow).not.toHaveBeenCalled()
  })
})
