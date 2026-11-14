import clsx from 'clsx'
import { useEffect, useState } from 'react'
import Plot, { usePalette } from '@/charts/Plot'
import { useBundle, useScoped } from '@/lib/hooks'
import { useApp } from '@/lib/state'
import { int, num, pct } from '@/lib/format'
import { DataTable, Empty, ErrorNote, Explain, Info, Notice, PageHeader, Panel, Segmented, Spinner, StatStrip } from '@/components/ui'
import PageExplanation from '@/components/PageExplanation'

const CLASS: Record<string, { label: string; tone: string }> = {
  potentially_erroneous: { label: 'Potentially erroneous', tone: 'text-sev-high border-sev-high/40 bg-sev-high/10' },
  legitimate_extreme: { label: 'Legitimate extreme', tone: 'text-sev-low border-sev-low/40 bg-sev-low/10' },
  statistical_outlier: { label: 'Statistical outlier', tone: 'text-sev-medium border-sev-medium/40 bg-sev-medium/10' },
}
const Tag = ({ c }: { c: string }) => <span className={clsx('whitespace-nowrap rounded border px-1.5 py-px text-2xs font-medium', CLASS[c]?.tone)}>{CLASS[c]?.label ?? c}</span>

export default function Outliers() {
  const b = useBundle()
  const p = usePalette()
  const { params, openRecords } = useApp()
  const out = b.outliers
  const [col, setCol] = useState<string>(params.column && out?.columns?.[params.column] ? params.column : out?.order?.[0])
  const [method, setMethod] = useState<'iqr' | 'zscore' | 'modified_z' | 'extreme'>('iqr')
  const [side, setSide] = useState<'both' | 'low' | 'high'>('both')
  const [offset, setOffset] = useState(0)
  useEffect(() => { if (params.column && out?.columns?.[params.column]) setCol(params.column) }, [params.column])
  useEffect(() => setOffset(0), [col, method, side])
  const dist = useScoped('distribution', col ? { column: col, bins: 'auto', scale: 'linear' } : undefined)
  const rows = useScoped('outliers/rows', col ? { column: col, method, side, limit: 50, offset } : undefined)
  if (!out || !out.order.length) return <><PageHeader title="Outliers" /><Empty title="No columns eligible for outlier detection">Outlier rules need continuous numeric columns with at least ten distinct values. Identifiers, binary and low-count columns are skipped.</Empty></>
  const o = out.columns[col]
  const tableRows = out.order.map((c: string) => ({ name: c, ...out.columns[c] }))

  return (
    <div className="space-y-5">
      <PageHeader title="Outliers" description="Values that are extreme within one column. Being extreme does not make a value wrong, so each one is labelled by how plausible it looks." />
      <StatStrip items={[
        { label: 'Outlier values (IQR)', value: int(out.total_outlier_values) }, { label: 'Rows affected', value: int(out.affected_rows), sub: pct(out.affected_rows_pct) + ' of rows' },
        { label: 'Columns with outliers', value: `${tableRows.filter((r: any) => r.iqr.count > 0).length} / ${out.order.length}` }, { label: 'Rows flagged in 2+ columns', value: int(out.rows_flagged_in_multiple_columns) },
      ]} />
      <Notice>Detected with the IQR rule, the z-score and the modified z-score. Multivariate anomalies, which are unusual combinations of values, are handled separately on the Anomalies page.</Notice>

      <Panel title="Columns ranked by outlier share" bodyClass="p-0" note="Click a row to inspect that column.">
        <DataTable maxHeight={320} dense rows={tableRows} rowKey={(r) => r.name} onRowClick={(r) => setCol(r.name)} defaultSort={{ key: 'pctv', dir: 'desc' }} cols={[
          { key: 'name', header: 'Column', render: (r) => <span className={r.name === col ? 'font-semibold text-accent' : 'font-medium'}>{r.name}</span> },
          { key: 'n', header: 'n', align: 'right', render: (r) => int(r.n) },
          { key: 'iqr', header: <span className="inline-flex items-center gap-1">IQR<Info k="iqr" /></span>, align: 'right', value: (r) => r.iqr.count, render: (r) => int(r.iqr.count) },
          { key: 'pctv', header: '% of values', align: 'right', value: (r) => r.iqr.pct, render: (r) => pct(r.iqr.pct) },
          { key: 'ext', header: 'Extreme (3×IQR)', align: 'right', value: (r) => r.iqr.extreme, render: (r) => int(r.iqr.extreme) },
          { key: 'z', header: <span className="inline-flex items-center gap-1">|z| &gt; 3<Info k="zscore" /></span>, align: 'right', value: (r) => r.zscore.count, render: (r) => int(r.zscore.count) },
          { key: 'mz', header: <span className="inline-flex items-center gap-1">|M| &gt; 3.5<Info k="modified_z" /></span>, align: 'right', value: (r) => r.modified_z.count, render: (r) => int(r.modified_z.count) },
          { key: 'err', header: <span className="inline-flex items-center gap-1">Erroneous?<Info k="outlier_classification" /></span>, align: 'right', value: (r) => r.classes.potentially_erroneous, render: (r) => (r.classes.potentially_erroneous ? <span className="font-semibold text-sev-high">{int(r.classes.potentially_erroneous)}</span> : '0') },
          { key: 'tail', header: 'Long tail', align: 'right', value: (r) => r.classes.legitimate_extreme, render: (r) => int(r.classes.legitimate_extreme) },
        ]} />
      </Panel>

      {o && (
        <>
          <div className="grid gap-5 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
            <Panel title={`${col}: distribution with IQR fences`} info="iqr" note="Dashed lines are the IQR fences. Click a bar to see the rows inside it.">
              {dist.isLoading ? <Spinner /> : dist.error ? <ErrorNote error={dist.error} /> : dist.data && (
                <Plot height={320} filename={`${col}_outliers`}
                  data={[{ type: 'bar', x: dist.data.hist.centers, y: dist.data.hist.counts, width: dist.data.hist.edges.slice(1).map((e: number, i: number) => e - dist.data.hist.edges[i]), customdata: dist.data.hist.edges.slice(0, -1).map((e: number, i: number) => [e, dist.data.hist.edges[i + 1], dist.data.hist.counts[i]]),
                    marker: { color: dist.data.hist.centers.map((c: number) => (c < o.fences.lower || c > o.fences.upper ? p.flag : p.accent)) }, hovertemplate: '%{customdata[0]:.4g} to %{customdata[1]:.4g}<br>%{customdata[2]:,} rows<extra></extra>' }]}
                  layout={{ bargap: 0.02, xaxis: { title: { text: col } }, yaxis: { title: { text: 'Rows' }, type: 'log' }, shapes: [o.fences.lower, o.fences.upper].map((x: number) => ({ type: 'line', x0: x, x1: x, yref: 'paper', y0: 0, y1: 1, line: { color: p.flag, width: 1.4, dash: 'dash' } })) }}
                  onClick={(e: any) => { const c = e.points?.[0]?.customdata; if (c) openRecords({ title: `${col} between ${num(c[0])} and ${num(c[1])}`, where: [{ column: col, op: 'range', min: c[0], max: c[1] }] }) }} />
              )}
              <p className="mt-1 text-xs text-muted">The count axis is logarithmic so that rare extreme values stay visible.</p>
            </Panel>
            <Panel title="What was detected">
              <Explain
                found={<>{int(o.iqr.count)} of {int(o.n)} values ({pct(o.iqr.pct)}) fall outside [{num(o.fences.lower)}, {num(o.fences.upper)}]; {int(o.iqr.extreme)} are beyond 3×IQR. The z-score flags {int(o.zscore.count)} and the modified z-score {int(o.modified_z.count)}. Of the IQR outliers: {int(o.classes.potentially_erroneous)} look potentially erroneous, {int(o.classes.legitimate_extreme)} look like a legitimate long tail and {int(o.classes.statistical_outlier)} are plain statistical outliers.</>}
                matters={o.classes.potentially_erroneous ? 'Impossible or sentinel-like values distort means, correlations and models and are usually worth fixing at the source.' : o.skew > 1 ? 'The column is right-skewed, so many IQR outliers are just the long tail; removing them would discard real information.' : 'Outliers pull the mean and inflate the standard deviation, which affects any method built on them.'}
                causes="Data-entry or unit errors, sentinel codes such as 999, mixed populations, or genuinely rare events."
                next={o.classes.potentially_erroneous ? 'Open the flagged rows below and compare them with the source system.' : 'Check the largest values against what is plausible for this variable, and compare the distribution on a log scale.'} />
            </Panel>
          </div>

          <Panel title={`Outlier rows in ${col}`} info="outlier_classification"
            actions={<><Segmented value={method} onChange={setMethod} label="Method" options={[{ value: 'iqr', label: 'IQR' }, { value: 'extreme', label: '3×IQR' }, { value: 'zscore', label: 'z-score' }, { value: 'modified_z', label: 'Modified z' }]} />
              <Segmented value={side} onChange={setSide} label="Side" options={[{ value: 'both', label: 'Both tails' }, { value: 'low', label: 'Low' }, { value: 'high', label: 'High' }]} /></>}
            bodyClass="p-0">
            {rows.isLoading && <div className="p-4"><Spinner /></div>}
            {rows.error && <div className="p-4"><ErrorNote error={rows.error} /></div>}
            {rows.data && (
              <>
                <DataTable maxHeight={460} dense rows={rows.data.rows} rowKey={(r) => r.index} onRowClick={(r) => openRecords({ title: `Row ${r.index}`, indices: [r.index], subtitle: `${col} = ${num(r.value)}` })} empty="No values flagged by this method." cols={[
                  { key: 'index', header: 'Row', render: (r) => <span className="text-faint">{r.index}</span> },
                  { key: 'value', header: col, align: 'right', render: (r) => <strong>{num(r.value)}</strong> },
                  { key: 'z', header: 'z', align: 'right', render: (r) => num(r.z, 2) }, { key: 'modified_z', header: 'Mod. z', align: 'right', render: (r) => num(r.modified_z, 2) },
                  { key: 'side', header: 'Tail' }, { key: 'class', header: 'Assessment', render: (r) => <Tag c={r.class} /> },
                  ...rows.data.context_columns.map((c: string) => ({ key: 'c_' + c, header: c, sortable: false, render: (r: any) => <span className="text-muted">{String(r.context[c] ?? '')}</span> })),
                ]} />
                <div className="flex items-center justify-between border-t border-line px-4 py-2 text-sm"><span className="text-muted">{int(rows.data.total)} flagged · showing {rows.data.total ? offset + 1 : 0}–{Math.min(offset + 50, rows.data.total)} (most extreme first)</span>
                  <div className="flex gap-2"><button className="btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>Previous</button><button className="btn" disabled={offset + 50 >= rows.data.total} onClick={() => setOffset(offset + 50)}>Next</button></div></div>
              </>
            )}
          </Panel>
        </>
      )}
      {out.skipped?.length > 0 && <p className="text-xs text-muted">Not analysed: {out.skipped.slice(0, 8).map((s: any) => `${s.column} (${s.reason})`).join(', ')}.</p>}
      <PageExplanation page="outliers" focus={{ column: col }} />
    </div>
  )
}
