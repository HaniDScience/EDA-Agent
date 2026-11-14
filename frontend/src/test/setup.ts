import { afterEach } from 'vitest'
import { cleanup } from '@testing-library/react'

afterEach(() => {
  cleanup()
  localStorage.clear()
})

// jsdom lacks these; the app only calls them for scrolling.
window.scrollTo = (() => undefined) as typeof window.scrollTo
