import { afterEach } from 'vitest'
import { cleanup } from '@testing-library/react'
import { wakeTiming } from '@/lib/wake'

// Tests must not wait the real 90 s for a "sleeping" backend; wake.test.ts sets its own values per case.
Object.assign(wakeTiming, { slowAfterMs: 40, deadlineMs: 400, attemptTimeoutMs: 150, retryEveryMs: 20 })

afterEach(() => {
  cleanup()
  localStorage.clear()
})

// jsdom lacks these; the app only calls them for scrolling.
window.scrollTo = (() => undefined) as typeof window.scrollTo
