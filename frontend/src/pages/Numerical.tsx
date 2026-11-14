import { useMemo, useState } from 'react'
import Plot, { usePalette } from '@/charts/Plot'
import { useBundle } from '@/lib/hooks'
import { useApp } from '@/lib/state'
import { explainNumeric } from '@/lib/explain'
import { int, num, pct } from '@/lib/format'
import { DataTable, Empty, Explain, Info, PageHeader, Panel } from '@/components/ui'
import PageExplanation from '@/components/PageExplanation'

function MiniHist({ h, color }: { h: { counts: number[]; edges: number[] }; color: string }) {
  const max = Math.max(...h.counts, 1)
  return (
    <svg width="84" height="22" viewBox={`0 0 ${h.counts.length * 4} 22`} role="img" aria-label="distribution sketch" preserveAspectRatio="none">
      {h.counts.map((c, i) => <rect key={i} x={i * 4} y={22 - (20 * c) / max} width="3.2" height={(20 * c) / max + 0.5} fill={color} />)}
    </svg>
  )
}

export default function Numerical() {
  const b = useBundle()
  const p = usePalette()
  const { go } = useApp()
  const order: string[] = b.numeric?.order ?? []
  const stats = b.numeric?.columns ?? {}
  const rows = order.map((c) => ({ name: c, ...stats[c] }))
  const [sel, setSel] = useState<string>(order[0])
  const ex = useMemo(() => (sel && stats[sel] ? explainNumeric(sel, stats[sel]) : null), [sel, stats])
  if (!order.length) return <><PageHeader title="Numerical Analysis" /><Empty title="No numeric variables">Identifiers, constants and text columns are not analysed numerically.</Empty></>

  // spread comparison: robust scale relative to median -> which variables vary most
  const skewed = rows.filter((r) => r.skew != null).sort((a, c) => Math.abs(c.skew) - Math.abs(a.skew)).slice(0, 12)
  return (
    <div className="space-y-5">
      <PageHeader title="Numerical Analysis" description="Descriptive statistics for every numeric variable, with tests for shape and normality. Select a row for an explanation." />
      <Panel title={`${rows.length} numeric variable${rows.length === 1 ? '' : 's'}`} bodyClass="p-0" note="Coefficient of variation is shown only for non-negative variables with a positive mean, where it is meaningful.">
        <DataTable maxHeight={520} rows={rows} rowKey={(r) => r.name} dense onRowClick={(r) => setSel(r.name)} cols={[
          { key: 'name', header: 'Variable', render: (r) => <span className={r.name === sel ? 'font-semibold text-accent' : 'font-medium'}>{r.name}</span> },
          { key: 'mini', header: 'Shape', sortable: false, render: (r) => (r.mini_hist ? <MiniHist h={r.mini_hist} color={p.accent} /> : null) },
          { key: 'count', header: 'Count', align: 'right', render: (r) => int(r.count) },
          { key: 'mean', header: 'Mean', align: 'right', render: (r) => num(r.mean) }, { key: 'median', header: 'Median', align: 'right', render: (r) => num(r.median) },
          { key: 'std', header: 'Std', align: 'right', render: (r) => num(r.std) }, { key: 'var', header: 'Variance', align: 'right', render: (r) => num(r.var) },
          { key: 'min', header: 'Min', align: 'right', render: (r) => num(r.min) }, { key: 'q1', header: 'Q1', align: 'right', render: (r) => num(r.q1) },
          { key: 'q3', header: 'Q3', align: 'right', render: (r) => num(r.q3) }, { key: 'max', header: 'Max', align: 'right', render: (r) => num(r.max) },
          { key: 'iqr', header: 'IQR', align: 'right', render: (r) => num(r.iqr) },
          { key: 'skew', header: <span className="inline-flex items-center gap-1">Skew<Info k="skewness" /></span>, align: 'right', render: (r) => num(r.skew, 2) },
          { key: 'kurtosis', header: <span className="inline-flex items-center gap-1">Kurt.<Info k="kurtosis" /></span>, align: 'right', render: (r) => num(r.kurtosis, 2) },
          { key: 'cv', header: <span className="inline-flex items-center gap-1">CV<Info k="cv" /></span>, align: 'right', render: (r) => (r.cv != null ? num(r.cv, 2) : <span className="text-faint">n/a</span>) },
          { key: 'zeros_pct', header: 'Zeros', align: 'right', render: (r) => pct(r.zeros_pct) },
          { key: 'shapiro_p', header: <span className="inline-flex items-center gap-1">Normal?<Info k="normality" /></span>, align: 'right', value: (r) => r.shapiro_p ?? null, render: (r) => (r.shapiro_p == null ? '' : r.shapiro_p >= 0.05 ? <span className="text-accent">plausible</span> : <span className="text-muted">rejected</span>) },
        ]} />
      </Panel>

      <div className="grid gap-5 xl:grid-cols-2">
        <Panel title="Skewness by variable" info="skewness" note="Beyond ±1 a variable is strongly skewed: describe it with the median and consider a transform.">
          <Plot height={Math.max(200, 26 * skewed.length + 60)} filename="skewness"
            data={[{ type: 'bar', orientation: 'h', y: skewed.map((r) => r.name).reverse(), x: skewed.map((r) => r.skew).reverse(), marker: { color: skewed.map((r) => (Math.abs(r.skew) >= 1 ? p.flag : p.accent)).reverse() }, hovertemplate: '%{y}: %{x:.2f}<extra></extra>' }]}
            layout={{ margin: { l: 120, r: 16, t: 6, b: 40 }, xaxis: { title: { text: 'Skewness' } }, shapes: [-1, 1].map((x) => ({ type: 'line', x0: x, x1: x, yref: 'paper', y0: 0, y1: 1, line: { color: p.faint, width: 1, dash: 'dot' } })) }}
            onClick={(e: any) => e.points?.[0]?.y && setSel(e.points[0].y)} />
        </Panel>
        {ex && sel && (
          <Panel title={sel} actions={<button className="btn" onClick={() => go('distributions', { column: sel })}>Open distribution</button>}>
            <Explain {...ex} />
            {stats[sel].ci95 && <p className="mt-3 text-xs text-muted">95% confidence interval for the mean: {num(stats[sel].ci95[0])} to {num(stats[sel].ci95[1])}.</p>}
          </Panel>
        )}
      </div>
      <PageExplanation page="numerical" />
    </div>
  )
}
