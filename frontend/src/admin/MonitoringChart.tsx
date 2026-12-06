import clsx from 'clsx'
import { useState } from 'react'

export type Tone = 'accent' | 'medium' | 'high'
export interface ChartSeries { key: string; label: string; tone: Tone; fmt?: (v: number) => string }
// literal class names on purpose: Tailwind only generates classes it can find as whole strings in the source
const TONE: Record<Tone, { stroke: string; fill: string; swatch: string }> = {
  accent: { stroke: 'stroke-accent', fill: 'fill-accent', swatch: 'bg-accent' },
  medium: { stroke: 'stroke-sev-medium', fill: 'fill-sev-medium', swatch: 'bg-sev-medium' },
  high: { stroke: 'stroke-sev-high', fill: 'fill-sev-high', swatch: 'bg-sev-high' },
}
export interface Pt { t: number; [k: string]: number | null }

const W = 600, H = 130

/**
 * A small dependency-free time chart. `bars` stack the series; `lines` draw each one. Points with no value (null) are gaps, never zeros:
 * a missing reading is not drawn as if it were 0. Hover, touch or the arrow keys read an exact point out in the caption.
 */
export default function MonitoringChart({ id, title, scope, points, series, kind, unit = '', fmtX, fmtY, empty, note }: {
  id: string; title: string; scope: 'instance' | 'platform'; points: Pt[]; series: ChartSeries[]; kind: 'bars' | 'lines'
  unit?: string; fmtX: (t: number) => string; fmtY?: (v: number) => string; empty: string; note?: string
}) {
  const [hover, setHover] = useState<number | null>(null)
  const fy = fmtY ?? ((v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(1)))
  const vals = (p: Pt) => series.map((s) => p[s.key] as number | null)
  const stackTop = (p: Pt) => vals(p).reduce<number>((a, v) => a + (v ?? 0), 0)
  const any = points.some((p) => vals(p).some((v) => v !== null && v !== undefined))
  const max = Math.max(1e-9, ...points.map((p) => (kind === 'bars' ? stackTop(p) : Math.max(0, ...vals(p).map((v) => v ?? 0)))))
  const top = kind === 'bars' && max < 1 ? 1 : max
  const n = points.length
  const x = (i: number) => (n > 1 ? (i / (n - 1)) * W : W / 2)
  const y = (v: number) => H - (v / top) * (H - 6) - 1
  const bw = Math.min(18, Math.max(1.5, (W / Math.max(n, 1)) * 0.7))
  const at = hover ?? n - 1
  const cur = points[at]
  const move = (e: React.PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    setHover(Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left) / Math.max(r.width, 1)) * (n - 1)))))
  }
  const readout = cur ? `${fmtX(cur.t)} · ${series.map((s) => `${s.label} ${cur[s.key] === null || cur[s.key] === undefined ? 'no data' : (s.fmt ?? fy)(cur[s.key] as number)}${unit}`).join(' · ')}` : ''
  return (
    <figure className="min-w-0 rounded-md border border-line bg-surface px-4 py-3" data-testid={`chart-${id}`} data-scope={scope}>
      <figcaption className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <span className="text-sm font-semibold">{title}</span>
        <span className="flex flex-wrap gap-x-3 text-2xs text-muted" aria-hidden>{series.map((s) => <span key={s.key} className="inline-flex items-center gap-1"><i className={clsx('inline-block h-2 w-2 rounded-sm', TONE[s.tone].swatch)} />{s.label}</span>)}</span>
      </figcaption>
      {!any ? <p className="mt-3 text-sm text-muted" data-testid={`chart-${id}-empty`}>{empty}</p> : (
        <>
          <div className="mt-2 text-2xs text-faint" aria-hidden>top of scale {fy(top)}{unit}</div>
          <div className="relative mt-0.5" tabIndex={0} role="img" aria-label={`${title}. ${readout}`} onPointerMove={move} onPointerLeave={() => setHover(null)} onFocus={() => setHover(n - 1)} onBlur={() => setHover(null)}
            onKeyDown={(e) => { if (e.key === 'ArrowLeft') setHover(Math.max(0, at - 1)); if (e.key === 'ArrowRight') setHover(Math.min(n - 1, at + 1)) }}>
            <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-28 w-full touch-pan-y">
              {[0.5, 1].map((f) => <line key={f} x1="0" x2={W} y1={y(top * f)} y2={y(top * f)} className="stroke-[rgb(var(--line))]" strokeDasharray="3 4" vectorEffect="non-scaling-stroke" />)}
              {kind === 'bars'
                ? points.map((p, i) => {
                    let acc = 0
                    return series.map((s) => {
                      const v = (p[s.key] as number | null) ?? 0
                      const el = v > 0 ? <rect key={`${i}-${s.key}`} x={x(i) - bw / 2} width={bw} y={y(acc + v)} height={Math.max(0.5, y(acc) - y(acc + v))} className={TONE[s.tone].fill} /> : null
                      acc += v
                      return el
                    })
                  })
                : series.map((s) => {
                    // a gap (null) breaks the line instead of being drawn as zero
                    let d = '', pen = false, dots = ''
                    const has = (i: number) => i >= 0 && i < n && points[i][s.key] !== null && points[i][s.key] !== undefined
                    points.forEach((p, i) => {
                      if (!has(i)) { pen = false; return }
                      const v = p[s.key] as number
                      d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`; pen = true
                      if (!has(i - 1) && !has(i + 1)) dots += `M${x(i).toFixed(1)},${y(v).toFixed(1)}h0.01` // a lone reading has no line to draw, so it is shown as a dot
                    })
                    return <g key={s.key}><path d={d} fill="none" strokeWidth="2" className={TONE[s.tone].stroke} vectorEffect="non-scaling-stroke" />{dots && <path d={dots} fill="none" strokeWidth="6" strokeLinecap="round" className={TONE[s.tone].stroke} vectorEffect="non-scaling-stroke" />}</g>
                  })}
              <line x1="0" x2={W} y1={H - 0.5} y2={H - 0.5} className="stroke-[rgb(var(--line-strong))]" vectorEffect="non-scaling-stroke" />
              {hover !== null && <line x1={x(hover)} x2={x(hover)} y1="0" y2={H} className="stroke-[rgb(var(--ink))]" opacity="0.35" vectorEffect="non-scaling-stroke" />}
            </svg>
          </div>
          <div className="mt-1 flex justify-between text-2xs text-faint"><span>{fmtX(points[0].t)}</span><span>{fmtX(points[n - 1].t)}</span></div>
          <p className="mt-1 min-h-[1.25rem] text-xs tabular-nums text-muted" data-testid={`chart-${id}-readout`} aria-live="off">{readout}</p>
        </>
      )}
      {note && <p className="mt-1 text-2xs text-faint">{note}</p>}
    </figure>
  )
}
