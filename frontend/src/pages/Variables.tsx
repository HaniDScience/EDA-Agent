import clsx from 'clsx'
import { useEffect, useMemo, useState } from 'react'
import Plot, { usePalette } from '@/charts/Plot'
import { useBundle, useScoped } from '@/lib/hooks'
import { useApp } from '@/lib/state'
import { int, num, pct, roleLabel } from '@/lib/format'
import { DataTable, Empty, ErrorNote, Explain, Info, Notice, PageHeader, Panel, Select, Spinner } from '@/components/ui'
import PageExplanation from '@/components/PageExplanation'

function KV({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-1.5 text-sm sm:grid-cols-3">
      {rows.map(([k, v]) => <div key={k}><dt className="label">{k}</dt><dd className="font-medium">{v}</dd></div>)}
    </dl>
  )
}

function NumericDetail({ column }: { column: string }) {
  const p = usePalette()
  const q = useScoped('distribution', { column, bins: 'auto', scale: 'linear' })
  if (q.isLoading) return <Spinner />
  if (q.error) return <ErrorNote error={q.error} />
  const d = q.data
  const s = d.stats
  return (
    <div className="space-y-4">
      <KV rows={[['Count', int(s.count)], ['Mean', num(s.mean)], ['Median', num(s.median)], ['Std deviation', num(s.std)], ['Min', num(s.min)], ['Max', num(s.max)],
        ['Q1 (25%)', num(s.q1)], ['Q3 (75%)', num(s.q3)], ['IQR', num(s.iqr)], ['Skewness', num(s.skew)], ['Excess kurtosis', num(s.kurtosis)], ['Distinct values', int(s.n_unique)]]} />
      <div className="text-sm text-muted">Shape: <span className="text-ink">{s.shape}</span></div>
      <Plot height={220} filename={`${column}_histogram`} data={[{ type: 'bar', x: d.hist.centers, y: d.hist.counts, marker: { color: p.accent, line: { color: p.surface, width: 0.5 } }, hovertemplate: '%{x:.4g}<br>%{y:,} rows<extra></extra>' }]}
        layout={{ bargap: 0.02, margin: { l: 50, r: 10, t: 6, b: 36 }, xaxis: { title: { text: column } }, yaxis: { title: { text: 'Rows' } },
          shapes: [{ type: 'line', x0: s.median, x1: s.median, yref: 'paper', y0: 0, y1: 1, line: { color: p.ink, width: 1.2, dash: 'dot' } }], annotations: [{ x: s.median, y: 1, yref: 'paper', text: 'median', showarrow: false, yanchor: 'bottom', font: { size: 10, color: p.muted } }] }} />
    </div>
  )
}

function CategoricalDetail({ column }: { column: string }) {
  const p = usePalette()
  const { openRecords } = useApp()
  const q = useScoped('categorical', { column, top_n: 12, sort: 'frequency' })
  if (q.isLoading) return <Spinner />
  if (q.error) return <ErrorNote error={q.error} />
  const d = q.data
  return (
    <div className="space-y-4">
      <KV rows={[['Count', int(d.count)], ['Categories', int(d.n_unique)], ['Top share', pct(100 * d.top_share)], ['Balance (entropy)', num(d.entropy_norm, 2)], ['Rare (<1%)', int(d.rare_categories)], ['Singletons', int(d.singletons)]]} />
      <Plot height={Math.max(160, 24 * d.top.length + 50)} filename={`${column}_frequencies`}
        data={[{ type: 'bar', orientation: 'h', y: d.top.map((t: any) => t.value).reverse(), x: d.top.map((t: any) => t.pct).reverse(), customdata: d.top.map((t: any) => t.count).reverse(), marker: { color: p.accent },
          hovertemplate: '%{y}<br>%{x:.1f}% · %{customdata:,} rows<extra></extra>' }]}
        layout={{ margin: { l: 110, r: 10, t: 6, b: 36 }, xaxis: { title: { text: '% of rows' } }, yaxis: { automargin: true } }}
        onClick={(e: any) => { const v = e.points?.[0]?.y; if (v !== undefined) openRecords({ title: `${column} = ${v}`, where: [{ column, op: 'in', values: [String(v)] }] }) }} />
    </div>
  )
}

