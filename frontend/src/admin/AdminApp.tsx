import clsx from 'clsx'
import { useState } from 'react'
import { ArrowLeft, ShieldCheck } from 'lucide-react'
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

/** The Super Admin Control Panel shell. Rendered only when the backend says this account is the super admin; the API enforces it again on every call. */
export default function AdminApp() {
  const { user } = useAuth()
  const [page, go] = useAdminRoute()
  const [visits, setVisits] = useState(0) // (clicking the current section again resets it, e.g. back from a user's detail to the list)
  const Page = PAGES[page]
  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[220px_1fr]" data-testid="admin-app">
      <aside className="border-b border-line bg-surface lg:min-h-screen lg:border-b-0 lg:border-r">
        <div className="flex items-center gap-2 px-4 py-3.5">
          <ShieldCheck size={18} className="text-accent" aria-hidden />
          <div className="leading-tight"><div className="text-sm font-semibold">Super Admin</div><div className="text-2xs text-muted">EDA Analyst control panel</div></div>
        </div>
        <nav aria-label="Admin sections" className="flex gap-1 overflow-x-auto px-2 pb-2 lg:flex-col lg:overflow-visible lg:pb-0">
          {ADMIN_PAGES.map((p) => (
            <a key={p.key} href={p.path} aria-current={page === p.key ? 'page' : undefined}
              onClick={(e) => { if (!e.metaKey && !e.ctrlKey) { e.preventDefault(); go(p.key); setVisits((v) => v + 1) } }}
              className={clsx('whitespace-nowrap rounded-md px-3 py-2 text-sm', page === p.key ? 'bg-accent-soft font-medium text-accent' : 'text-muted hover:bg-sunken hover:text-ink')}>{p.label}</a>
          ))}
        </nav>
        <div className="hidden border-t border-line px-4 py-3 text-xs text-muted lg:mt-4 lg:block">
          <div className="truncate" title={user?.email}>{user?.email}</div>
          <a className="mt-2 inline-flex items-center gap-1 text-accent hover:underline" href="/"><ArrowLeft size={12} />Back to the app</a>
        </div>
      </aside>
      <main className="min-w-0 px-4 py-5 sm:px-6 lg:px-8">
        <a className="mb-3 inline-flex items-center gap-1 text-xs text-accent hover:underline lg:hidden" href="/"><ArrowLeft size={12} />Back to the app</a>
        <Page key={`${page}-${visits}`} />
      </main>
    </div>
  )
}
