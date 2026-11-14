import clsx from 'clsx'
import { useEffect, useMemo, useState } from 'react'
import Plot, { usePalette } from '@/charts/Plot'
import { useBundle, useScoped } from '@/lib/hooks'
import { useApp } from '@/lib/state'
import { explainCorrelation } from '@/lib/explain'
import { int, num, pValue, pct } from '@/lib/format'
import { DataTable, Empty, ErrorNote, Explain, Info, Notice, PageHeader, Panel, Segmented, Select, Spinner } from '@/components/ui'
import PageExplanation from '@/components/PageExplanation'

function Metric({ k, v, sub }: { k: string; v: React.ReactNode; sub?: string }) {
  return <div><div className="label">{k}</div><div className="text-base font-semibold">{v}</div>{sub && <div className="text-xs text-muted">{sub}</div>}</div>
}

/** Fetches and renders the right analysis for any pair of variables. Reused by Correlations. */
export function PairView({ x, y, compact }: { x: string; y: string; compact?: boolean }) {
  const p = usePalette()
  const { openRecords } = useApp()
  const q = useScoped('relationship', { x, y })
  const [sel, setSel] = useState<number[]>([])
  const [mode, setMode] = useState<'counts' | 'rowpct' | 'stacked'>('rowpct')
  useEffect(() => setSel([]), [x, y])
  if (q.isLoading) return <Spinner label="Analysing relationship" />
  if (q.error) return <ErrorNote error={q.error} />
  const d = q.data
  if (!d) return null
  if (d.note && !d.points && !d.groups?.length) return <Notice>{d.note}</Notice>

  if (d.kind === 'num_num') {
    const pr = d.pearson, sr = d.spearman, rg = d.regression
    return (
      <div className="space-y-4">
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-5">
          <Metric k="Pearson r" v={num(pr?.r, 3)} sub={`p ${pValue(pr?.p)}`} /><Metric k="Spearman ρ" v={num(sr?.rho, 3)} sub={`p ${pValue(sr?.p)}`} />
          <Metric k="R² (linear)" v={num(rg?.r2, 3)} /><Metric k="Slope" v={num(rg?.slope, 3)} /><Metric k="Complete rows" v={int(d.n)} />
        </div>
        <Plot height={compact ? 320 : 430} filename={`${y}_vs_${x}`}
          data={[
            { type: 'scattergl', mode: 'markers', x: d.points.x, y: d.points.y, customdata: d.points.index, name: 'rows', marker: { color: p.accent, size: 5, opacity: 0.4 }, hovertemplate: `${x}: %{x:.4g}<br>${y}: %{y:.4g}<br>row %{customdata}<extra></extra>`, selected: { marker: { color: p.flag, opacity: 1, size: 7 } }, unselected: { marker: { opacity: 0.15 } } },
            ...(rg ? [{ type: 'scatter', mode: 'lines', x: [rg.x0, rg.x1], y: [rg.intercept + rg.slope * rg.x0, rg.intercept + rg.slope * rg.x1], name: 'Linear fit', line: { color: p.flag, width: 2 }, hoverinfo: 'skip' }] : []),
            ...(d.lowess ? [{ type: 'scatter', mode: 'lines', x: d.lowess.x, y: d.lowess.y, name: 'LOWESS trend', line: { color: p.ink, width: 2, dash: 'dash' }, hoverinfo: 'skip' }] : []),
          ]}
          layout={{ dragmode: 'select', xaxis: { title: { text: x } }, yaxis: { title: { text: y } } }}
          onSelected={(e: any) => setSel((e?.points ?? []).map((pt: any) => pt.customdata).filter((v: any) => v !== undefined))} />
        <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
          <span>Drag on the chart to select points{d.sampled_points ? `; showing ${int(d.points.x.length)} of ${int(d.n)} rows (random sample)` : ''}.</span>
          {sel.length > 0 && <button className="btn" onClick={() => openRecords({ title: `${sel.length} selected points`, indices: sel, subtitle: `${x} vs ${y}` })}>Inspect {int(sel.length)} selected rows</button>}
          <span className="ml-auto flex items-center gap-1">Pearson <Info k="pearson" /> Spearman <Info k="spearman" /> LOWESS <Info k="lowess" /></span>
        </div>
        {!compact && <Explain {...explainCorrelation(x, y, { r: pr?.r, strength: Math.abs(pr?.r) >= 0.7 ? 'very strong' : Math.abs(pr?.r) >= 0.5 ? 'strong' : Math.abs(pr?.r) >= 0.3 ? 'moderate' : Math.abs(pr?.r) >= 0.1 ? 'weak' : 'negligible', direction: pr?.r >= 0 ? 'positive' : 'negative', pearson: pr?.r, spearman: sr?.rho, n: d.n, gap_flag: Math.abs(pr?.r - sr?.rho) > 0.2 })} />}
        {d.slope_text && <p className="text-sm text-muted">{d.slope_text}</p>}
      </div>
    )
  }

  if (d.kind === 'cat_num') {
    const groups = [...d.groups].sort((a: any, c: any) => c.median - a.median)
    const t = d.tests
    return (
      <div className="space-y-4">
        {t && <div className="grid grid-cols-2 gap-4 sm:grid-cols-5">
          <Metric k="Effect size η²" v={num(t.eta_squared, 3)} sub={t.eta_label} />
          {t.kruskal && <Metric k="Kruskal-Wallis p" v={pValue(t.kruskal.p)} />}{t.anova && <Metric k="ANOVA p" v={pValue(t.anova.p)} />}
          {t.mann_whitney && <Metric k="Mann-Whitney p" v={pValue(t.mann_whitney.p)} />}{t.cohens_d != null && <Metric k="Cohen's d" v={num(t.cohens_d, 2)} />}
          <Metric k="Rows compared" v={int(d.n)} sub={`${d.n_groups} groups`} />
        </div>}
        <Plot height={compact ? 300 : Math.max(300, 34 * groups.length + 90)} filename={`${d.numeric}_by_${d.category}`}
          data={groups.map((g: any, i: number) => ({ type: 'box', orientation: 'h', y0: String(g.group), x: g.values, name: String(g.group), boxmean: true, marker: { color: p.series[i % p.series.length], size: 3, opacity: 0.5 }, line: { color: p.series[i % p.series.length] }, hovertemplate: '%{x:.4g}<extra>' + String(g.group) + '</extra>' }))}
          layout={{ showlegend: false, xaxis: { title: { text: d.numeric } }, yaxis: { automargin: true, autorange: 'reversed', type: 'category' }, margin: { l: 120, r: 16, t: 10, b: 44 } }}
          onClick={(e: any) => { const g = e.points?.[0]?.y ?? e.points?.[0]?.y0; if (g !== undefined) openRecords({ title: `${d.category} = ${g}`, where: [{ column: d.category, op: 'in', values: [String(g)] }] }) }} />
        <DataTable maxHeight={260} dense rows={groups} onRowClick={(r: any) => openRecords({ title: `${d.category} = ${r.group}`, where: [{ column: d.category, op: 'in', values: [String(r.group)] }] })} cols={[
          { key: 'group', header: d.category }, { key: 'count', header: 'n', align: 'right', render: (r: any) => int(r.count) }, { key: 'mean', header: 'Mean', align: 'right', render: (r: any) => num(r.mean) },
          { key: 'median', header: 'Median', align: 'right', render: (r: any) => num(r.median) }, { key: 'std', header: 'Std', align: 'right', render: (r: any) => num(r.std) },
          { key: 'min', header: 'Min', align: 'right', render: (r: any) => num(r.min) }, { key: 'max', header: 'Max', align: 'right', render: (r: any) => num(r.max) },
        ]} />
        {d.omitted_groups > 0 && <Notice>Showing the {d.n_groups} largest groups; {d.omitted_groups} smaller group(s) were left out.</Notice>}
        {d.interpretation && <p className="text-sm">{d.interpretation}</p>}
        <p className="flex items-center gap-1 text-xs text-muted">Methods: ANOVA <Info k="anova" /> Kruskal-Wallis <Info k="kruskal" /> {t?.mann_whitney && <>Mann-Whitney <Info k="mann_whitney" /></>}</p>
      </div>
    )
  }

  // cat_cat
  const z = mode === 'counts' ? d.counts : d.row_pct
  return (
    <div className="space-y-4">
      {d.cramers_v != null && <div className="grid grid-cols-2 gap-4 sm:grid-cols-5">
        <Metric k="Cramér's V" v={num(d.cramers_v, 3)} sub={d.strength} /><Metric k="χ² p-value" v={pValue(d.p_value)} /><Metric k="χ²" v={num(d.chi2, 3)} sub={`${d.dof} df`} /><Metric k="Rows" v={int(d.n)} />
      </div>}
      {d.expected_warning && <Notice tone="warn">{pct(100 * d.share_expected_lt5, 0)} of cells have an expected count below 5, so the χ² p-value is unreliable.</Notice>}
      <div className="flex items-center justify-between"><Segmented value={mode} onChange={setMode} label="View" options={[{ value: 'rowpct', label: 'Row %' }, { value: 'counts', label: 'Counts' }, { value: 'stacked', label: 'Stacked bars' }]} />
        <span className="flex items-center gap-1 text-xs text-muted">Cramér's V <Info k="cramers_v" /> χ² <Info k="chi_square" /></span></div>
      {mode === 'stacked' ? (
        <Plot height={Math.max(260, 34 * d.rows.length + 110)} filename={`${x}_by_${y}`}
          data={d.cols.map((c: string, j: number) => ({ type: 'bar', orientation: 'h', y: d.rows, x: d.row_pct.map((r: number[]) => r[j]), name: String(c), marker: { color: p.series[j % p.series.length] }, hovertemplate: `${y} = ${c}<br>%{x:.1f}% of ${x} = %{y}<extra></extra>` }))}
          layout={{ barmode: 'stack', xaxis: { title: { text: `% of ${d.a}` }, range: [0, 100] }, yaxis: { autorange: 'reversed', type: 'category', automargin: true }, legend: { orientation: 'h', y: 1.12 } }} />
      ) : (
        <Plot height={Math.max(260, 36 * d.rows.length + 110)} filename={`${x}_${y}_heatmap`}
          data={[{ type: 'heatmap', z, x: d.cols.map(String), y: d.rows.map(String), colorscale: [[0, p.surface], [1, p.accent]], xgap: 2, ygap: 2, text: z.map((r: number[]) => r.map((v) => (mode === 'counts' ? int(v) : `${v.toFixed(1)}%`))), texttemplate: '%{text}', textfont: { size: 11 },
            hovertemplate: `${d.a} = %{y}<br>${d.b} = %{x}<br>%{text}<extra></extra>`, colorbar: { thickness: 8, outlinewidth: 0, tickfont: { size: 10, color: p.muted } } }]}
          layout={{ xaxis: { title: { text: d.b }, type: 'category', side: 'bottom' }, yaxis: { title: { text: d.a }, autorange: 'reversed', type: 'category' }, margin: { l: 110, r: 16, t: 10, b: 60 } }} />
      )}
      {d.interpretation && <p className="text-sm">{d.interpretation}</p>}
      {(d.collapsed.a > 0 || d.collapsed.b > 0) && <p className="text-xs text-muted">Rare categories were grouped as "(other)" to keep the table readable.</p>}
    </div>
  )
}

