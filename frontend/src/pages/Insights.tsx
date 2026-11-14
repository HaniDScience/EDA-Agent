import { ArrowRight } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useBundle } from '@/lib/hooks'
import { PageKey, useApp } from '@/lib/state'
import { num, SEVERITIES } from '@/lib/format'
import { Empty, Info, PageHeader, Panel, Segmented, Select, Severity } from '@/components/ui'
import PageExplanation from '@/components/PageExplanation'

const PAGE_LABEL: Record<string, string> = { quality: 'Data Quality', numerical: 'Numerical Analysis', distributions: 'Distributions', categorical: 'Categorical Analysis', outliers: 'Outliers', correlations: 'Correlations', relationships: 'Relationships', anomalies: 'Anomalies', timeseries: 'Time Series', overview: 'Overview' }

export default function Insights() {
  const b = useBundle()
  const { go } = useApp()
  const [sev, setSev] = useState<string>('all')
  const [cat, setCat] = useState<string>('')
  const all: any[] = b.insights
  const cats = useMemo(() => [...new Set(all.map((i) => i.category))], [all])
  const shown = all.filter((i) => (sev === 'all' || i.severity === sev) && (!cat || i.category === cat))
  const counts = SEVERITIES.map((s) => [s, all.filter((i) => i.severity === s).length] as const).filter(([, n]) => n)
  const open = (i: any) => {
    const page = (i.page === 'timeseries' && !b.timeseries?.active ? 'overview' : i.page) as PageKey
    const cols: string[] = i.columns ?? []
    go(page, page === 'relationships' && cols.length >= 2 ? { x: cols[0], y: cols[1] } : page === 'variables' || cols.length ? { column: cols[0] } : {})
  }
  return (
    <div className="space-y-5">
      <PageHeader title="Insights" description={`${all.length} findings, each generated from computed statistics and ranked by importance. Open one to see the evidence.`}
        right={<><Segmented value={sev as any} onChange={setSev as any} label="Importance" options={[{ value: 'all', label: `All ${all.length}` }, ...counts.map(([s, n]) => ({ value: s, label: `${s} ${n}` }))] as any} />
          <Select value={cat} onChange={setCat} placeholder="All areas" options={cats.map((c) => ({ value: c as string }))} /></>} />
      {shown.length === 0 ? <Empty title="No insights match these filters" /> : (
        <ol className="space-y-3">
          {shown.map((i) => (
            <li key={i.id}>
              <Panel bodyClass="p-0">
                <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
                  <Severity level={i.severity} /><h2 className="text-sm font-semibold">{i.title}</h2>
                  <span className="text-xs text-muted">{i.category}</span>
                  {i.method && <Info k={i.method} />}
                  <button className="btn btn-quiet ml-auto" onClick={() => open(i)}>{PAGE_LABEL[i.page] ?? i.page}<ArrowRight size={13} /></button>
                </div>
                <div className="grid gap-x-8 gap-y-3 px-4 py-3.5 text-sm lg:grid-cols-[1.25fr_1fr]">
                  <div className="space-y-2.5">
                    <div><div className="label">What was found</div><p className="mt-0.5 leading-relaxed">{i.what}</p></div>
                    <div><div className="label">Why it matters</div><p className="mt-0.5 leading-relaxed">{i.why}</p></div>
                    <div><div className="label">Investigate next</div><p className="mt-0.5 leading-relaxed">{i.next}</p></div>
                  </div>
                  <div>
                    <div className="label mb-1">Evidence</div>
                    <dl className="divide-y divide-line rounded border border-line">
                      {i.evidence.slice(0, 7).map((e: any, k: number) => (
                        <div key={k} className="flex items-baseline justify-between gap-3 px-2.5 py-1.5"><dt className="text-muted">{e.label}{e.column ? <span className="text-faint"> · {e.column}</span> : null}</dt><dd className="font-medium">{typeof e.value === 'number' ? num(e.value, 4) : String(e.value ?? '–')}</dd></div>
                      ))}
                    </dl>
                  </div>
                </div>
              </Panel>
            </li>
          ))}
        </ol>
      )}
      <PageExplanation page="insights" />
    </div>
  )
}
