import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { J, request } from '@/lib/api'
import { ErrorNote, PageHeader, Spinner } from '@/components/ui'

const PAGE = 25

export default function AuditLog() {
  const [offset, setOffset] = useState(0)
  const [action, setAction] = useState('')
  const [since, setSince] = useState('')
  const [until, setUntil] = useState('')
  const qs = new URLSearchParams({ limit: String(PAGE), offset: String(offset) })
  if (action.trim()) qs.set('action', action.trim())
  if (since) qs.set('since', since)
  if (until) qs.set('until', until)
  const q = useQuery<J>({ queryKey: ['admin', 'audit', qs.toString()], queryFn: () => request(`/admin/audit?${qs}`), retry: false, placeholderData: (p: J | undefined) => p })
  const reset = (f: () => void) => { f(); setOffset(0) }
  return (
    <div>
      <PageHeader title="Audit log" description="Every administrative action, newest first. Entries are append-only and are written before the action is carried out." />
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <label className="text-xs text-muted">Action<input className="input mt-1 block w-44" placeholder="e.g. users.suspend" value={action} onChange={(e) => reset(() => setAction(e.target.value))} /></label>
        <label className="text-xs text-muted">From<input type="date" className="input mt-1 block" value={since} onChange={(e) => reset(() => setSince(e.target.value))} /></label>
        <label className="text-xs text-muted">Until<input type="date" className="input mt-1 block" value={until} onChange={(e) => reset(() => setUntil(e.target.value))} /></label>
      </div>
      {q.isLoading ? <Spinner label="Loading audit log" /> : q.error ? <ErrorNote error={q.error as Error} /> : (
        <>
          {q.data!.items.length === 0 ? <p className="rounded-md border border-dashed border-strong px-6 py-10 text-center text-sm text-muted" data-testid="audit-empty">No administrative actions recorded{action || since || until ? ' for these filters' : ' yet'}.</p> : (
            <div className="overflow-x-auto rounded-md border border-line bg-surface">
              <table className="w-full min-w-[640px] text-left text-sm">
                <thead className="border-b border-line text-xs text-muted"><tr><th className="px-3 py-2 font-medium">When</th><th className="px-3 py-2 font-medium">Action</th><th className="px-3 py-2 font-medium">By</th><th className="px-3 py-2 font-medium">Target</th><th className="px-3 py-2 font-medium">Details</th></tr></thead>
                <tbody className="divide-y divide-line">
                  {q.data!.items.map((r: J) => (
                    <tr key={r.id} data-testid="audit-row" className="align-top">
                      <td className="whitespace-nowrap px-3 py-2 text-xs text-muted">{new Date(r.at).toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' })}</td>
                      <td className="px-3 py-2 font-medium">{r.action}</td>
                      <td className="px-3 py-2 text-muted">{r.actor.email ?? 'system'}</td>
                      <td className="max-w-[16rem] truncate px-3 py-2 text-muted" title={r.target.id ?? ''}>{r.target.type ? `${r.target.type}${r.target.id ? ` · ${r.target.id}` : ''}` : '–'}</td>
                      <td className="px-3 py-2 font-mono text-xs text-muted">{Object.keys(r.details).length ? JSON.stringify(r.details) : '–'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="mt-3 flex items-center gap-2">
            <button className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Newer</button>
            <button className="btn" disabled={!q.data!.has_more} onClick={() => setOffset(offset + PAGE)}>Older</button>
          </div>
        </>
      )}
    </div>
  )
}
