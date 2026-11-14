import Plotly from 'plotly.js-cartesian-dist-min'
import createPlotlyComponent from 'react-plotly.js/factory'
import { useEffect, useMemo, useState } from 'react'
import { useApp } from '@/lib/state'

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const PlotlyPlot = createPlotlyComponent(Plotly as any) as any

export interface Palette {
  ink: string; muted: string; faint: string; line: string; surface: string; accent: string; accentSoft: string; flag: string; amber: string; series: string[]
}

export function usePalette(): Palette {
  const { theme } = useApp()
  return useMemo(() => {
    const css = getComputedStyle(document.documentElement)
    const c = (n: string) => `rgb(${css.getPropertyValue(`--${n}`).trim().split(' ').join(',')})`
    const dark = theme === 'dark'
    return {
      ink: c('ink'), muted: c('muted'), faint: c('faint'), line: c('line'), surface: c('surface'), accent: c('accent'), accentSoft: c('accent-soft'),
      flag: c('flag'), amber: c('amber'),
      // categorical series: validated for separation in both themes, accent first
      series: dark
        ? ['#46b8ac', '#e2a33e', '#7aa0cd', '#f0704c', '#b393d6', '#8fc36b', '#d9799d', '#9aa3b2']
        : ['#0f6e68', '#b07514', '#4d6a8f', '#c5421e', '#7b5aa6', '#5f8f3a', '#b04a73', '#6b7385'],
    }
  }, [theme])
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any

export function baseLayout(p: Palette, extra: Any = {}): Any {
  const axis = { gridcolor: p.line, zerolinecolor: p.line, linecolor: p.line, tickcolor: p.line, tickfont: { color: p.muted, size: 11 }, title: { font: { color: p.muted, size: 11.5 }, standoff: 8 }, automargin: true }
  return {
    paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: 'rgba(0,0,0,0)', font: { family: 'IBM Plex Sans, system-ui, sans-serif', color: p.ink, size: 12 },
    margin: { l: 52, r: 16, t: 14, b: 44 }, xaxis: { ...axis }, yaxis: { ...axis }, hoverlabel: { bgcolor: p.surface, bordercolor: p.line, font: { color: p.ink, size: 12 } },
    legend: { font: { color: p.muted, size: 11 }, orientation: 'h', y: 1.1, x: 0 }, dragmode: 'zoom', ...extra,
  }
}

/** Live match of a media query (phones: narrow; touch: coarse pointer). */
export function useMedia(query: string): boolean {
  const get = () => (typeof window !== 'undefined' && window.matchMedia ? window.matchMedia(query).matches : false)
  const [m, setM] = useState(get)
  useEffect(() => {
    if (!window.matchMedia) return
    const mq = window.matchMedia(query)
    const h = () => setM(mq.matches)
    h()
    mq.addEventListener?.('change', h)
    return () => mq.removeEventListener?.('change', h)
  }, [query])
  return m
}

interface Props {
  data: Any[]
  layout?: Any
  height?: number
  onClick?: (e: Any) => void
  onSelected?: (e: Any) => void
  filename?: string
  className?: string
}

/** Thin themed wrapper: zoom/pan/hover/select/reset/download come from the Plotly modebar. */
export default function Plot({ data, layout, height = 320, onClick, onSelected, filename = 'chart', className }: Props) {
  const p = usePalette()
  const narrow = useMedia('(max-width: 639px)')
  const touch = useMedia('(pointer: coarse)')
  const lay = useMemo(() => {
    const base = baseLayout(p)
    const out = { ...base, ...layout, xaxis: { ...base.xaxis, ...layout?.xaxis }, yaxis: { ...base.yaxis, ...layout?.yaxis }, height, autosize: true }
    if (narrow) {
      // phones: smaller margins and tick text; axis titles/legends still fit because automargin is on
      const m = out.margin ?? base.margin
      out.margin = { ...m, l: Math.min(m.l ?? 52, 40), r: Math.min(m.r ?? 16, 10) }
      out.xaxis = { ...out.xaxis, tickfont: { ...out.xaxis.tickfont, size: 10 }, nticks: out.xaxis.nticks ?? 5 }
      out.yaxis = { ...out.yaxis, tickfont: { ...out.yaxis.tickfont, size: 10 } }
    }
    // a finger dragging on a chart must scroll the page, not draw a zoom box; taps/clicks and hover still work
    if (touch) out.dragmode = false
    return out
  }, [p, layout, height, narrow, touch])
  return (
    <PlotlyPlot
      data={data}
      layout={lay}
      config={{ displaylogo: false, responsive: true, displayModeBar: touch ? false : 'hover', doubleClick: touch ? false : 'reset+autosize', scrollZoom: false, modeBarButtonsToRemove: ['sendDataToCloud', 'toggleSpikelines', 'autoScale2d'], toImageButtonOptions: { format: 'png', filename, scale: 2 } }}
      useResizeHandler
      style={{ width: '100%', height }}
      className={className}
      onClick={onClick}
      onSelected={onSelected}
    />
  )
}
