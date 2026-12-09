import { fireEvent, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fakeAuth, json, renderWithAuth } from '@/test/auth'
import AdminApp from './AdminApp'

const BOSS = { id: 'u-boss', email: 'boss@example.com', full_name: 'Boss', role: 'admin' as const, super_admin: true }
const auth = () => fakeAuth({ status: 'signedIn', user: BOSS, userKey: 'u-boss' })

beforeEach(() => {
  window.history.pushState({}, '', '/admin')
  // Every admin page loads data; these tests are about the menu, so answer everything with an empty error.
  vi.stubGlobal('fetch', vi.fn(() => json({ error: { title: 'not under test' } }, 500)))
})
afterEach(() => { vi.unstubAllGlobals(); document.body.style.overflow = '' })

const menuButton = () => screen.getByRole('button', { name: /open menu|close menu/i })
const panel = () => document.getElementById('admin-menu')!
const isOpen = () => !panel().className.split(/\s+/).includes('hidden')

describe('admin navigation on small screens', () => {
  it('starts closed, with the current section named in the top bar', () => {
    renderWithAuth(<AdminApp />, auth())
    expect(isOpen()).toBe(false)
    expect(menuButton().getAttribute('aria-expanded')).toBe('false')
    expect(menuButton().getAttribute('aria-controls')).toBe('admin-menu')
    expect(screen.getByTestId('admin-current-section').textContent).toBe('Overview')
  })

  it('opens as a panel with every section, locks the page behind it, and focuses the current section', async () => {
    renderWithAuth(<AdminApp />, auth())
    await userEvent.click(menuButton())
    expect(isOpen()).toBe(true)
    expect(menuButton().getAttribute('aria-expanded')).toBe('true')
    expect(menuButton().getAttribute('aria-label')).toBe('Close menu')
    const links = within(screen.getByRole('navigation', { name: 'Admin sections' })).getAllByRole('link')
    expect(links.map((l) => l.textContent)).toEqual(['Overview', 'Users', 'Datasets', 'Storage', 'Settings', 'Audit log', 'Monitoring', 'Roles & permissions'])
    expect(document.body.style.overflow).toBe('hidden')
    expect(document.activeElement).toBe(screen.getByRole('link', { name: 'Overview' }))
    expect(screen.getByTestId('admin-menu-backdrop')).toBeTruthy()
  })

  it('choosing a section goes there and closes the menu', async () => {
    renderWithAuth(<AdminApp />, auth())
    await userEvent.click(menuButton())
    await userEvent.click(screen.getByRole('link', { name: 'Storage' }))
    expect(window.location.pathname).toBe('/admin/storage')
    expect(isOpen()).toBe(false)
    expect(screen.getByTestId('admin-current-section').textContent).toBe('Storage')
    expect(screen.getByRole('link', { name: 'Storage' }).getAttribute('aria-current')).toBe('page')
    expect(document.body.style.overflow).toBe('')
  })

  it('closes with Escape (focus back on the button) and with a tap outside', async () => {
    renderWithAuth(<AdminApp />, auth())
    await userEvent.click(menuButton())
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(isOpen()).toBe(false)
    expect(document.activeElement).toBe(menuButton())

    await userEvent.click(menuButton())
    await userEvent.click(screen.getByTestId('admin-menu-backdrop'))
    expect(isOpen()).toBe(false)
    expect(screen.queryByTestId('admin-menu-backdrop')).toBeNull()
  })

  it('keeps "Back to the app" and the signed-in email inside the menu', async () => {
    renderWithAuth(<AdminApp />, auth())
    const inMenu = within(panel())
    expect(inMenu.getByRole('link', { name: /Back to the app/ }).getAttribute('href')).toBe('/')
    expect(inMenu.getByText('boss@example.com')).toBeTruthy()
  })
})
