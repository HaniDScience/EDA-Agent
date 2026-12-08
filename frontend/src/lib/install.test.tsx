import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'
import InstallApp from '@/components/InstallApp'
import { _resetInstallForTests, getInstallState, initInstallPrompt, install } from './install'

const realUA = navigator.userAgent
const setUA = (ua: string, touch = 0) => {
  Object.defineProperty(navigator, 'userAgent', { value: ua, configurable: true })
  Object.defineProperty(navigator, 'maxTouchPoints', { value: touch, configurable: true })
}
const setStandalone = (on: boolean) => {
  window.matchMedia = vi.fn().mockImplementation((q: string) => ({ matches: on && q.includes('standalone'), media: q, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
}
/** A fake `beforeinstallprompt` event whose dialog answers `outcome`. */
const offer = (outcome: 'accepted' | 'dismissed' = 'accepted') => {
  const e = new Event('beforeinstallprompt', { cancelable: true }) as Event & { prompt: () => Promise<void>; userChoice: Promise<{ outcome: string }> }
  e.prompt = vi.fn(async () => undefined)
  e.userChoice = Promise.resolve({ outcome })
  return e
}

const CHROME_ANDROID = 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36'
const IPHONE_SAFARI = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1'
const IPHONE_CHROME = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/131.0 Mobile/15E148 Safari/604.1'
const IPAD_AS_MAC = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15'

beforeAll(() => initInstallPrompt())
beforeEach(() => { _resetInstallForTests(); setStandalone(false); setUA(CHROME_ANDROID) })
afterEach(() => { setUA(realUA) })

describe('install state', () => {
  it('shows nothing until the browser offers installation', () => {
    render(<InstallApp />)
    expect(getInstallState()).toBe('unavailable')
    expect(screen.queryByRole('button', { name: /install app/i })).toBeNull()
  })

  it('keeps the browser offer, shows the button, and opens the browser dialog on click', async () => {
    render(<InstallApp />)
    const e = offer('accepted')
    act(() => { window.dispatchEvent(e) })
    expect(e.defaultPrevented).toBe(true) // we show our own button instead of the mini-infobar
    const btn = screen.getByRole('button', { name: /install app/i })
    await act(async () => { fireEvent.click(btn) })
    expect(e.prompt).toHaveBeenCalledTimes(1)
    expect(getInstallState()).toBe('installed')
    expect(screen.queryByRole('button', { name: /install app/i })).toBeNull()
  })

  it('after a dismissed dialog the offer is used up and the button disappears until the browser offers again', async () => {
    render(<InstallApp />)
    act(() => { window.dispatchEvent(offer('dismissed')) })
    await act(async () => { expect(await install()).toBe('dismissed') })
    expect(getInstallState()).toBe('unavailable')
    expect(screen.queryByRole('button', { name: /install app/i })).toBeNull()
    act(() => { window.dispatchEvent(offer()) })
    expect(screen.getByRole('button', { name: /install app/i })).toBeTruthy()
  })

  it('hides everything once the browser reports the app installed', () => {
    render(<InstallApp />)
    act(() => { window.dispatchEvent(offer()) })
    act(() => { window.dispatchEvent(new Event('appinstalled')) })
    expect(screen.queryByRole('button', { name: /install app/i })).toBeNull()
  })

  it('shows nothing inside the installed app, even if an offer arrives', () => {
    setStandalone(true)
    render(<InstallApp />)
    act(() => { window.dispatchEvent(offer()) })
    expect(getInstallState()).toBe('installed')
    expect(screen.queryByRole('button', { name: /install app/i })).toBeNull()
  })

  it('on iPhone Safari explains Share > Add to Home Screen', () => {
    setUA(IPHONE_SAFARI, 5)
    render(<InstallApp />)
    expect(getInstallState()).toBe('ios')
    fireEvent.click(screen.getByRole('button', { name: /install app/i }))
    expect(screen.getByRole('note').textContent).toMatch(/Add to Home Screen/)
  })

  it('treats an iPad that reports itself as a Mac as iOS, but not a real Mac', () => {
    setUA(IPAD_AS_MAC, 5)
    expect(getInstallState()).toBe('ios')
    setUA(IPAD_AS_MAC, 0)
    expect(getInstallState()).toBe('unavailable')
  })

  it('does not point Chrome-on-iPhone users at a Safari-only step', () => {
    setUA(IPHONE_CHROME, 5)
    expect(getInstallState()).toBe('unavailable')
  })
})
