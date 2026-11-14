import clsx from 'clsx'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { useMemo, useState } from 'react'
import Plot, { usePalette } from '@/charts/Plot'
import { useBundle } from '@/lib/hooks'
import { useApp } from '@/lib/state'
import { int, pct, SEVERITIES, sevRank } from '@/lib/format'
import { DataTable, Empty, Explain, Info, PageHeader, Panel, Segmented, Severity, StatStrip } from '@/components/ui'
import PageExplanation from '@/components/PageExplanation'

export default function Quality() {
  const b = useBundle()
  const p = usePalette()
  const { openRecords, go } = useApp()
  const q = b.quality
  const s = q.summary
  const [sevFilter, setSevFilter] = useState<string>('all')
  const [open, setOpen] = useState<string | null>(q.issues[0]?.id ?? null)
  const miss = q.missing_by_column.filter((m: any) => m.missing > 0).slice(0, 25)
  const issues = useMemo(() => q.issues.filter((i: any) => sevFilter === 'all' || i.severity === sevFilter).sort((a: any, c: any) => sevRank(c.severity) - sevRank(a.severity)), [q.issues, sevFilter])
  const mx = q.missing_matrix

  return (
    <div className="space-y-5">
      <PageHeader title="Data Quality" description="Problems are reported with their evidence. Nothing in your data has been changed." />
      <StatStrip items={[
        { label: 'Issues found', value: s.n_issues, sub: SEVERITIES.filter((k) => s.issue_counts[k]).map((k) => `${s.issue_counts[k]} ${k.toLowerCase()}`).join(' · ') || 'none' },
        { label: 'Missing cells', value: pct(s.missing_pct), sub: `${int(s.missing_cells)} of ${int(s.total_cells)}`, tone: s.missing_pct >= 20 ? 'bad' : s.missing_pct >= 5 ? 'warn' : undefined },
        { label: 'Columns with gaps', value: `${s.columns_with_missing} / ${s.columns}` },
        { label: 'Complete rows', value: pct(s.complete_rows_pct) },
        { label: 'Duplicate rows', value: int(s.duplicate_rows), sub: pct(s.duplicate_pct), tone: s.duplicate_pct >= 5 ? 'warn' : undefined },
      ]} />

      <div className="grid gap-5 xl:grid-cols-2">
        <Panel title="Missing values by column" info="missingness" note="Click a bar to see the rows where that column is empty.">
          {miss.length === 0 ? <Empty title="No missing values">Every column is fully populated.</Empty> : (
            <Plot height={Math.max(180, 26 * miss.length + 50)} filename="missing_by_column"
              data={[{ type: 'bar', orientation: 'h', y: miss.map((m: any) => m.column).reverse(), x: miss.map((m: any) => m.missing_pct).reverse(), customdata: miss.map((m: any) => m.missing).reverse(),
                marker: { color: miss.map((m: any) => (m.missing_pct >= 50 ? p.flag : m.missing_pct >= 20 ? p.amber : p.accent)).reverse() },
                hovertemplate: '%{y}<br>%{x:.1f}% missing (%{customdata:,} rows)<extra></extra>' }]}
              layout={{ margin: { l: 120, r: 16, t: 6, b: 40 }, xaxis: { title: { text: 'Missing (%)' }, range: [0, Math.min(100, Math.max(...miss.map((m: any) => m.missing_pct)) * 1.15 + 1)] }, yaxis: { automargin: true } }}
              onClick={(e: any) => { const c = e.points?.[0]?.y; if (c) openRecords({ title: `Rows where ${c} is missing`, where: [{ column: c, op: 'is_null' }] }) }} />
          )}
        </Panel>

        <Panel title="Where the gaps are in the file" note="Rows are grouped into position bins from top to bottom of the file. Dark cells are bins with many missing values; long vertical bands suggest outages or appended data.">
          {!mx ? <Empty title="Nothing to map">No column has missing values.</Empty> : (
            <Plot height={Math.max(200, 22 * mx.columns.length + 70)} filename="missingness_matrix"
              data={[{ type: 'heatmap', z: mx.z, x: mx.bins.map((b: any) => b.start), y: mx.columns, colorscale: [[0, p.line], [1, p.flag]], zmin: 0, zmax: 1, xgap: 0, ygap: 1, showscale: true,
                colorbar: { thickness: 8, len: 0.8, tickformat: '.0%', tickfont: { size: 10, color: p.muted }, outlinewidth: 0 }, hovertemplate: '%{y}<br>rows from %{x:,}<br>%{z:.0%} missing<extra></extra>' }]}
              layout={{ margin: { l: 120, r: 8, t: 6, b: 40 }, xaxis: { title: { text: 'Row position in file' } }, yaxis: { autorange: 'reversed', automargin: true } }} />
          )}
          {q.nullity_pairs.length > 0 && (
            <div className="mt-3 border-t border-line pt-3 text-sm"><div className="label mb-1 flex items-center gap-1">Missing together <Info k="nullity_correlation" /></div>
              <ul className="space-y-0.5">{q.nullity_pairs.slice(0, 4).map((n: any) => <li key={n.a + n.b}>{n.a} and {n.b} <span className="text-muted">· r = {n.corr}</span></li>)}</ul></div>
          )}
        </Panel>
      </div>

      <Panel title="Duplicates" info="duplicates" bodyClass="space-y-3">
        {q.duplicates.duplicate_rows === 0 ? <p className="text-sm text-muted">No exact duplicate rows were found.</p> : (
          <>
            <p className="text-sm">{int(q.duplicates.duplicate_rows)} rows ({pct(q.duplicates.duplicate_pct)}) repeat an earlier row exactly, in {int(q.duplicates.n_groups)} duplicate group(s). The largest group has {int(q.duplicates.max_group_size)} identical rows.</p>
            <DataTable maxHeight={260} dense rows={q.duplicates.groups} cols={[
              { key: 'count', header: 'Copies', align: 'right' },
              { key: 'values', header: 'Values (first columns)', sortable: false, render: (r: any) => <span className="text-muted">{Object.entries(r.values).map(([k, v]) => `${k}: ${v}`).join(' · ')}</span> },
            ]} />
          </>
        )}
      </Panel>

      <Panel title="Issues" actions={<Segmented label="Filter by severity" value={sevFilter as any} onChange={setSevFilter as any} options={[{ value: 'all', label: 'All' }, ...SEVERITIES.filter((k) => s.issue_counts[k]).map((k) => ({ value: k, label: k }))] as any} />} bodyClass="p-0">
        {issues.length === 0 ? <div className="p-4"><Empty title="No issues at this level" /></div> : (
          <ul>
            {issues.map((i: any) => {
              const isOpen = open === i.id
              return (
                <li key={i.id} className="border-b border-line last:border-b-0">
                  <button className="flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-sunken" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : i.id)}>
                    {isOpen ? <ChevronDown size={15} className="mt-1 shrink-0 text-faint" /> : <ChevronRight size={15} className="mt-1 shrink-0 text-faint" />}
                    <span className="w-24 shrink-0"><Severity level={i.severity} /></span>
                    <span className="min-w-0 flex-1"><span className="text-sm font-medium">{i.title}</span>{i.columns.length > 0 && <span className="ml-2 text-xs text-muted">{i.columns.slice(0, 3).join(', ')}</span>}</span>
                  </button>
                  {isOpen && (
                    <div className="space-y-3 border-t border-line bg-sunken/50 px-4 py-4 pl-[3.2rem]">
                      <Explain found={i.what} matters={i.why} causes={i.causes} next={i.investigate} />
                      <div className="flex flex-wrap items-center gap-2">
                        {i.type === 'missing' && <button className="btn" onClick={() => openRecords({ title: `Rows where ${i.columns[0]} is missing`, where: [{ column: i.columns[0], op: 'is_null' }] })}>Show affected rows</button>}
                        {i.columns[0] && <button className="btn" onClick={() => go('variables', { column: i.columns[0] })}>Inspect {i.columns[0]}</button>}
                        {i.method && <span className="flex items-center gap-1 text-xs text-muted">Method <Info k={i.method} /></span>}
                      </div>
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </Panel>

      {q.problem_columns.length > 0 && (
        <Panel title="Problematic columns" bodyClass="p-0" note="Columns ranked by their most severe issue.">
          <DataTable maxHeight={300} rows={q.problem_columns} defaultSort={{ key: 'worst', dir: 'desc' }} onRowClick={(r: any) => go('variables', { column: r.column })} cols={[
            { key: 'column', header: 'Column' },
            { key: 'worst', header: 'Worst severity', render: (r: any) => <Severity level={r.worst} />, value: (r: any) => sevRank(r.worst) },
            { key: 'issues', header: 'Issues', align: 'right' },
            { key: 'types', header: 'Types', sortable: false, render: (r: any) => <span className="text-muted">{[...new Set(r.types)].map((t: any) => String(t).replace(/_/g, ' ')).join(', ')}</span> },
          ]} />
        </Panel>
      )}
      <span className={clsx('hidden')} />
      <PageExplanation page="quality" />
    </div>
  )
}
