import { useQuery } from '@tanstack/react-query'
import { Plus, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { FilterSpec, J, request } from '@/lib/api'
import { useApp } from '@/lib/state'
import { int } from '@/lib/format'
import { Spinner } from './ui'

export function describeFilter(f: FilterSpec): string {
  if (f.op === 'in') return `${f.column}: ${(f.values ?? []).slice(0, 3).join(', ')}${(f.values?.length ?? 0) > 3 ? ` +${f.values!.length - 3}` : ''}`
  if (f.op === 'not_in') return `${f.column} not ${(f.values ?? []).slice(0, 2).join(', ')}`
  if (f.op === 'range') return `${f.column}: ${f.min ?? '−∞'} to ${f.max ?? '∞'}`
  if (f.op === 'date_range') return `${f.column}: ${f.start ?? '…'} to ${f.end ?? '…'}`
  return `${f.column} ${f.op === 'is_null' ? 'is missing' : 'is present'}`
}

function Editor({ opt, current, onApply, onRemove }: { opt: J; current?: FilterSpec; onApply: (f: FilterSpec) => void; onRemove: () => void }) {
  const [sel, setSel] = useState<string[]>(current?.op === 'in' ? current.values ?? [] : [])
  const [min, setMin] = useState<string>(current?.min != null ? String(current.min) : '')
  const [max, setMax] = useState<string>(current?.max != null ? String(current.max) : '')
  const [start, setStart] = useState(current?.start ?? '')
  const [end, setEnd] = useState(current?.end ?? '')
  const [search, setSearch] = useState('')
  useEffect(() => { /* reset when switching columns handled by key */ }, [])
  if (opt.type === 'categorical') {
    const vals: J[] = (opt.values as J[]).filter((v) => v.value.toLowerCase().includes(search.toLowerCase()))
    return (
      <div className="space-y-2">
        {opt.n_unique > 12 && <input className="input" placeholder={`Search ${opt.n_unique} values`} value={search} onChange={(e) => setSearch(e.target.value)} />}
        <div className="max-h-52 overflow-auto rounded border border-line">
          {vals.map((v) => (
            <label key={v.value} className="flex cursor-pointer items-center gap-2 border-b border-line px-2.5 py-1.5 text-sm last:border-b-0 hover:bg-sunken">
              <input type="checkbox" checked={sel.includes(v.value)} onChange={(e) => setSel(e.target.checked ? [...sel, v.value] : sel.filter((x) => x !== v.value))} />
              <span className="min-w-0 flex-1 truncate">{v.value}</span>
              <span className="text-xs text-faint">{int(v.count)}</span>
            </label>
          ))}
          {opt.has_missing && (
            <label className="flex cursor-pointer items-center gap-2 px-2.5 py-1.5 text-sm hover:bg-sunken">
              <input type="checkbox" checked={sel.includes('(missing)')} onChange={(e) => setSel(e.target.checked ? [...sel, '(missing)'] : sel.filter((x) => x !== '(missing)'))} />
              <span className="italic text-muted">(missing)</span>
            </label>
          )}
        </div>
        {opt.truncated && <p className="text-xs text-muted">Showing the 60 most frequent of {int(opt.n_unique)} values.</p>}
        <div className="flex gap-2">
          <button className="btn btn-primary" disabled={!sel.length} onClick={() => onApply({ column: opt.column, op: 'in', values: sel })}>Apply</button>
          {current && <button className="btn" onClick={onRemove}>Remove</button>}
        </div>
      </div>
    )
  }
  if (opt.type === 'numeric') {
    return (
      <div className="space-y-2">
        <div className="grid grid-cols-2 gap-2">
          <label className="flex flex-col gap-1"><span className="label">Min ({opt.min})</span><input className="input" inputMode="decimal" value={min} onChange={(e) => setMin(e.target.value)} placeholder={String(opt.min)} /></label>
          <label className="flex flex-col gap-1"><span className="label">Max ({opt.max})</span><input className="input" inputMode="decimal" value={max} onChange={(e) => setMax(e.target.value)} placeholder={String(opt.max)} /></label>
        </div>
        <div className="flex gap-2">
          <button className="btn btn-primary" disabled={min === '' && max === ''} onClick={() => onApply({ column: opt.column, op: 'range', min: min === '' ? null : Number(min), max: max === '' ? null : Number(max) })}>Apply</button>
          {current && <button className="btn" onClick={onRemove}>Remove</button>}
        </div>
      </div>
    )
  }
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-2 gap-2">
        <label className="flex flex-col gap-1"><span className="label">From</span><input type="date" className="input" value={start} min={opt.min} max={opt.max} onChange={(e) => setStart(e.target.value)} /></label>
        <label className="flex flex-col gap-1"><span className="label">To</span><input type="date" className="input" value={end} min={opt.min} max={opt.max} onChange={(e) => setEnd(e.target.value)} /></label>
      </div>
      <div className="flex gap-2">
        <button className="btn btn-primary" disabled={!start && !end} onClick={() => onApply({ column: opt.column, op: 'date_range', start: start || null, end: end || null })}>Apply</button>
        {current && <button className="btn" onClick={onRemove}>Remove</button>}
      </div>
    </div>
  )
}