export default function Variables() {
  const b = useBundle()
  const { params, go } = useApp()
  const vars: any[] = b.variables
  const [sel, setSel] = useState<string>(params.column && vars.some((v) => v.name === params.column) ? params.column : vars[0]?.name)
  const [query, setQuery] = useState('')
  const [role, setRole] = useState('')
  useEffect(() => { if (params.column && vars.some((v) => v.name === params.column)) setSel(params.column) }, [params.column, vars])
  const roles = useMemo(() => [...new Set(vars.map((v) => v.role))], [vars])
  const rows = vars.filter((v) => (!query || v.name.toLowerCase().includes(query.toLowerCase())) && (!role || v.role === role))
  const v = vars.find((x) => x.name === sel)
  const issues = b.quality.issues.filter((i: any) => i.columns.includes(sel))
  const isNum = v && ['numeric_continuous', 'numeric_discrete'].includes(v.role)
  const isCat = v && ['categorical', 'boolean', 'binary', 'high_cardinality'].includes(v.role)

  return (
    <div className="space-y-5">
      <PageHeader title="Variables" description="Every column with its inferred type and summary statistics. Select a row to inspect it in depth." />
      <div className="grid gap-5 xl:grid-cols-[minmax(0,1.5fr)_minmax(360px,1fr)]">
        <Panel title={`${rows.length} variable${rows.length === 1 ? '' : 's'}`} bodyClass="p-0"
          actions={<><input className="input w-44" placeholder="Search columns" aria-label="Search columns" value={query} onChange={(e) => setQuery(e.target.value)} />
            <Select value={role} onChange={setRole} placeholder="All types" options={roles.map((r) => ({ value: r as string, label: roleLabel(r as string) }))} /></>}>
          <DataTable maxHeight={680} rows={rows} rowKey={(r) => r.name} onRowClick={(r) => setSel(r.name)} dense cols={[
            { key: 'name', header: 'Name', render: (r) => <span className={clsx('font-medium', r.name === sel && 'text-accent')}>{r.name}</span> },
            { key: 'role', header: 'Type', render: (r) => <>{roleLabel(r.role)}{r.semantic && <span className="ml-1 text-xs text-muted">({r.semantic})</span>}</>, value: (r) => r.role },
            { key: 'n_unique', header: 'Unique', align: 'right', render: (r) => int(r.n_unique) },
            { key: 'missing_pct', header: 'Missing', align: 'right', render: (r) => <span className={clsx(r.missing_pct >= 20 && 'font-medium text-sev-high')}>{pct(r.missing_pct)}</span> },
            { key: 'min', header: 'Min', align: 'right', render: (r) => (typeof r.min === 'number' ? num(r.min) : r.min ? String(r.min).slice(0, 10) : '') },
            { key: 'max', header: 'Max', align: 'right', render: (r) => (typeof r.max === 'number' ? num(r.max) : r.max ? String(r.max).slice(0, 10) : '') },
            { key: 'mean', header: 'Mean', align: 'right', render: (r) => (r.mean != null ? num(r.mean) : '') },
            { key: 'median', header: 'Median', align: 'right', render: (r) => (r.median != null ? num(r.median) : '') },
            { key: 'std', header: 'Std', align: 'right', render: (r) => (r.std != null ? num(r.std) : '') },
            { key: 'skew', header: <span className="inline-flex items-center gap-1">Skew<Info k="skewness" /></span>, align: 'right', render: (r) => (r.skew != null ? num(r.skew, 2) : '') },
            { key: 'kurtosis', header: <span className="inline-flex items-center gap-1">Kurt.<Info k="kurtosis" /></span>, align: 'right', render: (r) => (r.kurtosis != null ? num(r.kurtosis, 2) : '') },
            { key: 'cardinality', header: 'Cardinality' },
            { key: 'examples', header: 'Examples', sortable: false, render: (r) => <span className="block max-w-[200px] truncate text-muted">{(r.examples ?? []).slice(0, 3).join(', ')}</span> },
          ]} />
        </Panel>

        <div className="space-y-5">
          {!v ? <Empty title="Select a variable" /> : (
            <Panel title={v.name} actions={<span className="text-xs text-muted">{roleLabel(v.role)}{v.semantic ? ` · ${v.semantic}` : ''}</span>} bodyClass="space-y-4">
              <KV rows={[['Distinct values', int(v.n_unique)], ['Missing', `${pct(v.missing_pct)} (${int(v.missing)})`], ['Cardinality', v.cardinality]]} />
              {v.notes?.map((n: string, i: number) => <Notice key={i}>{n}</Notice>)}
              {v.target_hint && <Notice>{v.target_hint}</Notice>}
              {isNum && <NumericDetail column={v.name} />}
              {isCat && <CategoricalDetail column={v.name} />}
              {v.role === 'datetime' && <KV rows={[['Earliest', String(v.min).slice(0, 19)], ['Latest', String(v.max).slice(0, 19)]]} />}
              {['id', 'text', 'constant', 'empty'].includes(v.role) && (
                <p className="text-sm text-muted">{v.role === 'id' ? 'Identifier columns are excluded from statistics because their numeric or text values carry no quantitative meaning.' : v.role === 'text' ? 'Free-text columns are profiled but not analysed statistically.' : 'This column has no variation to analyse.'}</p>
              )}
              <div><div className="label mb-1">Example values</div><div className="flex flex-wrap gap-1.5">{(v.examples ?? []).map((e: any, i: number) => <span key={i} className="rounded border border-line bg-sunken px-1.5 py-0.5 text-xs">{String(e)}</span>)}</div></div>
              {issues.length > 0 && (
                <div className="border-t border-line pt-3"><div className="label mb-1.5">Issues for this column</div>
                  <ul className="space-y-1 text-sm">{issues.map((i: any) => <li key={i.id}>{i.title}</li>)}</ul>
                  <button className="btn mt-2" onClick={() => go('quality')}>Open data quality</button></div>
              )}
              {isNum && <div className="flex gap-2 border-t border-line pt-3"><button className="btn" onClick={() => go('distributions', { column: v.name })}>Explore distribution</button><button className="btn" onClick={() => go('outliers', { column: v.name })}>Outliers</button></div>}
              {isCat && <div className="border-t border-line pt-3"><button className="btn" onClick={() => go('categorical', { column: v.name })}>Explore categories</button></div>}
            </Panel>
          )}
          {v && <Explain found={<>Treated as <strong>{roleLabel(v.role).toLowerCase()}</strong> because {v.notes?.[0]?.toLowerCase() ?? 'of its values and name'}.</>} matters="The inferred type decides which analyses apply: identifiers are never correlated, categories are never averaged." next="If the type looks wrong, check how the column is encoded in the file." />}
        </div>
      </div>
      <PageExplanation page="variables" />
    </div>
  )
}
