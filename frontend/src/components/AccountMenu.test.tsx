import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { fakeAuth, renderWithAuth } from '@/test/auth'
import AccountMenu from './AccountMenu'

const user = { id: 'u1', email: 'hani@example.com', full_name: 'Hani Ajami', role: 'client' as const }

describe('AccountMenu', () => {
  it('shows the account and signs out', async () => {
    const auth = fakeAuth({ status: 'signedIn', user, userKey: 'u1' }); renderWithAuth(<AccountMenu />, auth)
    await userEvent.click(screen.getByRole('button', { name: 'Account: Hani Ajami' }))
    expect(screen.getByText('hani@example.com')).toBeTruthy(); expect(screen.getByText('Client')).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: /Sign out/ }))
    expect(auth.signOut).toHaveBeenCalled()
  })
  it('labels administrators', async () => {
    renderWithAuth(<AccountMenu />, fakeAuth({ status: 'signedIn', user: { ...user, role: 'admin' }, userKey: 'u1' }))
    await userEvent.click(screen.getByRole('button', { name: /Account/ }))
    expect(screen.getByText('Administrator')).toBeTruthy()
  })
  it('offers Sign in to demo visitors', () => {
    renderWithAuth(<AccountMenu />, fakeAuth({ status: 'signedOut' }))
    expect(screen.getByRole('button', { name: /Sign in/ })).toBeTruthy()
  })
  it('renders nothing in local mode', () => {
    const { container } = renderWithAuth(<AccountMenu />, fakeAuth({ status: 'local', userKey: 'local' }))
    expect(container.textContent).toBe('')
  })
})