export default function FilterPanel() {
  const { dataset, filters, setFilters, filterOpen, setFilterOpen } = useApp()
  const [col, setCol] = useState<string>('')
  const q = useQuery<J>({ queryKey: ['filter-options', dataset?.id], queryFn: () => request(`/datasets/${dataset!.id}/filter-options`), enabled: !!dataset && filterOpen, staleTime: Infinity })
  useEffect(() => {
    if (!filterOpen) return
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') setFilterOpen(false) }
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h)
  }, [filterOpen, setFilterOpen])
  if (!filterOpen) return null
  const opts: J[] = q.data?.columns ?? []
  const opt = opts.find((o) => o.column === col)
  const upsert = (f: FilterSpec) => { setFilters([...filters.filter((x) => x.column !== f.column), f]); setCol('') }
  return (
    <div className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true" aria-label="Filter data">
      <button className="overlay absolute inset-0 bg-black/35" aria-label="Close" onClick={() => setFilterOpen(false)} />
      <aside className="drawer relative flex h-full w-full sm:w-[min(380px,96vw)] flex-col border-l border-strong bg-surface shadow-2xl">
        <header className="flex items-start justify-between border-b border-line px-5 py-3">
          <div>
            <h2 className="text-base font-semibold">Filter data</h2>
            <p className="text-xs text-muted">Every statistic, chart and insight is recomputed on the filtered rows.</p>
          </div>
          <button className="btn btn-quiet" onClick={() => setFilterOpen(false)} aria-label="Close"><X size={16} /></button>
        </header>
        <div className="min-h-0 flex-1 space-y-5 overflow-auto px-5 py-4">
          {filters.length > 0 && (
            <div>
              <div className="mb-1.5 flex items-center justify-between"><span className="label">Active filters</span><button className="text-xs text-accent hover:underline" onClick={() => setFilters([])}>Clear all</button></div>
              <ul className="space-y-1.5">
                {filters.map((f) => (
                  <li key={f.column} className="flex items-center justify-between gap-2 rounded border border-line bg-sunken px-2.5 py-1.5 text-sm">
                    <button className="min-w-0 truncate text-left hover:text-accent" onClick={() => setCol(f.column)}>{describeFilter(f)}</button>
                    <button aria-label={`Remove filter on ${f.column}`} className="text-faint hover:text-ink" onClick={() => setFilters(filters.filter((x) => x !== f))}><X size={14} /></button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div>
            <label className="flex flex-col gap-1">
              <span className="label flex items-center gap-1"><Plus size={12} />Add a filter on</span>
              <select className="input" value={col} onChange={(e) => setCol(e.target.value)}>
                <option value="">Choose a column…</option>
                {(['categorical', 'numeric', 'date'] as const).map((t) => (
                  <optgroup key={t} label={t === 'categorical' ? 'Categories' : t === 'numeric' ? 'Numeric ranges' : 'Date ranges'}>
                    {opts.filter((o) => o.type === t).map((o) => <option key={o.column} value={o.column}>{o.column}</option>)}
                  </optgroup>
                ))}
              </select>
            </label>
            {q.isLoading && <Spinner />}
            {opt && <div className="mt-3"><Editor key={opt.column} opt={opt} current={filters.find((f) => f.column === opt.column)} onApply={upsert} onRemove={() => { setFilters(filters.filter((f) => f.column !== opt.column)); setCol('') }} /></div>}
          </div>
        </div>
      </aside>
    </div>
  )
}