export default function Relationships() {
  const b = useBundle()
  const { params } = useApp()
  const sch: any[] = b.schema.columns
  const usable = sch.filter((c) => ['numeric_continuous', 'numeric_discrete', 'categorical', 'boolean', 'binary', 'high_cardinality'].includes(c.role))
  const names: string[] = usable.map((c) => c.name)
  const rec = b.recommendations
  const first = rec?.items?.[0]
  const [x, setX] = useState<string>(params.x && names.includes(params.x) ? params.x : first?.x ?? names[0])
  const [y, setY] = useState<string>(params.y && names.includes(params.y) ? params.y : first?.y ?? names[1])
  useEffect(() => { if (params.x && params.y && names.includes(params.x) && names.includes(params.y)) { setX(params.x); setY(params.y) } }, [params.x, params.y])
  const opts = useMemo(() => [
    { group: 'Numeric', items: usable.filter((c) => c.role.startsWith('numeric')) }, { group: 'Categorical', items: usable.filter((c) => !c.role.startsWith('numeric')) },
  ].flatMap((g) => g.items.map((c) => ({ value: c.name, group: g.group }))), [usable])
  if (names.length < 2) return <><PageHeader title="Relationships" /><Empty title="Not enough variables">Relationship analysis needs at least two numeric or categorical columns. Identifiers, text and constant columns are excluded.</Empty></>

  return (
    <div className="space-y-5">
      <PageHeader title="Relationships" description="Pick two variables and the right chart and test are chosen from their types. Or start from the pairs the planner ranked as most worth a look." />
      <div className="grid gap-5 xl:grid-cols-[320px_minmax(0,1fr)]">
        <Panel title="Recommended pairs" bodyClass="p-0" note={rec?.weak ? 'No pair reached the thresholds; choose variables manually.' : `Ranked from ${int(rec?.n_candidates ?? 0)} candidates. Target-like variables come first.`}>
          {!rec?.items?.length ? <div className="p-4"><Empty title="No standout pairs" /></div> : (
            <ul className="max-h-[640px] overflow-auto">
              {rec.items.map((it: any) => {
                const active = (it.x === x && it.y === y) || (it.x === y && it.y === x)
                return (
                  <li key={it.x + it.y}><button onClick={() => { setX(it.x); setY(it.y) }} className={clsx('block w-full border-b border-line px-4 py-2.5 text-left hover:bg-sunken', active && 'bg-accent-soft')}>
                    <div className="flex items-center justify-between gap-2 text-sm font-medium"><span className="truncate">{it.x} × {it.y}</span><span className="shrink-0 text-xs font-normal text-muted">{it.metric} {num(it.score, 2)}</span></div>
                    <div className="mt-0.5 text-xs text-muted">{it.reason}{it.involves_target ? ' Involves a possible target.' : ''}</div></button></li>
                )
              })}
            </ul>
          )}
        </Panel>
        <div className="space-y-5">
          <Panel bodyClass="grid items-end gap-4 sm:grid-cols-[1fr_1fr_auto]">
            <Select label="Variable X" value={x} onChange={setX} options={opts} /><Select label="Variable Y" value={y} onChange={setY} options={opts} />
            <button className="btn" onClick={() => { setX(y); setY(x) }}>Swap</button>
          </Panel>
          {x === y ? <Notice>Choose two different variables.</Notice> : <Panel title={`${y} vs ${x}`}><PairView x={x} y={y} /></Panel>}
        </div>
      </div>
      <PageExplanation page="relationships" focus={x !== y ? { x, y } : undefined} />
    </div>
  )
}
