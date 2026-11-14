import { useEffect, useMemo, useState } from 'react'
import Plot, { usePalette } from '@/charts/Plot'
import { useBundle, useScoped } from '@/lib/hooks'
import { useApp } from '@/lib/state'
import { explainNumeric } from '@/lib/explain'
import { int, num, pct } from '@/lib/format'
import { Empty, ErrorNote, Explain, Info, Notice, PageHeader, Panel, Segmented, Select, Spinner } from '@/components/ui'
import PageExplanation from '@/components/PageExplanation'

type Chart = 'histogram' | 'density' | 'box' | 'violin' | 'ecdf' | 'percentiles'
type Agg = 'count' | 'percent' | 'density'

export default function Distributions() {
  const b = useBundle()
  const p = usePalette()
  const { params, openRecords } = useApp()
  const cols: string[] = b.numeric?.order ?? []
  const [col, setCol] = useState<string>(params.column && cols.includes(params.column) ? params.column : cols[0])
  const [chart, setChart] = useState<Chart>('histogram')
  const [agg, setAgg] = useState<Agg>('count')
  const [scale, setScale] = useState<'linear' | 'log'>('linear')
  const [auto, setAuto] = useState(true)
  const [bins, setBins] = useState(30)
  useEffect(() => { if (params.column && cols.includes(params.column)) setCol(params.column) }, [params.column])
  const q = useScoped('distribution', col ? { column: col, bins: auto ? 'auto' : bins, scale } : undefined)
  const d = q.data
  const ex = useMemo(() => (d ? explainNumeric(col, d.stats) : null), [d, col])

  if (!cols.length) return <><PageHeader title="Distributions" /><Empty title="No numeric variables">Distribution charts need at least one continuous or discrete numeric column. Identifiers are excluded.</Empty></>

  const histY = (counts: number[], edges: number[]) =>
    agg === 'count' ? counts : agg === 'percent' ? counts.map((c) => (100 * c) / d.n) : counts.map((c, i) => c / (d.n * (edges[i + 1] - edges[i])))
  const yTitle = agg === 'count' ? 'Rows' : agg === 'percent' ? '% of rows' : 'Density'
  const med = d?.stats.median, mean = d?.stats.mean
  const xaxis = { title: { text: col }, type: scale === 'log' ? 'log' : 'linear' } as any
  const refLines = d && chart !== 'percentiles' && chart !== 'box' && chart !== 'violin' ? [
    { type: 'line', x0: med, x1: med, yref: 'paper', y0: 0, y1: 1, line: { color: p.ink, width: 1.2, dash: 'dot' } },
    { type: 'line', x0: mean, x1: mean, yref: 'paper', y0: 0, y1: 1, line: { color: p.flag, width: 1.2, dash: 'dash' } },
  ] : []

  const renderChart = () => {
    if (!d) return null
    const ref = { shapes: refLines, annotations: refLines.length ? [{ x: med, y: 1, yref: 'paper', text: 'median', showarrow: false, yanchor: 'bottom', xanchor: mean >= med ? 'right' : 'left', font: { size: 10, color: p.muted } }, { x: mean, y: 1, yref: 'paper', text: 'mean', showarrow: false, yanchor: 'bottom', xanchor: mean >= med ? 'left' : 'right', font: { size: 10, color: p.flag } }] : [] }
    if (chart === 'histogram') {
      const y = histY(d.hist.counts, d.hist.edges)
      return <Plot height={380} filename={`${col}_histogram`} data={[{ type: 'bar', x: d.hist.centers, y, width: d.hist.edges.slice(1).map((e: number, i: number) => e - d.hist.edges[i]), marker: { color: p.accent, line: { color: p.surface, width: 0.6 } },
        customdata: d.hist.edges.slice(0, -1).map((e: number, i: number) => [e, d.hist.edges[i + 1], d.hist.counts[i]]), hovertemplate: '%{customdata[0]:.4g} to %{customdata[1]:.4g}<br>%{customdata[2]:,} rows<extra></extra>' }]}
        layout={{ ...ref, xaxis, yaxis: { title: { text: yTitle } }, bargap: 0.02 }}
        onClick={(e: any) => { const c = e.points?.[0]?.customdata; if (c) openRecords({ title: `${col} between ${num(c[0])} and ${num(c[1])}`, where: [{ column: col, op: 'range', min: c[0], max: c[1] }], subtitle: `${int(c[2])} rows in this bin` }) }} />
    }
    if (chart === 'density') {
      if (!d.kde) return <Notice>Too few distinct values for a density estimate.</Notice>
      return <Plot height={380} filename={`${col}_density`} data={[{ type: 'scatter', mode: 'lines', x: d.kde.x, y: d.kde.y, fill: 'tozeroy', line: { color: p.accent, width: 2 }, fillcolor: p.accentSoft, hovertemplate: '%{x:.4g}<extra></extra>' }]}
        layout={{ ...ref, xaxis, yaxis: { title: { text: 'Density' }, showticklabels: false } }} />
    }
    if (chart === 'box') {
      return <Plot height={260} filename={`${col}_box`} data={[{ type: 'box', x: d.values, name: col, boxmean: true, marker: { color: p.accent, size: 3, opacity: 0.5 }, line: { color: p.accent }, fillcolor: p.accentSoft, boxpoints: 'outliers', hovertemplate: '%{x:.4g}<extra></extra>' }]}
        layout={{ xaxis, yaxis: { showticklabels: false }, showlegend: false }} />
    }
    if (chart === 'violin') {
      return <Plot height={300} filename={`${col}_violin`} data={[{ type: 'violin', x: d.values, name: col, box: { visible: true }, meanline: { visible: true }, points: false, line: { color: p.accent }, fillcolor: p.accentSoft, spanmode: 'hard', hoverinfo: 'x' }]}
        layout={{ xaxis, yaxis: { showticklabels: false }, showlegend: false }} />
    }
    if (chart === 'ecdf') {
      return <Plot height={380} filename={`${col}_ecdf`} data={[{ type: 'scatter', mode: 'lines', line: { shape: 'hv', color: p.accent, width: 2 }, x: d.ecdf.x, y: d.ecdf.y, hovertemplate: '%{x:.4g}<br>%{y:.1%} of rows at or below<extra></extra>' }]}
        layout={{ ...ref, xaxis, yaxis: { title: { text: 'Cumulative share' }, tickformat: '.0%', range: [0, 1.02] } }} />
    }
    const keys = Object.keys(d.percentiles)
    return <Plot height={340} filename={`${col}_percentiles`} data={[{ type: 'scatter', mode: 'lines+markers', x: keys.map((k) => Number(k)), y: keys.map((k) => d.percentiles[k]), line: { color: p.accent, width: 2 }, marker: { size: 7, color: p.accent }, hovertemplate: 'p%{x}: %{y:.4g}<extra></extra>' }]}
      layout={{ xaxis: { title: { text: 'Percentile' }, tickvals: keys.map(Number) }, yaxis: { title: { text: col }, type: scale === 'log' ? 'log' : 'linear' } }} />
  }

  return (
    <div className="space-y-5">
      <PageHeader title="Distributions" description="Look at the shape of one numeric variable at a time. Click a histogram bar to see the rows inside it." />
      <Panel bodyClass="grid gap-4 sm:grid-cols-2 lg:grid-cols-[minmax(0,1.3fr)_auto_auto_auto_minmax(0,1fr)] items-end">
        <Select label="Variable" value={col} onChange={setCol} options={cols.map((c) => ({ value: c }))} />
        <div className="flex flex-col gap-1"><span className="label">Chart</span>
          <Segmented<Chart> value={chart} onChange={setChart} label="Chart type" options={[{ value: 'histogram', label: 'Histogram' }, { value: 'density', label: 'Density' }, { value: 'box', label: 'Box' }, { value: 'violin', label: 'Violin' }, { value: 'ecdf', label: 'ECDF' }, { value: 'percentiles', label: 'Percentiles' }]} /></div>
        <div className="flex flex-col gap-1"><span className="label">Scale</span>
          <Segmented value={scale} onChange={setScale} label="Axis scale" options={[{ value: 'linear', label: 'Linear' }, { value: 'log', label: 'Log' }]} /></div>
        {chart === 'histogram' ? <div className="flex flex-col gap-1"><span className="label">Show</span>
          <Segmented<Agg> value={agg} onChange={setAgg} label="Aggregation" options={[{ value: 'count', label: 'Count' }, { value: 'percent', label: '%' }, { value: 'density', label: 'Density' }]} /></div> : <span />}
        {chart === 'histogram' ? (
          <div className="flex flex-col gap-1"><label className="label flex items-center justify-between"><span>Bins: {auto ? `auto (${d?.hist.counts.length ?? '…'})` : bins}</span>
            <button className="text-accent hover:underline" onClick={() => setAuto(!auto)}>{auto ? 'set manually' : 'use auto'}</button></label>
            <input type="range" min={5} max={120} value={bins} disabled={auto || d?.is_discrete} onChange={(e) => setBins(Number(e.target.value))} aria-label="Number of bins" /></div>
        ) : <span />}
      </Panel>

      {q.error && <ErrorNote error={q.error} />}
      {!d && q.isLoading && <Spinner />}
      {d && (
        <>
          {d.excluded_nonpositive > 0 && <Notice tone="warn">{int(d.excluded_nonpositive)} zero or negative values cannot be shown on a log scale and were left out of this chart.</Notice>}
          <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_320px]">
            <Panel title={`${col}${chart === 'density' ? ' (density)' : ''}`} info={chart === 'density' ? 'kde' : chart === 'ecdf' ? 'ecdf' : chart === 'box' ? 'iqr' : undefined}
              note={d.sampled_values && ['box', 'violin'].includes(chart) ? `Showing a random sample of ${int(d.values.length)} of ${int(d.n)} values; statistics use all rows.` : `n = ${int(d.n)} non-missing values`}>
              {renderChart()}
            </Panel>
            <Panel title="Statistics" bodyClass="p-0">
              <table className="w-full text-sm"><tbody>
                {([['Count', int(d.stats.count)], ['Missing', int(d.stats.missing)], ['Mean', num(d.stats.mean)], ['Median', num(d.stats.median)], ['Mode', num(d.stats.mode)], ['Std deviation', num(d.stats.std)], ['Variance', num(d.stats.var)],
                  ['Minimum', num(d.stats.min)], ['Q1', num(d.stats.q1)], ['Q3', num(d.stats.q3)], ['Maximum', num(d.stats.max)], ['IQR', num(d.stats.iqr)], ['Skewness', num(d.stats.skew, 2)], ['Excess kurtosis', num(d.stats.kurtosis, 2)],
                  ['Coeff. of variation', d.stats.cv != null ? num(d.stats.cv, 2) : 'n/a'], ['Zeros', pct(d.stats.zeros_pct)]] as [string, string][]).map(([k, v]) => (
                  <tr key={k} className="border-b border-line last:border-0"><th scope="row" className="px-4 py-1.5 text-left text-sm font-normal text-muted">{k}</th><td className="px-4 py-1.5 text-right font-medium">{v}</td></tr>
                ))}
              </tbody></table>
            </Panel>
          </div>
          {ex && <Panel title="What this distribution tells you" info="skewness"><Explain {...ex} /></Panel>}
          {d.stats.shapiro_p != null && <p className="text-xs text-muted">Shapiro-Wilk W = {num(d.stats.shapiro_w, 3)}, p {d.stats.shapiro_p < 0.001 ? '< 0.001' : '= ' + num(d.stats.shapiro_p, 2)} on {int(d.stats.normality_n)} values. <Info k="normality" /> With many rows, small departures from normality are significant, so judge by the plot.</p>}
        </>
      )}
      <PageExplanation page="distributions" focus={{ column: col }} />
    </div>
  )
}
