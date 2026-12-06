import { useQuery } from '@tanstack/react-query'
import { request } from '@/lib/api'
import { Download, FileCode, FileText, FileType } from 'lucide-react'
import { useState } from 'react'
import { downloadReport, fetchReportHtml } from '@/lib/api'
import { useApp } from '@/lib/state'
import { ErrorNote, Notice, PageHeader, Panel, Spinner } from '@/components/ui'
import PageExplanation from '@/components/PageExplanation'

export default function Report() {
  const { dataset, scope, scopeKey, theme } = useApp()
  const [busy, setBusy] = useState<string | null>(null)
  const [err, setErr] = useState<unknown>(null)
  const cfg = useQuery({ queryKey: ['config'], queryFn: () => request('/config'), staleTime: 30_000 })
  const off = cfg.data?.platform?.features?.report_export === false
  const q = useQuery({ queryKey: ['report-html', dataset?.id, scopeKey], queryFn: () => fetchReportHtml(dataset!.id, scope), staleTime: 10 * 60_000, retry: false, enabled: !off })
  const get = async (f: 'html' | 'pdf' | 'md') => {
    setBusy(f); setErr(null)
    try { await downloadReport(dataset!.id, f, scope) } catch (e) { setErr(e) } finally { setBusy(null) }
  }
  return (
    <div className="space-y-5">
      <PageHeader title="Final Report" description="A data scientist's write-up of the whole analysis, with statistics, charts, limitations and the method behind each result."
        right={<>
          <button className="btn btn-primary" disabled={!!busy || off} onClick={() => get('pdf')}><FileType size={14} />{busy === 'pdf' ? 'Preparing…' : 'PDF'}</button>
          <button className="btn" disabled={!!busy || off} onClick={() => get('html')}><FileCode size={14} />{busy === 'html' ? 'Preparing…' : 'HTML'}</button>
          <button className="btn" disabled={!!busy || off} onClick={() => get('md')}><FileText size={14} />{busy === 'md' ? 'Preparing…' : 'Markdown'}</button>
        </>} />
      {off && <Notice tone="warn"><span data-testid="report-off">Report export has been turned off by an administrator.</span></Notice>}
      {scope.filters.length > 0 && <Notice tone="warn">The report is generated from your filtered data. Clear the filters to report on the whole dataset.</Notice>}
      {err ? <ErrorNote error={err} /> : null}
      <Panel title="Preview" actions={<span className="flex items-center gap-1 text-xs text-muted"><Download size={12} />Markdown downloads as a zip with the figures</span>} bodyClass="p-0">
        {q.isLoading && <div className="p-6"><Spinner label="Writing the report" /></div>}
        {q.error ? <div className="p-4"><ErrorNote error={q.error} /></div> : null}
        {q.data && <iframe title="Report preview" srcDoc={q.data} sandbox="" className="h-[78vh] w-full rounded-b-md bg-white" style={{ colorScheme: 'light' }} data-theme={theme} />}
      </Panel>
      <PageExplanation page="report" />
    </div>
  )
}
