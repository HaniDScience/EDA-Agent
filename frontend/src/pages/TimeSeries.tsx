import { useState } from 'react'
import Plot, { usePalette } from '@/charts/Plot'
import { useBundle, useScoped } from '@/lib/hooks'
import { int, num, pValue } from '@/lib/format'
import { DataTable, ErrorNote, Explain, Info, Notice, PageHeader, Panel, Select, Spinner, StatStrip } from '@/components/ui'
import PageExplanation from '@/components/PageExplanation'

export default function TimeSeries() {
  const b = useBundle()
  const p = usePalette()
  const ov = b.timeseries
  const [date, setDate] = useState<string>(ov.primary)
  const [freq, setFreq] = useState<string>('')
  const [metric, setMetric] = useState<string>('')
  const [agg, setAgg] = useState<string>('count')
  const [win, setWin] = useState<number | ''>('')
  const q = useScoped('timeseries', { date_column: date, freq: freq || null, metric: metric || null, agg: metric ? agg : 'count', window: win || null })
  const d = q.data
  const info = ov.columns.find((c: any) => c.column === date)
  const y = d?.y as (number | null)[] | undefined

  return (
    <div className="space-y-5">
      <PageHeader title="Time Series" description="Observations over time: trend, seasonality, missing periods and unusual spikes. Pick the date column, the period and what to aggregate." />
      <Panel bodyClass="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <Select label="Date column" value={date} onChange={setDate} options={ov.columns.map((c: any) => ({ value: c.column }))} />
        <Select label="Period" value={freq} onChange={setFreq} options={[{ value: '', label: `Auto (${info?.suggested_freq ?? ''})` }, ...ov.freqs.map((f: string) => ({ value: f }))]} />
        <Select label="Measure" value={metric} onChange={setMetric} options={[{ value: '', label: 'Number of records' }, ...ov.metrics.map((m: string) => ({ value: m, label: m }))]} />
        <Select label="Aggregation" value={metric ? agg : 'count'} onChange={setAgg} options={(metric ? ov.aggs : ['count']).map((a: string) => ({ value: a }))} />
        <label className="flex flex-col gap-1"><span className="label">Rolling window (periods)</span><input className="input" type="number" min={2} max={500} placeholder={d ? String(d.window) : 'auto'} value={win} onChange={(e) => setWin(e.target.value === '' ? '' : Number(e.target.value))} /></label>
      </Panel>
      {info && <p className="text-xs text-muted">{int(info.n_valid)} dated rows from {String(info.min).slice(0, 10)} to {String(info.max).slice(0, 10)}{info.n_null ? ` · ${int(info.n_null)} rows have no date and are excluded` : ''}{info.duplicate_timestamps ? ` · ${int(info.duplicate_timestamps)} repeated timestamps` : ''}.</p>}
      {q.error && <ErrorNote error={q.error} />}
      {!d && q.isLoading && <Spinner label="Aggregating" />}
      {d && (
        <>
          {d.freq_requested_coarsened && <Notice>The chosen period would create too many points, so the data was aggregated {d.freq}.</Notice>}
          <StatStrip items={[
            { label: 'Periods', value: int(d.n_periods), sub: d.freq }, { label: 'Empty periods', value: int(d.n_empty_periods), sub: num(d.empty_pct, 3) + '%', tone: d.empty_pct >= 10 ? 'warn' : undefined },
            { label: 'Peak period', value: String(d.summary_stats.peak_period ?? '').slice(0, 10), sub: `value ${num(d.summary_stats.max)}` }, { label: 'Unusual periods', value: d.n_spikes },
            { label: 'Trend', value: d.trend ? (d.trend.significant ? d.trend.direction : 'none detected') : 'n/a', sub: d.trend ? `τ = ${num(d.trend.kendall_tau, 2)}, p ${pValue(d.trend.p_value)}` : 'too few periods' },
          ]} />
          <Panel title={`${metric ? `${agg} of ${metric}` : 'Records'}, ${d.freq}`} info="rolling" note="Zoom by dragging; double-click to reset. Red markers are periods far from the rolling median.">
            <Plot height={400} filename="time_series"
              data={[
                { type: 'scatter', mode: 'lines', name: 'Rolling mean ± 1 SD (upper)', x: d.x, y: d.rolling_mean.map((m: number | null, i: number) => (m === null || d.rolling_std[i] === null ? null : m + d.rolling_std[i])), line: { width: 0 }, hoverinfo: 'skip', showlegend: false },
                { type: 'scatter', mode: 'lines', name: '± 1 SD band', x: d.x, y: d.rolling_mean.map((m: number | null, i: number) => (m === null || d.rolling_std[i] === null ? null : m - d.rolling_std[i])), fill: 'tonexty', fillcolor: p.accentSoft, line: { width: 0 }, hoverinfo: 'skip' },
                { type: 'scatter', mode: 'lines+markers', name: 'Observed', x: d.x, y, line: { color: p.faint, width: 1.2 }, marker: { size: 3 }, hovertemplate: '%{x|%Y-%m-%d}<br>%{y:,.4g}<extra></extra>' },
                { type: 'scatter', mode: 'lines', name: `Rolling mean (${d.window})`, x: d.x, y: d.rolling_mean, line: { color: p.accent, width: 2.4 }, hovertemplate: 'rolling mean %{y:,.4g}<extra></extra>' },
                { type: 'scatter', mode: 'markers', name: 'Spike / drop', x: d.spikes.map((s: any) => s.x), y: d.spikes.map((s: any) => s.y), marker: { color: p.flag, size: 10, symbol: 'diamond' }, hovertemplate: '%{x|%Y-%m-%d}: %{y:,.4g}<extra>unusual</extra>' },
              ]}
              layout={{ xaxis: { rangeslider: { visible: true, thickness: 0.06 } }, yaxis: { title: { text: metric ? `${agg} of ${metric}` : 'Records' } }, hovermode: 'x unified' }} />
          </Panel>
          <div className="grid gap-5 xl:grid-cols-2">
            <Panel title="Seasonality" info="seasonality">
              {d.seasonality.acf_at_lag != null ? (
                <p className="mb-3 text-sm">Autocorrelation at lag {d.seasonality.lag} is <strong>{num(d.seasonality.acf_at_lag, 2)}</strong> (significance band ±{num(d.seasonality.threshold, 2)}): {d.seasonality.indicated ? 'a repeating pattern is indicated.' : 'no clear repeating pattern.'}</p>
              ) : <p className="mb-3 text-sm text-muted">Not enough periods to test for seasonality at this resolution.</p>}
              {Object.entries(d.seasonality.profiles).map(([k, prof]: [string, any]) => (
                <div key={k} className="mb-2"><div className="label mb-1">{k === 'day_of_week' ? 'Average by day of week' : k === 'month_of_year' ? 'Average by month' : 'Average by hour of day'}</div>
                  <Plot height={180} filename={k} data={[{ type: 'bar', x: prof.map((r: any) => r.label), y: prof.map((r: any) => r.mean), marker: { color: p.accent }, hovertemplate: '%{x}: %{y:,.4g}<extra></extra>' }]} layout={{ margin: { l: 48, r: 8, t: 6, b: 30 } }} /></div>
              ))}
            </Panel>
            <Panel title="Gaps and unusual periods" bodyClass="p-0">
              <div className="border-b border-line px-4 py-3 text-sm font-medium">Missing periods</div>
              {d.gaps.length ? <DataTable maxHeight={200} dense rows={d.gaps} cols={[{ key: 'start', header: 'From', render: (r: any) => String(r.start).slice(0, 10) }, { key: 'end', header: 'To', render: (r: any) => String(r.end).slice(0, 10) }, { key: 'periods', header: 'Empty periods', align: 'right' }]} /> : <p className="px-4 py-3 text-sm text-muted">Every period has at least one record.</p>}
              <div className="border-y border-line px-4 py-3 text-sm font-medium">Spikes and drops <Info k="spikes" /></div>
              {d.spikes.length ? <DataTable maxHeight={240} dense rows={d.spikes} cols={[{ key: 'x', header: 'Period', render: (r: any) => String(r.x).slice(0, 10) }, { key: 'kind', header: 'Type' }, { key: 'y', header: 'Value', align: 'right', render: (r: any) => num(r.y) }, { key: 'score', header: 'Robust score', align: 'right', render: (r: any) => num(r.score, 2) }]} /> : <p className="px-4 py-3 text-sm text-muted">No period deviates strongly from its neighbours.</p>}
            </Panel>
          </div>
          <Panel title="Interpretation" info="trend">
            <Explain
              found={<>{d.trend ? `The series trends ${d.trend.direction} (${d.trend.relative_change_pct != null ? `${num(d.trend.relative_change_pct, 3)}% change across the period; ` : ''}Kendall τ = ${num(d.trend.kendall_tau, 2)}, p ${pValue(d.trend.p_value)}), which is ${d.trend.significant ? 'statistically distinguishable from no trend' : 'not statistically significant'}. ` : 'Too few periods to test for a trend. '}{d.n_empty_periods ? `${int(d.n_empty_periods)} periods contain no records. ` : ''}{d.n_spikes ? `${d.n_spikes} periods are unusually high or low.` : ''}</>}
              matters="A trend or seasonal pattern means the data is not stationary, so averages over the whole period and random train/test splits can mislead."
              causes="Real growth or decline, changes in how data is collected, batch loads, holidays and weekly rhythms. Empty periods often mean an outage rather than no activity."
              next="Check what happened at the largest spikes and gaps, and compare periods before and after any change in the trend." />
          </Panel>
        </>
      )}
      <PageExplanation page="timeseries" />
    </div>
  )
}
