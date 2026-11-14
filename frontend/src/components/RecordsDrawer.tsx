import { useEffect, useState } from 'react'
import { Download, X } from 'lucide-react'
import { useScoped } from '@/lib/hooks'
import { useApp } from '@/lib/state'
import { download, int, toCsv } from '@/lib/format'
import { DataTable, ErrorNote, Spinner } from './ui'

/** Right-hand drawer that shows the underlying (raw) records behind a chart element or table row. */
export default function RecordsDrawer() {
  const { drawer, closeRecords } = useApp()
  const [offset, setOffset] = useState(0)
  const body = drawer ? { indices: drawer.indices, where: drawer.where ?? [], limit: 100, offset } : undefined
  const q = useScoped('records', body ?? undefined, !!drawer)
  useEffect(() => {
    if (!drawer) return
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') closeRecords() }
    window.addEventListener('keydown', h); return () => window.removeEventListener('keydown', h)
  }, [drawer, closeRecords])
  if (!drawer) return null
  const d = q.data
  const cols = (d?.columns ?? []).map((c: string) => ({ key: c, header: c, value: (r: Record<string, unknown>) => r[c] as string | number | null }))
  return (
    <div className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true" aria-label={drawer.title}>
      <button className="overlay absolute inset-0 bg-black/35" aria-label="Close" onClick={closeRecords} />
      <aside className="drawer relative flex h-full w-full sm:w-[min(920px,96vw)] flex-col border-l border-strong bg-bg shadow-2xl">
        <header className="flex items-start justify-between gap-3 border-b border-line bg-surface px-5 py-3">
          <div>
            <h2 className="text-base font-semibold">{drawer.title}</h2>
            <p className="text-xs text-muted">{drawer.subtitle ?? 'Original values from the uploaded file'}{d ? ` · ${int(d.total)} record${d.total === 1 ? '' : 's'}` : ''}</p>
          </div>
          <div className="flex items-center gap-1">
            <button className="btn" disabled={!d?.rows?.length} onClick={() => download('records.csv', toCsv(d.rows, ['__index', ...d.columns]), 'text/csv')}><Download size={14} />CSV</button>
            <button className="btn btn-quiet" onClick={closeRecords} aria-label="Close drawer"><X size={16} /></button>
          </div>
        </header>
        <div className="min-h-0 flex-1 overflow-auto p-4">
          {q.isLoading && <Spinner label="Loading records" />}
          {q.error && <ErrorNote error={q.error} />}
          {d && (
            <div className="rounded-md border border-line bg-surface">
              <DataTable maxHeight={9999} dense rows={d.rows} rowKey={(r) => r.__index}
                cols={[{ key: '__index', header: 'Row', sortable: false, render: (r) => <span className="text-faint">{r.__index}</span> }, ...cols]} />
            </div>
          )}
        </div>
        {d && d.total > d.limit && (
          <footer className="flex items-center justify-between border-t border-line bg-surface px-5 py-2 text-sm">
            <span className="text-muted">Showing {offset + 1}–{Math.min(offset + d.limit, d.total)} of {int(d.total)}</span>
            <div className="flex gap-2">
              <button className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - d.limit))}>Previous</button>
              <button className="btn" disabled={offset + d.limit >= d.total} onClick={() => setOffset(offset + d.limit)}>Next</button>
            </div>
          </footer>
        )}
      </aside>
    </div>
  )
}
