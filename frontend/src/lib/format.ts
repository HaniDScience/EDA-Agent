export function num(v: number | null | undefined, digits = 3): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '–'
  if (!Number.isFinite(v)) return v > 0 ? '∞' : '−∞'
  const a = Math.abs(v)
  if (a === 0) return '0'
  if (a >= 1e9) return (v / 1e9).toPrecision(3) + 'B'
  if (a >= 1e6) return (v / 1e6).toPrecision(3) + 'M'
  if (a >= 1e4) return Math.round(v).toLocaleString('en-US')
  if (a >= 100) return v.toLocaleString('en-US', { maximumFractionDigits: 1 })
  if (a < 0.001) return v.toExponential(1)
  return Number(v.toPrecision(digits)).toString()
}

export const int = (v: number | null | undefined): string => (v === null || v === undefined ? '–' : Math.round(v).toLocaleString('en-US'))
export const pct = (v: number | null | undefined, d = 1): string => (v === null || v === undefined ? '–' : `${v.toFixed(d)}%`)
/** Binary units, matching the server's quotas (a 500 MB quota is 500 x 1024 x 1024 bytes and must read as 500 MB). */
export const bytes = (b: number): string => (b >= 1024 ** 3 ? `${(b / 1024 ** 3).toFixed(1)} GB` : b >= 1024 ** 2 ? `${(b / 1024 ** 2).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`)

export function pValue(p: number | null | undefined): string {
  if (p === null || p === undefined) return '–'
  if (p < 0.001) return '< 0.001'
  return p < 0.1 ? p.toFixed(3) : p.toFixed(2)
}

export const roleLabel = (r: string): string =>
  ({
    id: 'Identifier', numeric_continuous: 'Continuous', numeric_discrete: 'Discrete', categorical: 'Categorical', high_cardinality: 'High cardinality',
    boolean: 'Boolean', binary: 'Binary', datetime: 'Datetime', text: 'Free text', constant: 'Constant', empty: 'Empty',
  })[r] ?? r

export const SEVERITIES = ['Critical', 'High', 'Medium', 'Low', 'Informational'] as const
export type Severity = (typeof SEVERITIES)[number]
export const sevRank = (s: string): number => SEVERITIES.length - SEVERITIES.indexOf(s as Severity)

export function download(name: string, text: string, type = 'text/plain') {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1500)
}

export function toCsv(rows: Record<string, unknown>[], cols?: string[]): string {
  if (!rows.length) return ''
  const c = cols ?? Object.keys(rows[0])
  const esc = (v: unknown) => {
    const s = v === null || v === undefined ? '' : String(v)
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  return [c.join(','), ...rows.map((r) => c.map((k) => esc(r[k])).join(','))].join('\n')
}
