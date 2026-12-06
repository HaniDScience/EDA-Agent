import { ChevronDown, ChevronRight } from 'lucide-react'
import { useState } from 'react'
import Plot, { usePalette } from '@/charts/Plot'
import { useBundle, useScoped } from '@/lib/hooks'
import { useApp } from '@/lib/state'
import { int, num, pct } from '@/lib/format'
import { DataTable, Empty, ErrorNote, Explain, Info, Notice, PageHeader, Panel, Spinner, StatStrip } from '@/components/ui'
import PageExplanation from '@/components/PageExplanation'

export default function Anomalies() {
  const b = useBundle()
  const p = usePalette()
  const { openRecords, readOnly } = useApp()
  const [contam, setContam] = useState(0.02)
  const [applied, setApplied] = useState(0.02)
  const [open, setOpen] = useState<number | null>(null)
  const plan = b.plan.steps.find((s: any) => s.tool === 'anomalies')
  const q = useScoped('anomalies', plan?.run ? { contamination: applied, n_neighbors: 20 } : undefined)
  const d = q.data

  if (!plan?.run) return <><PageHeader title="Anomalies" /><Empty title="Anomaly detection was not activated">{plan?.reason?.replace('Skipped. ', '') ?? 'The dataset structure does not support multivariate anomaly detection.'}</Empty></>
  return (
    <div className="space-y-5">
      <PageHeader title="Anomalies" description="Records whose combination of values is unusual, even when each value on its own looks ordinary. This is different from the single-column outliers on the previous page." />
      {!readOnly && <Panel bodyClass="flex flex-wrap items-end gap-5">
        <label className="flex w-72 max-w-full flex-col gap-1"><span className="label flex items-center justify-between"><span>Expected anomaly share: {pct(contam * 100, 1)}</span></span>
          <input type="range" min={0.005} max={0.1} step={0.005} value={contam} onChange={(e) => setContam(Number(e.target.value))} aria-label="Contamination" /></label>
        <button className="btn btn-primary" disabled={contam === applied || q.isFetching} onClick={() => setApplied(contam)}>Re-run detection</button>
        <p className="max-w-md text-xs text-muted">This sets how many records are flagged, so the counts are a ranking cut-off rather than a measured error rate.</p>
      </Panel>}
      {q.error && <ErrorNote error={q.error} />}
      {!d && q.isLoading && <Spinner label="Scoring records" />}
      {d && !d.active && <Empty title="Anomaly detection was not run">{d.reason}</Empty>}
      {d?.active && (
        <>
          {d.sampled && <Notice>Scored on a random sample of {int(d.n_rows_scored)} rows to keep this interactive.</Notice>}
          <StatStrip items={[
            { label: 'Isolation Forest', value: int(d.counts.isolation_forest), sub: `of ${int(d.n_rows_scored)} rows` }, { label: 'Local Outlier Factor', value: int(d.counts.lof), sub: `${int(d.config.lof_rows)} rows scored` },
            { label: 'Mahalanobis', value: int(d.counts.mahalanobis) }, { label: 'Flagged by 2+ methods', value: int(d.counts.consensus), sub: pct(d.pct.consensus, 2) + ' of rows' }, { label: 'Features used', value: d.features.length },
          ]} />
          <div className="grid gap-5 xl:grid-cols-2">
            <Panel title="Records in two dimensions" info="pca_projection" note={`PC1 and PC2 explain ${pct(100 * (d.projection.explained_variance[0] + d.projection.explained_variance[1]), 0)} of the variance. Click a point to inspect the record.`}>
              <Plot height={380} filename="anomaly_projection"
                data={[0, 1, 2].map((k) => {
                  const idx = d.projection.x.map((_: number, i: number) => i).filter((i: number) => (k === 0 ? d.projection.flag[i] === 0 : k === 1 ? d.projection.flag[i] === 1 && d.projection.consensus[i] === 0 : d.projection.consensus[i] === 1))
                  return { type: 'scattergl', mode: 'markers', name: ['Normal', 'Flagged by Isolation Forest', 'Flagged by 2+ methods'][k], x: idx.map((i: number) => d.projection.x[i]), y: idx.map((i: number) => d.projection.y[i]), customdata: idx.map((i: number) => d.projection.index[i]),
                    marker: { color: [p.faint, p.accent, p.flag][k], size: [4, 7, 8][k], opacity: [0.35, 0.9, 1][k] }, hovertemplate: 'row %{customdata}<extra></extra>' }
                })}
                layout={{ xaxis: { title: { text: `PC1 (${pct(100 * d.projection.explained_variance[0], 0)})` } }, yaxis: { title: { text: `PC2 (${pct(100 * d.projection.explained_variance[1], 0)})` } } }}
                onClick={(e: any) => { const r = e.points?.[0]?.customdata; if (r !== undefined) openRecords({ title: `Row ${r}`, indices: [r] }) }} />
            </Panel>
            <Panel title="Anomaly score distribution" info="isolation_forest" note="Higher scores are more isolated. The dashed line is the Isolation Forest cut-off.">
              <Plot height={380} filename="anomaly_scores"
                data={[{ type: 'bar', x: d.score_hist.counts.map((_: number, i: number) => (d.score_hist.edges[i] + d.score_hist.edges[i + 1]) / 2), y: d.score_hist.counts, marker: { color: d.score_hist.counts.map((_: number, i: number) => ((d.score_hist.edges[i] + d.score_hist.edges[i + 1]) / 2 >= d.score_hist.cutoff ? p.flag : p.accent)) }, hovertemplate: 'score %{x:.3f}<br>%{y:,} rows<extra></extra>' }]}
                layout={{ bargap: 0.03, xaxis: { title: { text: 'Isolation Forest score' } }, yaxis: { title: { text: 'Rows' } }, shapes: [{ type: 'line', x0: d.score_hist.cutoff, x1: d.score_hist.cutoff, yref: 'paper', y0: 0, y1: 1, line: { color: p.flag, width: 1.5, dash: 'dash' } }] }} />
            </Panel>
          </div>

          <Panel title="Most anomalous records and why they were flagged" info="contribution" bodyClass="p-0" note="The reasons are an approximate explanation: the features where the record is furthest from the typical value, measured with a robust z-score.">
            <ul>
              {d.rows.slice(0, 40).map((r: any, i: number) => (
                <li key={r.index} className="border-b border-line last:border-b-0">
                  <button className="flex w-full items-start gap-3 px-4 py-2.5 text-left hover:bg-sunken" aria-expanded={open === i} onClick={() => setOpen(open === i ? null : i)}>
                    {open === i ? <ChevronDown size={15} className="mt-0.5 shrink-0 text-faint" /> : <ChevronRight size={15} className="mt-0.5 shrink-0 text-faint" />}
                    <span className="w-16 shrink-0 text-sm text-faint">Row {r.index}</span>
                    <span className="min-w-0 flex-1 text-sm">{r.summary}</span>
                    <span className="hidden shrink-0 text-xs text-muted sm:block">{r.flagged_by.join(', ') || 'below cut-offs'}</span>
                  </button>
                  {open === i && (
                    <div className="space-y-3 bg-sunken/50 px-4 py-3 pl-12">
                      <ul className="space-y-1 text-sm">{r.reasons.map((x: any) => <li key={x.column}>{x.text}</li>)}</ul>
                      <div className="text-xs text-muted">Isolation score {num(r.iso_score, 3)} · LOF {num(r.lof, 3)} · Mahalanobis d² {num(r.mahalanobis_d2, 3)}</div>
                      <button className="btn" onClick={() => openRecords({ title: `Row ${r.index}`, indices: [r.index], subtitle: 'Flagged as anomalous' })}>Show full record</button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </Panel>

          <Panel title="Interpretation">
            <Explain found={`${int(d.counts.consensus)} records are flagged by at least two of Isolation Forest (${int(d.counts.isolation_forest)}), LOF (${int(d.counts.lof)}) and Mahalanobis distance (${int(d.counts.mahalanobis)}), using ${d.features.length} numeric features at ${pct(d.config.contamination * 100)} contamination.`}
              matters="Anomalies can be data errors, fraud-like behaviour or genuinely rare cases. Records several methods agree on are the most likely to deserve attention."
              causes="Combinations that never occur together (for example a very high total with very short tenure), measurement problems, or a different subpopulation."
              next="Read the top records' reasons, then check whether they also appear on the Outliers page. Change the contamination to see how stable the ranking is." />
          </Panel>
        </>
      )}
      <PageExplanation page="anomalies" />
    </div>
  )
}
