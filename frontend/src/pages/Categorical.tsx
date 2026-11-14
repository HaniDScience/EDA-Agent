import { useEffect, useMemo, useState } from 'react'
import Plot, { usePalette } from '@/charts/Plot'
import { useBundle, useScoped } from '@/lib/hooks'
import { useApp } from '@/lib/state'
import { explainCategorical } from '@/lib/explain'
import { int, num, pct } from '@/lib/format'
import { DataTable, Empty, ErrorNote, Explain, Info, Notice, PageHeader, Panel, Segmented, Select, Spinner } from '@/components/ui'
import PageExplanation from '@/components/PageExplanation'

export default function Categorical() {
  const b = useBundle()
  const p = usePalette()
  const { params, openRecords } = useApp()
  const order: string[] = (b.categorical?.order ?? []).filter((c: string) => b.categorical.columns[c]?.count)
  const [col, setCol] = useState<string>(params.column && order.includes(params.column) ? params.column : order[0])
  const [topN, setTopN] = useState(15)
  const [sort, setSort] = useState<'frequency' | 'frequency_asc' | 'alpha'>('frequency')
  const [show, setShow] = useState<'pct' | 'count'>('pct')
  const [view, setView] = useState<'horizontal' | 'vertical' | 'pareto'>('horizontal')
  useEffect(() => { if (params.column && order.includes(params.column)) setCol(params.column) }, [params.column])
  const q = useScoped('categorical', col ? { column: col, top_n: topN, sort } : undefined)
  const d = q.data
  const ex = useMemo(() => (d ? explainCategorical(col, d) : null), [d, col])
  const overview = order.map((c) => ({ name: c, ...b.categorical.columns[c], role: b.schema.columns.find((x: any) => x.name === c)?.role }))
  if (!order.length) return <><PageHeader title="Categorical Analysis" /><Empty title="No categorical variables">Categories, booleans and binary columns appear here.</Empty></>

  const open = (v: string) => openRecords({ title: `${col} = ${v}`, where: [{ column: col, op: 'in', values: [v === '(other)' ? '' : v] }] })
  const val = (t: any) => (show === 'pct' ? t.pct : t.count)
  const unit = show === 'pct' ? '% of rows' : 'Rows'
  const rowsT = d?.top ?? []
  const chart = () => {
    if (!d) return null
    if (view === 'pareto') {
      const byFreq = [...rowsT].sort((a: any, c: any) => c.count - a.count)
      return <Plot height={380} filename={`${col}_pareto`} data={[
        { type: 'bar', x: byFreq.map((t: any) => t.value), y: byFreq.map(val), marker: { color: p.accent }, name: unit, hovertemplate: '%{x}<br>%{y:,.1f}<extra></extra>' },
        { type: 'scatter', mode: 'lines+markers', x: byFreq.map((t: any) => t.value), y: byFreq.map((t: any) => t.cum_pct), yaxis: 'y2', line: { color: p.flag, width: 2 }, marker: { size: 5 }, name: 'Cumulative %', hovertemplate: '%{y:.1f}% cumulative<extra></extra>' }]}
        layout={{ yaxis: { title: { text: unit } }, yaxis2: { overlaying: 'y', side: 'right', range: [0, 105], title: { text: 'Cumulative %' }, showgrid: false }, xaxis: { tickangle: -35, automargin: true }, margin: { r: 56, b: 90 } }}
        onClick={(e: any) => e.points?.[0]?.x && open(String(e.points[0].x))} />
    }
    const horizontal = view === 'horizontal'
    const r = horizontal ? [...rowsT].reverse() : rowsT
    return <Plot height={horizontal ? Math.max(240, 26 * rowsT.length + 70) : 380} filename={`${col}_frequencies`}
      data={[{ type: 'bar', orientation: horizontal ? 'h' : 'v', [horizontal ? 'y' : 'x']: r.map((t: any) => t.value), [horizontal ? 'x' : 'y']: r.map(val), customdata: r.map((t: any) => [t.count, t.pct]), marker: { color: p.accent },
        text: r.map((t: any) => (show === 'pct' ? `${t.pct.toFixed(1)}%` : int(t.count))), textposition: 'outside', cliponaxis: false, textfont: { size: 11, color: p.muted }, hovertemplate: '%{customdata[0]:,} rows · %{customdata[1]:.1f}%<extra>%{' + (horizontal ? 'y' : 'x') + '}</extra>' }]}
      layout={{ [horizontal ? 'xaxis' : 'yaxis']: { title: { text: unit } }, [horizontal ? 'yaxis' : 'xaxis']: { automargin: true, tickangle: horizontal ? 0 : -35, type: 'category' }, margin: { l: horizontal ? 130 : 52, r: 40, t: 14, b: horizontal ? 44 : 90 } }}
      onClick={(e: any) => { const v = e.points?.[0]?.[horizontal ? 'y' : 'x']; if (v !== undefined) open(String(v)) }} />
  }

  return (
    <div className="space-y-5">
      <PageHeader title="Categorical Analysis" description="Frequencies, concentration and balance of every categorical, boolean and binary variable." />
      <Panel bodyClass="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-[minmax(0,1.3fr)_auto_auto_auto_minmax(0,1fr)]">
        <Select label="Variable" value={col} onChange={setCol} options={order.map((c) => ({ value: c }))} />
        <div className="flex flex-col gap-1"><span className="label">Chart</span><Segmented value={view} onChange={setView} label="Chart type" options={[{ value: 'horizontal', label: 'Horizontal' }, { value: 'vertical', label: 'Vertical' }, { value: 'pareto', label: 'Pareto' }]} /></div>
        <div className="flex flex-col gap-1"><span className="label">Sort</span><Segmented value={sort} onChange={setSort} label="Sort" options={[{ value: 'frequency', label: 'Most frequent' }, { value: 'frequency_asc', label: 'Least' }, { value: 'alpha', label: 'A–Z' }]} /></div>
        <div className="flex flex-col gap-1"><span className="label">Show</span><Segmented value={show} onChange={setShow} label="Values" options={[{ value: 'pct', label: '%' }, { value: 'count', label: 'Counts' }]} /></div>
        <label className="flex flex-col gap-1"><span className="label">Top {topN} categories</span><input type="range" min={3} max={60} value={topN} onChange={(e) => setTopN(Number(e.target.value))} aria-label="Number of categories shown" /></label>
      </Panel>
      {q.error && <ErrorNote error={q.error} />}
      {!d && q.isLoading && <Spinner />}
      {d && (
        <>
          {d.n_unique > topN && <Notice>{int(d.n_unique)} categories exist. The chart shows {int(d.shown)}; the other {int(d.n_unique - d.shown)} together cover {pct(d.other_pct)} of rows.</Notice>}
          <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
            <Panel title={col} info={view === 'pareto' ? 'pareto' : undefined} note="Click a bar to inspect the rows in that category.">{chart()}</Panel>
            <Panel title="Concentration and balance" bodyClass="p-0">
              <table className="w-full text-sm"><tbody>
                {([['Categories', int(d.n_unique)], ['Non-missing rows', int(d.count)], ['Missing', int(d.missing)], ['Most frequent', `${d.top_value}`], ['Top share', pct(100 * d.top_share)], ['Top 3 share', pct(100 * d.top3_share)],
                  ['Categories for 80%', int(d.categories_for_80pct)], ['Rare (<1%)', `${int(d.rare_categories)} (${pct(100 * d.rare_share)} of rows)`], ['Appear once', int(d.singletons)], ['Imbalance ratio', d.imbalance_ratio ? num(d.imbalance_ratio, 3) : 'n/a'],
                  ['Normalised entropy', num(d.entropy_norm, 2)], ['Effective categories', num(d.effective_categories, 3)]] as [string, string][]).map(([k, v]) => (
                  <tr key={k} className="border-b border-line last:border-0"><th scope="row" className="px-4 py-1.5 text-left font-normal text-muted">{k}{k === 'Normalised entropy' && <Info k="entropy" className="ml-1" />}</th><td className="px-4 py-1.5 text-right font-medium">{v}</td></tr>
                ))}
              </tbody></table>
            </Panel>
          </div>
          {ex && <Panel title="What this tells you"><Explain {...ex} /></Panel>}
        </>
      )}
      <Panel title="All categorical variables" bodyClass="p-0" note="High-cardinality columns are summarised, never fully charted.">
        <DataTable maxHeight={360} rows={overview} dense rowKey={(r) => r.name} onRowClick={(r) => setCol(r.name)} cols={[
          { key: 'name', header: 'Variable' }, { key: 'n_unique', header: 'Categories', align: 'right', render: (r) => int(r.n_unique) },
          { key: 'top_value', header: 'Most frequent', render: (r) => <span className="block max-w-[200px] truncate">{r.top_value}</span> },
          { key: 'top_share', header: 'Top share', align: 'right', render: (r) => pct(100 * r.top_share) }, { key: 'entropy_norm', header: 'Balance', align: 'right', render: (r) => num(r.entropy_norm, 2) },
          { key: 'rare_categories', header: 'Rare', align: 'right', render: (r) => int(r.rare_categories) }, { key: 'missing', header: 'Missing', align: 'right', render: (r) => int(r.missing) },
        ]} />
      </Panel>
      <PageExplanation page="categorical" focus={{ column: col }} />
    </div>
  )
}
