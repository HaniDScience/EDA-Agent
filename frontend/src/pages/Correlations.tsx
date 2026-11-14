import { ChevronDown } from 'lucide-react'
import { useMemo, useState } from 'react'
import Plot, { usePalette } from '@/charts/Plot'
import { useBundle, useScoped } from '@/lib/hooks'
import { explainCorrelation } from '@/lib/explain'
import { int, num, pValue } from '@/lib/format'
import { DataTable, Empty, ErrorNote, Explain, Info, Notice, PageHeader, Panel, Segmented, Spinner } from '@/components/ui'
import { PairView } from './Relationships'
import PageExplanation from '@/components/PageExplanation'

export default function Correlations() {
  const b = useBundle()
  const p = usePalette()
  const available: string[] = b.correlation?.columns ?? []
  const [method, setMethod] = useState<'pearson' | 'spearman'>('pearson')
  const [minAbs, setMinAbs] = useState(0)
  const [chosen, setChosen] = useState<string[] | null>(null)
  const [pair, setPair] = useState<{ a: string; b: string } | null>(null)
  const [pick, setPick] = useState(false)
  const tooFew = chosen !== null && chosen.length < 2
  const q = useScoped('correlation', available.length >= 2 && !tooFew ? { method, columns: chosen, min_abs: 0 } : undefined)
  const d = q.data
  const masked = useMemo(() => (d ? d.matrix.map((row: (number | null)[], i: number) => row.map((v, j) => (v === null || (i !== j && Math.abs(v) < minAbs) ? null : v))) : []), [d, minAbs])
  const pairs = useMemo(() => (d?.pairs ?? []).filter((x: any) => Math.abs(x.r) >= minAbs), [d, minAbs])
  const cur = pair ?? (pairs[0] ? { a: pairs[0].a, b: pairs[0].b } : null)
  const curStats = cur ? (d?.pairs ?? []).find((x: any) => (x.a === cur.a && x.b === cur.b) || (x.a === cur.b && x.b === cur.a)) : null

  if (available.length < 2) return <><PageHeader title="Correlations" /><Empty title="Not enough numeric variables">Correlation analysis needs at least two numeric or binary columns. Identifiers and constants are excluded on purpose.</Empty></>
  const cols: string[] = d?.columns ?? available
  const show = cols.length <= 14

  return (
    <div className="space-y-5">
      <PageHeader title="Correlations" description="Pairwise association between numeric and binary variables. Click a cell to inspect the pair underneath."
        right={<Segmented value={method} onChange={setMethod} label="Correlation method" options={[{ value: 'pearson', label: 'Pearson' }, { value: 'spearman', label: 'Spearman' }]} />} />
      <Notice>These variables show associations in this dataset. A strong correlation does not establish a causal relationship.</Notice>
      <Panel bodyClass="grid items-end gap-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <label className="flex flex-col gap-1"><span className="label">Show only |r| ≥ {minAbs.toFixed(2)}</span><input type="range" min={0} max={0.95} step={0.05} value={minAbs} onChange={(e) => setMinAbs(Number(e.target.value))} aria-label="Minimum correlation strength" /></label>
        <div className="relative">
          <span className="label">Variables</span>
          <button className="btn mt-1 w-full justify-between" aria-expanded={pick} onClick={() => setPick(!pick)}>{chosen ? `${chosen.length} of ${available.length} selected` : `All ${available.length} variables`}<ChevronDown size={14} /></button>
          {pick && (
            <div className="absolute z-20 mt-1 max-h-72 w-full overflow-auto rounded-md border border-strong bg-surface p-2 shadow-lg">
              <div className="mb-1 flex gap-3 px-1 text-xs"><button className="text-accent hover:underline" onClick={() => setChosen(null)}>Select all</button><button className="text-accent hover:underline" onClick={() => setChosen([])}>Clear</button></div>
              {available.map((c) => { const on = chosen ? chosen.includes(c) : true; return (
                <label key={c} className="flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 text-sm hover:bg-sunken"><input type="checkbox" checked={on} onChange={(e) => { const base = chosen ?? available; const next = e.target.checked ? [...base, c] : base.filter((x) => x !== c); setChosen(next.length === available.length ? null : next) }} />{c}</label>) })}
            </div>
          )}
        </div>
      </Panel>
      {q.error && <ErrorNote error={q.error} />}
      {!d && q.isLoading && <Spinner />}
      {tooFew && <Notice>Select at least two variables.</Notice>}
      {d && !tooFew && cols.length >= 2 && (
        <>
          {d.sampled && <Notice>Spearman correlation was computed on a random sample of {int(b.sampling.sample_size)} rows.</Notice>}
          <div className="grid gap-5 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
            <Panel title={`${method === 'pearson' ? 'Pearson' : 'Spearman'} correlation matrix`} info={method} note={d.excluded?.length ? `Excluded: ${d.excluded.slice(0, 6).map((e: any) => e.column).join(', ')}${d.excluded.length > 6 ? '…' : ''} (identifiers, constants).` : undefined}>
              <Plot height={Math.min(760, Math.max(380, 44 * cols.length + 140))} filename={`${method}_correlation`}
                data={[{ type: 'heatmap', z: masked, x: cols, y: cols, zmin: -1, zmax: 1, xgap: 1, ygap: 1, colorscale: [[0, p.flag], [0.5, p.surface], [1, p.accent]], hoverongaps: false,
                  text: masked.map((r: (number | null)[]) => r.map((v) => (v === null ? '' : v.toFixed(2)))), texttemplate: show ? '%{text}' : undefined, textfont: { size: 11 },
                  hovertemplate: '%{y} × %{x}<br>r = %{z:.3f}<extra>click to inspect</extra>', colorbar: { thickness: 10, outlinewidth: 0, tickfont: { size: 10, color: p.muted } } }]}
                layout={{ margin: { l: 110, r: 8, t: 8, b: 110 }, xaxis: { tickangle: -40, automargin: true, showgrid: false }, yaxis: { autorange: 'reversed', automargin: true, showgrid: false } }}
                onClick={(e: any) => { const pt = e.points?.[0]; if (pt && pt.x !== pt.y) setPair({ a: pt.y, b: pt.x }) }} />
            </Panel>
            <Panel title={`Strongest pairs${minAbs > 0 ? ` (|r| ≥ ${minAbs.toFixed(2)})` : ''}`} bodyClass="p-0">
              <DataTable maxHeight={520} dense rows={pairs.slice(0, 60)} rowKey={(r) => r.a + r.b} onRowClick={(r) => setPair({ a: r.a, b: r.b })} cols={[
                { key: 'a', header: 'Variable A' }, { key: 'b', header: 'Variable B' },
                { key: 'r', header: 'r', align: 'right', render: (r) => <span className={r.r >= 0 ? 'text-accent' : 'text-flag'}>{num(r.r, 2)}</span> },
                { key: 'strength', header: 'Strength' }, { key: 'n', header: 'n', align: 'right', render: (r) => int(r.n) },
                { key: 'p_value', header: 'p', align: 'right', render: (r) => (r.p_value != null ? pValue(r.p_value) : '') },
              ]} empty="No pairs above the selected strength." />
            </Panel>
          </div>

          {cur && (
            <Panel title={`${cur.a} × ${cur.b}`} actions={curStats?.gap_flag ? <span className="text-xs text-sev-medium">Pearson and Spearman differ noticeably</span> : undefined}>
              <PairView x={cur.a} y={cur.b} compact />
              {curStats && <div className="mt-4 border-t border-line pt-4"><Explain {...explainCorrelation(cur.a, cur.b, curStats)} /></div>}
            </Panel>
          )}

          {d.vif?.length > 0 && (
            <Panel title="Multicollinearity (VIF)" info="vif" bodyClass="p-0" note="VIF above 5 suggests redundancy; above 10 is serious for linear models.">
              <DataTable maxHeight={280} dense rows={d.vif} defaultSort={{ key: 'vif', dir: 'desc' }} cols={[
                { key: 'column', header: 'Variable' },
                { key: 'vif', header: 'VIF', align: 'right', value: (r) => (r.infinite ? 1e9 : r.vif), render: (r) => <span className={r.infinite || r.vif >= 10 ? 'font-semibold text-sev-high' : r.vif >= 5 ? 'font-medium text-sev-medium' : ''}>{r.infinite ? '∞' : num(r.vif, 3)}</span> },
              ]} />
            </Panel>
          )}
        </>
      )}
      <PageExplanation page="correlations" />
    </div>
  )
}
