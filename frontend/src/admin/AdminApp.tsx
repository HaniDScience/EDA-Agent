import clsx from 'clsx'
import { useEffect, useRef, useState } from 'react'
import { Activity, ArrowLeft, Database, HardDrive, KeyRound, LayoutDashboard, Menu, ScrollText, Settings as SettingsIcon, ShieldCheck, Users as UsersIcon, X, type LucideIcon } from 'lucide-react'
import { useAuth } from '@/lib/auth'
import { ADMIN_PAGES, AdminKey, useAdminRoute } from './nav'
import Overview from './pages/Overview'
import AuditLog from './pages/AuditLog'
import Users from './pages/Users'
import Datasets from './pages/Datasets'
import Storage from './pages/Storage'
import Settings from './pages/Settings'
import Monitoring from './pages/Monitoring'
import Permissions from './pages/Permissions'

const PAGES: Record<AdminKey, () => JSX.Element> = { overview: Overview, users: Users, datasets: Datasets, storage: Storage, settings: Settings, audit: AuditLog, monitoring: Monitoring, permissions: Permissions }
const ICONS: Record<AdminKey, LucideIcon> = { overview: LayoutDashboard, users: UsersIcon, datasets: Database, storage: HardDrive, settings: SettingsIcon, audit: ScrollText, monitoring: Activity, permissions: KeyRound }

/**
 * The Super Admin Control Panel shell. Rendered only when the backend says this account is the super admin; the API
 * enforces it again on every call.
 *
 * Layout: a sidebar from the `lg` breakpoint up; below it a sticky top bar with the current section and a menu
 * button that opens the same navigation as a panel (one <nav> for both, so links and their names never diverge).
 */
export default function AdminApp() {
  const { user } = useAuth()
  const [page, go] = useAdminRoute()
  const [visits, setVisits] = useState(0) // (clicking the current section again resets it, e.g. back from a user's detail to the list)
  const [menuOpen, setMenuOpen] = useState(false)
  const menuButton = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const Page = PAGES[page]
  const current = ADMIN_PAGES.find((p) => p.key === page)!
  const CurrentIcon = ICONS[page]

  // While the phone menu is open: Escape closes it, the page behind does not scroll, and focus starts in the menu.
  useEffect(() => {
    if (!menuOpen) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { setMenuOpen(false); menuButton.current?.focus() } }
    window.addEventListener('keydown', onKey)
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    panel.current?.querySelector<HTMLElement>('a[aria-current="page"], a')?.focus()
    return () => { window.removeEventListener('keydown', onKey); document.body.style.overflow = overflow }
  }, [menuOpen])

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[220px_1fr]" data-testid="admin-app">
      <aside className="sticky top-0 z-40 border-b border-line bg-surface lg:static lg:min-h-screen lg:border-b-0 lg:border-r">
        <div className="flex h-14 items-center gap-2 px-4 lg:h-auto lg:py-3.5">
          <ShieldCheck size={18} className="shrink-0 text-accent" aria-hidden />
          <div className="min-w-0 flex-1 leading-tight">
            <div className="text-sm font-semibold">Super Admin</div>
            <div className="truncate text-2xs text-muted">
              <span className="hidden lg:inline">EDA Analyst control panel</span>
              <span className="inline-flex items-center gap-1 lg:hidden" data-testid="admin-current-section"><CurrentIcon size={11} aria-hidden />{current.label}</span>
            </div>
          </div>
          <button ref={menuButton} type="button" className="btn btn-quiet -mr-2 px-2.5 lg:hidden"
            aria-expanded={menuOpen} aria-controls="admin-menu" aria-label={menuOpen ? 'Close menu' : 'Open menu'}
            onClick={() => setMenuOpen((o) => !o)}>
            {menuOpen ? <X size={20} aria-hidden /> : <Menu size={20} aria-hidden />}
          </button>
        </div>

        <div id="admin-menu" ref={panel}
          className={clsx(
            'lg:block',
            menuOpen
              ? 'absolute inset-x-0 top-full max-h-[calc(100dvh-3.5rem)] overflow-y-auto border-b border-line bg-surface shadow-lg'
              : 'hidden',
            'lg:static lg:max-h-none lg:overflow-visible lg:border-b-0 lg:shadow-none',
          )}>
          <nav aria-label="Admin sections" className="flex flex-col gap-0.5 p-2">
            {ADMIN_PAGES.map((p) => {
              const Icon = ICONS[p.key]
              return (
                <a key={p.key} href={p.path} aria-current={page === p.key ? 'page' : undefined}
                  onClick={(e) => { if (!e.metaKey && !e.ctrlKey) { e.preventDefault(); go(p.key); setVisits((v) => v + 1); setMenuOpen(false) } }}
                  className={clsx('flex items-center gap-3 rounded-md px-3 py-2.5 text-sm lg:py-2',
                    page === p.key ? 'bg-accent-soft font-medium text-accent' : 'text-muted hover:bg-sunken hover:text-ink')}>
                  <Icon size={16} className="shrink-0" aria-hidden />
                  {p.label}
                </a>
              )
            })}
          </nav>
          <div className="border-t border-line px-4 py-3 text-xs text-muted lg:mt-4">
            <div className="truncate" title={user?.email}>{user?.email}</div>
            <a className="mt-2 inline-flex items-center gap-1 text-accent hover:underline" href="/"><ArrowLeft size={12} />Back to the app</a>
          </div>
        </div>
      </aside>

      {menuOpen && <div className="fixed inset-0 z-30 bg-black/50 lg:hidden" aria-hidden onClick={() => setMenuOpen(false)} data-testid="admin-menu-backdrop" />}

      <main className="min-w-0 px-4 py-5 sm:px-6 lg:px-8">
        <Page key={`${page}-${visits}`} />
      </main>
    </div>
  )
}
