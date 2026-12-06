import clsx from 'clsx'
import {
  AlertOctagon, BarChart3, Binary, ClipboardList, FileText, Filter, FolderOpen, GitCompareArrows, Grid3x3, LayoutDashboard, LineChart, ListTree, Menu, Moon, ScanSearch,
  ShieldCheck, Sigma, Sparkles, Sun, Upload, Waves, X,
} from 'lucide-react'
import { ReactNode, useEffect, useState } from 'react'
import AccountMenu from './AccountMenu'
import { useAuth } from '@/lib/auth'
import { PageKey, useApp } from '@/lib/state'
import { int } from '@/lib/format'
import { describeFilter } from './FilterPanel'

const NAV: { group: string; items: { key: PageKey; label: string; icon: typeof BarChart3; needs?: 'timeseries' }[] }[] = [
  { group: 'Dataset', items: [{ key: 'projects', label: 'Recent Projects', icon: FolderOpen }, { key: 'overview', label: 'Overview', icon: LayoutDashboard }, { key: 'quality', label: 'Data Quality', icon: ShieldCheck }, { key: 'variables', label: 'Variables', icon: ListTree }] },
  { group: 'Explore', items: [
    { key: 'distributions', label: 'Distributions', icon: BarChart3 }, { key: 'numerical', label: 'Numerical Analysis', icon: Sigma }, { key: 'categorical', label: 'Categorical Analysis', icon: Binary },
    { key: 'relationships', label: 'Relationships', icon: GitCompareArrows }, { key: 'correlations', label: 'Correlations', icon: Grid3x3 },
  ] },
  { group: 'Detect', items: [
    { key: 'outliers', label: 'Outliers', icon: ScanSearch }, { key: 'anomalies', label: 'Anomalies', icon: AlertOctagon }, { key: 'timeseries', label: 'Time Series', icon: LineChart, needs: 'timeseries' },
  ] },
  { group: 'Conclude', items: [{ key: 'insights', label: 'Insights', icon: ClipboardList }, { key: 'analyst', label: 'AI Analyst', icon: Sparkles }, { key: 'report', label: 'Final Report', icon: FileText }] },
]

