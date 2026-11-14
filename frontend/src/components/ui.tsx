import * as Popover from '@radix-ui/react-popover'
import clsx from 'clsx'
import { AlertTriangle, ArrowDown, ArrowUp, Info as InfoIcon, Loader2 } from 'lucide-react'
import { ReactNode, useMemo, useState } from 'react'
import { ApiError, J } from '@/lib/api'
import { useMethods } from '@/lib/hooks'
import { sevRank } from '@/lib/format'

/* ---------- methodology info popover ---------- */
export function Info({ k, className }: { k: string; className?: string }) {
  const { data } = useMethods()
  const m = data?.[k]
  if (!m) return null
  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <button aria-label={`About: ${m.title}`} className={clsx('inline-flex h-4 w-4 items-center justify-center rounded-full text-faint hover:text-accent', className)}>
          <InfoIcon size={14} />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content sideOffset={6} collisionPadding={12} className="z-50 w-80 max-w-[90vw] rounded-md border border-strong bg-surface p-3.5 shadow-lg">
          <div className="mb-1 text-sm font-semibold">{m.title}</div>
          <p className="text-sm leading-relaxed text-muted">{m.body}</p>
          {m.formula && <code className="mt-2 block rounded bg-sunken px-2 py-1.5 text-xs text-ink">{m.formula}</code>}
          <Popover.Arrow className="fill-[rgb(var(--line-strong))]" />
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

/* ---------- severity ---------- */
const sevColor: Record<string, string> = {
  Critical: 'text-sev-critical border-sev-critical/40 bg-sev-critical/10',
  High: 'text-sev-high border-sev-high/40 bg-sev-high/10',
  Medium: 'text-sev-medium border-sev-medium/40 bg-sev-medium/10',
  Low: 'text-sev-low border-sev-low/40 bg-sev-low/10',
  Informational: 'text-sev-info border-sev-info/40 bg-sev-info/10',
}
export const Severity = ({ level }: { level: string }) => (
  <span className={clsx('inline-flex items-center whitespace-nowrap rounded border px-1.5 py-px text-2xs font-medium', sevColor[level])}>{level}</span>
)

/* ---------- layout ---------- */
export function PageHeader({ title, description, right }: { title: string; description?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="max-w-3xl">
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1 text-sm text-muted">{description}</p>}
      </div>
      {right && <div className="flex items-center gap-2">{right}</div>}
    </div>
  )
}

/** A flat, bordered region with a header row. Used instead of stacks of identical cards. */
export function Panel({ title, info, actions, children, className, bodyClass, note }: {
  title?: ReactNode; info?: string; actions?: ReactNode; children: ReactNode; className?: string; bodyClass?: string; note?: ReactNode
}) {
  return (
    <section className={clsx('border border-line bg-surface rounded-md', className)}>
      {(title || actions) && (
        <header className="flex min-h-[40px] flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2">
          <h2 className="flex items-center gap-1.5 text-sm font-semibold">{title}{info && <Info k={info} />}</h2>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={clsx('p-4', bodyClass)}>{children}</div>
      {note && <footer className="border-t border-line px-4 py-2 text-xs text-muted">{note}</footer>}
    </section>
  )
}

export function StatStrip({ items }: { items: { label: string; value: ReactNode; sub?: ReactNode; tone?: 'warn' | 'bad' }[] }) {
  return (
    <dl className="grid grid-cols-2 divide-x divide-y divide-line overflow-hidden rounded-md border border-line bg-surface sm:grid-cols-3 lg:flex lg:divide-y-0">
      {items.map((it) => (
        <div key={it.label} className="min-w-0 flex-1 px-4 py-3">
          <dt className="label truncate">{it.label}</dt>
          <dd className={clsx('mt-0.5 text-lg font-semibold leading-tight', it.tone === 'bad' && 'text-sev-high', it.tone === 'warn' && 'text-sev-medium')}>{it.value}</dd>
          {it.sub && <div className="mt-0.5 truncate text-xs text-muted">{it.sub}</div>}
        </div>
      ))}
    </dl>
  )
}

export function Segmented<T extends string>({ value, onChange, options, label }: { value: T; onChange: (v: T) => void; options: { value: T; label: string }[]; label?: string }) {
  return (
    <>
      {options.length > 4 && (
        // many options do not fit a phone: a native picker is easier to use there
        <select aria-label={label} className="input sm:hidden" value={value} onChange={(e) => onChange(e.target.value as T)}>
          {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      )}
      <div role="group" aria-label={label} className={clsx('max-w-full overflow-x-auto rounded border border-strong bg-surface', options.length > 4 ? 'hidden sm:inline-flex' : 'inline-flex')}>
        {options.map((o) => (
          <button key={o.value} aria-pressed={value === o.value} onClick={() => onChange(o.value)}
            className={clsx('whitespace-nowrap border-r border-strong px-2.5 py-1 text-xs font-medium last:border-r-0 pointer-coarse:min-h-[44px]', value === o.value ? 'bg-accent text-white' : 'text-muted hover:bg-sunken hover:text-ink')}>
            {o.label}
          </button>
        ))}
      </div>
    </>
  )
}

export function Select<T extends string>({ value, onChange, options, label, className, placeholder }: {
  value: T | ''; onChange: (v: T) => void; options: { value: T; label?: string; group?: string }[]; label?: string; className?: string; placeholder?: string
}) {
  const groups = useMemo(() => {
    const m = new Map<string, typeof options>()
    options.forEach((o) => m.set(o.group ?? '', [...(m.get(o.group ?? '') ?? []), o]))
    return [...m.entries()]
  }, [options])
  return (
    <label className={clsx('flex flex-col gap-1', className)}>
      {label && <span className="label">{label}</span>}
      <select className="input pr-7" value={value} onChange={(e) => onChange(e.target.value as T)}>
        {placeholder && <option value="">{placeholder}</option>}
        {groups.map(([g, os]) =>
          g ? <optgroup key={g} label={g}>{os.map((o) => <option key={o.value} value={o.value}>{o.label ?? o.value}</option>)}</optgroup>
            : os.map((o) => <option key={o.value} value={o.value}>{o.label ?? o.value}</option>))}
      </select>
    </label>
  )
}

/* ---------- states ---------- */
export const Spinner = ({ label = 'Loading' }: { label?: string }) => (
  <div role="status" className="flex items-center gap-2 py-8 text-sm text-muted"><Loader2 size={16} className="animate-spin" />{label}…</div>
)

export function ErrorNote({ error, className }: { error: unknown; className?: string }) {
  const e = error as ApiError
  return (
    <div role="alert" className={clsx('flex gap-3 rounded-md border border-sev-high/40 bg-sev-high/10 p-3.5 text-sm', className)}>
      <AlertTriangle size={18} className="mt-0.5 shrink-0 text-sev-high" />
      <div>
        <div className="font-medium">{e?.title ?? 'Something went wrong'}</div>
        {e?.detail && <div className="mt-0.5 text-muted">{e.detail}</div>}
        {e?.hint && <div className="mt-1">{e.hint}</div>}
      </div>
    </div>
  )
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-md border border-dashed border-strong px-6 py-10 text-center">
      <div className="text-sm font-medium">{title}</div>
      {children && <div className="mx-auto mt-1 max-w-md text-sm text-muted">{children}</div>}
    </div>
  )
}

export const Notice = ({ tone = 'info', children }: { tone?: 'info' | 'warn'; children: ReactNode }) => (
  <div className={clsx('rounded-md border px-3.5 py-2.5 text-sm', tone === 'warn' ? 'border-amber/50 bg-amber/10' : 'border-line bg-sunken text-muted')}>{children}</div>
)

/* ---------- explanation block: what / why / cause / next ---------- */
export function Explain({ found, matters, causes, next }: { found: ReactNode; matters?: ReactNode; causes?: ReactNode; next?: ReactNode }) {
  const rows: [string, ReactNode][] = [['What was found', found], ['Why it matters', matters], ['What could cause it', causes], ['Investigate next', next]]
  return (
    <dl className="grid gap-x-6 gap-y-2.5 text-sm md:grid-cols-[150px_1fr]">
      {rows.filter(([, v]) => v).map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="label pt-0.5">{k}</dt>
          <dd className="leading-relaxed">{v}</dd>
        </div>
      ))}
    </dl>
  )
}

/* ---------- table ---------- */
export interface Col<T> { key: string; header: ReactNode; render?: (r: T) => ReactNode; value?: (r: T) => string | number | null; align?: 'right'; width?: string; sortable?: boolean }

export function DataTable<T extends Record<string, J>>({ rows, cols, onRowClick, maxHeight = 480, empty = 'No rows', rowKey, dense, defaultSort }: {
  rows: T[]; cols: Col<T>[]; onRowClick?: (r: T) => void; maxHeight?: number; empty?: string; rowKey?: (r: T, i: number) => string | number; dense?: boolean; defaultSort?: { key: string; dir: 'asc' | 'desc' }
}) {
  const [sort, setSort] = useState<{ key: string; dir: 'asc' | 'desc' } | null>(defaultSort ?? null)
  const sorted = useMemo(() => {
    if (!sort) return rows
    const c = cols.find((x) => x.key === sort.key)
    if (!c) return rows
    const val = (r: T) => (c.value ? c.value(r) : r[c.key])
    return [...rows].sort((a, b) => {
      const x = val(a), y = val(b)
      if (x === y) return 0
      if (x === null || x === undefined) return 1
      if (y === null || y === undefined) return -1
      const r = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true })
      return sort.dir === 'asc' ? r : -r
    })
  }, [rows, cols, sort])
  if (!rows.length) return <div className="px-4 py-6 text-center text-sm text-muted">{empty}</div>
  return (
    <div className="overflow-auto" style={{ maxHeight }}>
      <table className="w-full border-collapse text-sm">
        <thead>
          <tr>
            {cols.map((c) => {
              const sortable = c.sortable !== false
              const active = sort?.key === c.key
              return (
                <th key={c.key} className={clsx('th', c.align === 'right' && 'text-right')} style={{ width: c.width }} aria-sort={active ? (sort!.dir === 'asc' ? 'ascending' : 'descending') : undefined}>
                  {sortable ? (
                    <button className="inline-flex items-center gap-1 hover:text-ink" onClick={() => setSort(active && sort!.dir === 'asc' ? { key: c.key, dir: 'desc' } : { key: c.key, dir: 'asc' })}>
                      {c.header}{active && (sort!.dir === 'asc' ? <ArrowUp size={11} /> : <ArrowDown size={11} />)}
                    </button>
                  ) : c.header}
                </th>
              )
            })}
          </tr>
        </thead>
        <tbody>
          {sorted.map((r, i) => (
            <tr key={rowKey ? rowKey(r, i) : i} onClick={onRowClick ? () => onRowClick(r) : undefined}
              onKeyDown={onRowClick ? (e) => { if (e.key === 'Enter') onRowClick(r) } : undefined} tabIndex={onRowClick ? 0 : undefined}
              className={clsx(onRowClick && 'cursor-pointer hover:bg-sunken focus-visible:bg-sunken')}>
              {cols.map((c) => (
                <td key={c.key} className={clsx('td', dense && 'py-1', c.align === 'right' && 'text-right')}>{c.render ? c.render(r) : (r[c.key] as ReactNode)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export { sevRank }
