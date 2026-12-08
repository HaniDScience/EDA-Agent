import * as Popover from '@radix-ui/react-popover'
import { LogIn, LogOut, ShieldCheck } from 'lucide-react'
import { useAuth } from '@/lib/auth'
import { useApp } from '@/lib/state'
import InstallApp from './InstallApp'

/** Header control: who is signed in and how to sign out; a Sign in button for visitors using the public demo. Hidden in local mode. */
export default function AccountMenu() {
  const { status, user, signOut } = useAuth()
  const { setDataset } = useApp()
  if (status === 'signedOut') {
    return <button className="btn" onClick={() => setDataset(null)}><LogIn size={14} /><span className="hidden sm:inline">Sign in</span></button>
  }
  if (status !== 'signedIn' || !user) return null
  const label = user.full_name || user.email
  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <button className="btn btn-quiet gap-2 px-1.5" aria-label={`Account: ${label}`}>
          <span className="flex h-7 w-7 items-center justify-center rounded-full bg-accent text-xs font-semibold text-white" aria-hidden>{label.trim().charAt(0).toUpperCase()}</span>
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content align="end" sideOffset={6} collisionPadding={12} className="z-50 w-64 max-w-[92vw] rounded-md border border-strong bg-surface p-3 shadow-lg">
          <div className="min-w-0 border-b border-line pb-2.5">
            <div className="truncate text-sm font-medium">{user.full_name || 'Your account'}</div>
            <div className="truncate text-xs text-muted">{user.email}</div>
            <span className="mt-1.5 inline-block rounded bg-sunken px-1.5 py-px text-2xs text-muted">{user.role === 'admin' ? 'Administrator' : 'Client'}</span>
          </div>
          {user.super_admin && <a className="btn btn-quiet mt-2 w-full justify-start" href="/admin"><ShieldCheck size={14} />Admin panel</a>}
          <InstallApp variant="menu" />
          <button className="btn btn-quiet mt-1 w-full justify-start" onClick={() => void signOut()}><LogOut size={14} />Sign out</button>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}