export default function Shell({ children }: { children: ReactNode }) {
  const auth = useAuth()
  const { dataset, readOnly, page, go, bundle, filters, setFilters, setFilterOpen, theme, toggleTheme, setDataset } = useApp()
  const [open, setOpen] = useState(false)
  const hasTs = !!bundle?.timeseries?.active
  // mobile drawer: Escape closes it, and the page behind does not scroll while it is open
  useEffect(() => {
    if (!open) return
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    window.addEventListener('keydown', h)
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { window.removeEventListener('keydown', h); document.body.style.overflow = prev }
  }, [open])
  useEffect(() => {
    if (!window.matchMedia) return
    const mq = window.matchMedia('(min-width: 1024px)')
    const h = () => { if (mq.matches) setOpen(false) }
    mq.addEventListener?.('change', h)
    return () => mq.removeEventListener?.('change', h)
  }, [])
  const samp = bundle?.sampling
  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[236px_1fr]">
      <aside className={clsx('fixed inset-y-0 left-0 z-30 w-[min(280px,86vw)] overflow-y-auto overscroll-contain lg:w-[236px] border-r border-line bg-surface transition-transform lg:sticky lg:top-0 lg:h-screen lg:translate-x-0', open ? 'translate-x-0 shadow-xl' : '-translate-x-full')}>
        <div className="flex items-center justify-between px-4 pb-3 pt-4">
          <div className="flex items-center gap-2">
            <svg width="22" height="22" viewBox="0 0 32 32" aria-hidden><rect width="32" height="32" rx="6" fill="rgb(var(--accent))" /><rect x="7" y="17" width="4" height="8" fill="white" /><rect x="14" y="11" width="4" height="14" fill="white" /><rect x="21" y="6" width="4" height="19" fill="white" /></svg>
            <span className="text-[15px] font-semibold tracking-tight">EDA Analyst</span>
          </div>
          <button className="btn btn-quiet px-1.5 lg:hidden" onClick={() => setOpen(false)} aria-label="Close menu"><X size={16} /></button>
        </div>
        <nav className="px-2 pb-6" aria-label="Sections">
          {NAV.map((g) => (
            <div key={g.group} className="mt-3">
              <div className="px-2.5 pb-1 text-xs font-medium text-faint">{g.group}</div>
              {g.items.filter((i) => (!i.needs || hasTs) && (i.key !== 'projects' || auth.status !== 'signedOut')).map((i) => (
                <button key={i.key} onClick={() => { go(i.key); setOpen(false) }} aria-current={page === i.key ? 'page' : undefined}
                  className={clsx('flex w-full items-center gap-2.5 rounded px-2.5 py-1.5 text-left text-sm pointer-coarse:min-h-[44px]', page === i.key ? 'bg-accent-soft font-medium text-accent' : 'text-muted hover:bg-sunken hover:text-ink')}>
                  <i.icon size={15} strokeWidth={page === i.key ? 2.2 : 1.8} />{i.label}
                </button>
              ))}
            </div>
          ))}
        </nav>
      </aside>
      {open && <button className="fixed inset-0 z-20 bg-black/30 lg:hidden" aria-label="Close menu" onClick={() => setOpen(false)} />}

      <div className="min-w-0">
        <header className="sticky top-0 z-10 border-b border-line bg-bg/90 backdrop-blur">
          <div className="flex items-center gap-2 px-3 py-2 sm:gap-3 sm:px-4 sm:py-2.5 lg:px-8">
            <button className="btn btn-quiet px-2 lg:hidden" onClick={() => setOpen(true)} aria-label="Open menu" aria-expanded={open}><Menu size={18} /></button>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="truncate text-sm font-semibold">{dataset?.name}</span>
                {readOnly && <span className="rounded border border-line bg-sunken px-1.5 py-px text-2xs text-muted" title="You can explore this dataset but not change it">Read-only</span>}
                <span className="text-xs text-muted">{int(bundle?.dataset?.rows ?? dataset?.rows)} rows × {dataset?.columns} columns</span>
                {filters.length > 0 && (
                  <button onClick={() => setFilterOpen(true)} className="inline-flex items-center gap-1 rounded border border-amber/60 bg-amber/10 px-1.5 py-px text-2xs font-medium text-ink" title={filters.map(describeFilter).join('\n')}>
                    <Filter size={11} />Filtered: {int(bundle?.dataset?.rows)} of {int(bundle?.dataset?.total_rows ?? dataset?.rows)} rows
                  </button>
                )}
                {samp?.sampled && (
                  <span className="inline-flex items-center gap-1 rounded border border-line bg-sunken px-1.5 py-px text-2xs text-muted" title={`Steps on a sample: ${samp.tools_sampled.join(', ') || 'none yet'}`}>
                    <Waves size={11} />Sampling {int(samp.sample_size)} rows in heavy steps
                  </span>
                )}
              </div>
            </div>
            <button className={clsx('btn', filters.length && 'border-amber/60')} onClick={() => setFilterOpen(true)} aria-label={filters.length ? `Filters (${filters.length} active)` : 'Filters'}><Filter size={14} /><span className="max-[420px]:hidden">Filters</span>{filters.length > 0 && <span className="rounded-full bg-amber px-1.5 text-2xs font-semibold text-black">{filters.length}</span>}</button>
            <button className="btn btn-quiet px-2" onClick={toggleTheme} aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}>{theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}</button>
            <button className="btn" onClick={() => { setFilters([]); setDataset(null) }}><Upload size={14} /><span className="hidden sm:inline">{auth.status === 'signedOut' ? 'Upload your own' : 'New dataset'}</span></button>
            <AccountMenu />
          </div>
        </header>
        <main className="mx-auto w-full max-w-[1320px] px-4 py-6 lg:px-8">{children}</main>
      </div>
    </div>
  )
}
