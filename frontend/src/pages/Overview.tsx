import clsx from 'clsx'
import { ArrowRight } from 'lucide-react'
import { useBundle } from '@/lib/hooks'
import { useApp } from '@/lib/state'
import { bytes, int, num, pct, roleLabel } from '@/lib/format'
import { DataTable, Info, Notice, PageHeader, Panel, Severity, StatStrip } from '@/components/ui'
import PageExplanation from '@/components/PageExplanation'

const KIND_COLORS = ['#0f6e68', '#4d6a8f', '#b07514', '#7b5aa6', '#6b7385', '#c5421e']

export default function Overview() {
  const b = useBundle()
  const { go, openRecords } = useApp()
  const ov = b.overview
  const k = ov.kinds
  const comp = [
    ['Numeric', k.numeric], ['Categorical', k.categorical], ['Datetime', k.datetime], ['Identifier-like', k.id], ['Free text', k.text], ['Constant / empty', k.constant],
  ].filter(([, v]) => (v as number) > 0) as [string, number][]
  const uniq = [...b.variables].filter((v: any) => v.role !== 'constant' && v.role !== 'empty').sort((a: any, c: any) => c.unique_ratio - a.unique_ratio)
  const plan = b.plan
  const sev = ov.issue_counts
  const topIns = b.insights.slice(0, 4)
  return (
    <div className="space-y-5">
      <PageHeader title="Overview" description="What is in the file, how complete it is, and what the planner decided to analyse." />

      {ov.load?.warnings?.map((w: string, i: number) => <Notice key={i} tone="warn">{w}</Notice>)}

      <StatStrip items={[
        { label: 'Rows', value: int(ov.rows), sub: ov.filtered ? `of ${int(ov.total_rows)} (filtered)` : undefined },
        { label: 'Columns', value: ov.columns },
        { label: 'Memory', value: bytes(ov.memory_bytes) },
        { label: 'Missing cells', value: int(ov.missing_cells), sub: `${pct(ov.missing_pct)} of all cells`, tone: ov.missing_pct >= 20 ? 'bad' : ov.missing_pct >= 5 ? 'warn' : undefined },
        { label: 'Duplicate rows', value: int(ov.duplicate_rows), sub: `${pct(ov.duplicate_pct)} of rows`, tone: ov.duplicate_pct >= 5 ? 'warn' : undefined },
        { label: 'Complete rows', value: pct(ov.complete_rows_pct) },
      ]} />

      <Panel title="Dataset summary" bodyClass="space-y-3">
        <p className="serif max-w-[68ch] text-[17px] leading-[1.65]">{ov.summary}</p>
        <p className="text-xs text-muted">Written from computed statistics; every figure here also appears in the tables below.</p>
      </Panel>

      <div className="grid gap-5 lg:grid-cols-[1.1fr_1fr]">
        <Panel title="Column types" info="dtype_inference">
          <div className="flex h-3 overflow-hidden rounded-sm" role="img" aria-label={comp.map(([l, v]) => `${l}: ${v}`).join(', ')}>
            {comp.map(([l, v], i) => <div key={l} style={{ width: `${(100 * v) / ov.columns}%`, background: KIND_COLORS[i % KIND_COLORS.length] }} title={`${l}: ${v}`} />)}
          </div>
          <ul className="mt-3 grid grid-cols-2 gap-x-6 gap-y-1.5 text-sm sm:grid-cols-3">
            {comp.map(([l, v], i) => (
              <li key={l} className="flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: KIND_COLORS[i % KIND_COLORS.length] }} /><span className="text-muted">{l}</span><span className="ml-auto font-medium">{v}</span></li>
            ))}
          </ul>
          {ov.id_columns.length > 0 && (
            <div className="mt-4 border-t border-line pt-3 text-sm">
              <div className="label mb-1 flex items-center gap-1">Potential ID columns <Info k="id_detection" /></div>
              <div className="flex flex-wrap gap-1.5">{ov.id_columns.map((c: string) => <span key={c} className="rounded border border-line bg-sunken px-1.5 py-0.5 text-xs">{c}</span>)}</div>
              <p className="mt-1.5 text-xs text-muted">Excluded from numeric statistics, correlations and outlier detection.</p>
            </div>
          )}
          {ov.target_candidates.length > 0 && (
            <div className="mt-4 border-t border-line pt-3 text-sm">
              <div className="label mb-1">Possible target variables</div>
              <ul className="space-y-1">{ov.target_candidates.map((t: any) => <li key={t.column}><strong className="font-medium">{t.column}</strong> <span className="text-muted">({roleLabel(t.role).toLowerCase()}) · {t.reason.replace('Possible target: ', '')}</span></li>)}</ul>
            </div>
          )}
        </Panel>

        <Panel title="Data quality at a glance" actions={<button className="btn btn-quiet" onClick={() => go('quality')}>Open data quality <ArrowRight size={14} /></button>}>
          <ul className="space-y-2">
            {(['Critical', 'High', 'Medium', 'Low', 'Informational'] as const).map((s) => (
              <li key={s} className="flex items-center gap-3 text-sm"><span className="w-28"><Severity level={s} /></span>
                <div className="h-1.5 flex-1 rounded-full bg-sunken"><div className={clsx('h-full rounded-full', s === 'Critical' ? 'bg-sev-critical' : s === 'High' ? 'bg-sev-high' : s === 'Medium' ? 'bg-sev-medium' : s === 'Low' ? 'bg-sev-low' : 'bg-sev-info')} style={{ width: `${Math.min(100, (sev[s] ?? 0) * 12)}%` }} /></div>
                <span className="w-6 text-right font-medium">{sev[s] ?? 0}</span></li>
            ))}
          </ul>
          {ov.top_missing.length > 0 && (
            <div className="mt-4 border-t border-line pt-3">
              <div className="label mb-1.5">Most missing</div>
              <ul className="space-y-1 text-sm">{ov.top_missing.map((m: any) => (
                <li key={m.column} className="flex items-center justify-between"><button className="hover:text-accent hover:underline" onClick={() => openRecords({ title: `Rows where ${m.column} is missing`, where: [{ column: m.column, op: 'is_null' }] })}>{m.column}</button><span className="text-muted">{int(m.missing)} · {pct(m.missing_pct)}</span></li>
              ))}</ul>
            </div>
          )}
        </Panel>
      </div>

      <Panel title="Unique values and cardinality" info="cardinality" bodyClass="p-0" note="Sorted by uniqueness. Columns where almost every value is distinct are usually identifiers or free text, not categories.">
        <DataTable maxHeight={360} rows={uniq} defaultSort={{ key: 'unique_ratio', dir: 'desc' }} cols={[
          { key: 'name', header: 'Column' }, { key: 'role', header: 'Role', render: (r: any) => roleLabel(r.role), value: (r: any) => r.role },
          { key: 'n_unique', header: 'Distinct', align: 'right', render: (r: any) => int(r.n_unique) },
          { key: 'unique_ratio', header: 'Distinct share', align: 'right', render: (r: any) => pct(100 * r.unique_ratio) },
          { key: 'cardinality', header: 'Cardinality', render: (r: any) => <span className={clsx(['high', 'unique'].includes(r.cardinality) && 'font-medium text-sev-medium')}>{r.cardinality}</span> },
          { key: 'missing_pct', header: 'Missing', align: 'right', render: (r: any) => pct(r.missing_pct) },
        ]} />
      </Panel>

      <div className="grid gap-5 lg:grid-cols-2">
        <Panel title="Analysis plan" bodyClass="p-0" note={plan.schema_notes.length ? <ul className="list-disc space-y-0.5 pl-4">{plan.schema_notes.map((n: string, i: number) => <li key={i}>{n}</li>)}</ul> : 'The planner selected tools from the structure of the dataset.'}>
          <ul>
            {plan.steps.map((s: any) => (
              <li key={s.tool} className="flex gap-3 border-b border-line px-4 py-2.5 text-sm last:border-b-0">
                <span className={clsx('mt-1.5 h-2 w-2 shrink-0 rounded-full', s.status === 'done' ? 'bg-accent' : s.status === 'failed' ? 'bg-sev-high' : 'bg-faint')} />
                <div className="min-w-0"><div className="font-medium">{s.label} <span className="font-normal text-muted">· {s.status === 'done' ? `ran in ${s.seconds}s` : s.status}</span></div>
                  <div className="text-xs text-muted">{s.error ?? s.reason}</div></div>
              </li>
            ))}
          </ul>
        </Panel>

        <Panel title="Top findings" actions={<button className="btn btn-quiet" onClick={() => go('insights')}>All insights <ArrowRight size={14} /></button>} bodyClass="p-0">
          <ul>
            {topIns.map((i: any) => (
              <li key={i.id} className="border-b border-line px-4 py-3 last:border-b-0">
                <div className="flex items-center gap-2"><Severity level={i.severity} /><span className="text-sm font-medium">{i.title}</span></div>
                <p className="mt-1 text-sm text-muted">{i.what}</p>
              </li>
            ))}
            {!topIns.length && <li className="px-4 py-6 text-center text-sm text-muted">No notable findings.</li>}
          </ul>
        </Panel>
      </div>
      <p className="text-xs text-faint">File: {ov.load?.filename} · {ov.load?.encoding} · delimiter {JSON.stringify(ov.load?.delimiter)} · mean memory of analysis view {num(ov.memory_bytes / 1e6)} MB</p>
      <PageExplanation page="overview" />
    </div>
  )
}
