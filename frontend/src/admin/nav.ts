import { useCallback, useEffect, useState } from 'react'

export const ADMIN_PAGES = [
  { key: 'overview', path: '/admin', label: 'Overview' },
  { key: 'users', path: '/admin/users', label: 'Users' },
  { key: 'datasets', path: '/admin/datasets', label: 'Datasets' },
  { key: 'storage', path: '/admin/storage', label: 'Storage' },
  { key: 'settings', path: '/admin/settings', label: 'Settings' },
  { key: 'audit', path: '/admin/audit', label: 'Audit log' },
  { key: 'monitoring', path: '/admin/monitoring', label: 'Monitoring' },
  { key: 'permissions', path: '/admin/permissions', label: 'Roles & permissions' },
] as const
export type AdminKey = (typeof ADMIN_PAGES)[number]['key']

export const isAdminPath = (p: string) => p === '/admin' || p.startsWith('/admin/')

/** Minimal client-side routing for the admin area (history API; the backend and Netlify both serve index.html for /admin/*). */
export function useAdminRoute(): [AdminKey, (k: AdminKey) => void] {
  const read = (): AdminKey => ADMIN_PAGES.find((p) => p.path === window.location.pathname.replace(/\/$/, ''))?.key ?? 'overview'
  const [key, setKey] = useState<AdminKey>(read)
  useEffect(() => { const f = () => setKey(read()); window.addEventListener('popstate', f); return () => window.removeEventListener('popstate', f) }, [])
  const go = useCallback((k: AdminKey) => { window.history.pushState({}, '', ADMIN_PAGES.find((p) => p.key === k)!.path); setKey(k) }, [])
  return [key, go]
}

/** Move to another admin address without reloading (used by links between sections, e.g. a dataset's owner). */
export function adminNavigate(href: string) {
  window.history.pushState({}, '', href)
  window.dispatchEvent(new PopStateEvent('popstate'))
}
