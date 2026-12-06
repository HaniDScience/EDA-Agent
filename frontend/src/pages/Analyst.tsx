import { useQuery } from '@tanstack/react-query'
import { Send } from 'lucide-react'
import { FormEvent, useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import { ApiError, J, request } from '@/lib/api'
import { useApp, PageKey } from '@/lib/state'
import { ErrorNote, Notice, PageHeader, Panel, Spinner } from '@/components/ui'
import PageExplanation from '@/components/PageExplanation'

interface Msg { role: 'user' | 'assistant'; content: string; meta?: J }

const PAGE_KEYS: Record<string, PageKey> = { overview: 'overview', quality: 'quality', variables: 'variables', distributions: 'distributions', relationships: 'relationships', correlations: 'correlations', categorical: 'categorical', numerical: 'numerical', outliers: 'outliers', anomalies: 'anomalies', timeseries: 'timeseries', insights: 'insights' }

export default function Analyst() {
  const { dataset, scope, go, bundle, readOnly } = useApp()
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const end = useRef<HTMLDivElement>(null)
  const sug = useQuery<J>({ queryKey: ['suggestions', dataset?.id], queryFn: () => request(`/datasets/${dataset!.id}/assistant/suggestions`), staleTime: Infinity })
  const cfg = useQuery<J>({ queryKey: ['config'], queryFn: () => request('/config'), staleTime: 30_000 })
  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [msgs, busy])

  const ask = async (q: string) => {
    if (!q.trim() || busy) return
    setError(null); setBusy(true)
    const history = msgs.map((m) => ({ role: m.role, content: m.content }))
    setMsgs((m) => [...m, { role: 'user', content: q }]); setText('')
    try {
      const r = await request(`/datasets/${dataset!.id}/assistant`, { ...scope, question: q, history })
      setMsgs((m) => [...m, { role: 'assistant', content: r.answer, meta: r }])
    } catch (e) { setError(e) } finally { setBusy(false) }
  }
  const submit = (e: FormEvent) => { e.preventDefault(); void ask(text) }
  const ai = cfg.data?.ai
  const off = ai?.switched_off === true

  if (readOnly) {
    return (
      <div className="space-y-5">
        <PageHeader title="AI Analyst" description="Ask about this dataset. Answers are built only from the computed analysis and cite the facts they use." />
        <Notice>Asking the AI Analyst runs new analysis, so it is not available on a read-only dataset. Sign in and upload your own data, or ask the owner for editor access, to use it.</Notice>
        <PageExplanation page="analyst" />
      </div>
    )
  }
  return (
    <div className="space-y-5">
      <PageHeader title="AI Analyst" description="Ask about this dataset. Answers are built only from the computed analysis and cite the facts they use." />
      {off && <Notice tone="warn"><span data-testid="ai-off">The AI Analyst has been turned off by an administrator. Reports and page explanations still work, using the built-in rule-based text.</span></Notice>}
      <Notice>{ai?.enabled ? <>Wording by {ai.provider} ({ai.model}). Every number in an answer is checked against the computed results; if a number cannot be verified, a rule-based answer is shown instead.</> : <>No LLM key is configured, so answers are composed by deterministic rules from the same computed facts. Add a key in <code>backend/.env</code> for natural-language answers.</>}{bundle?.dataset?.filtered && <> Answers reflect your current filters.</>}</Notice>
      <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_300px]">
        <Panel bodyClass="p-0">
          <div className="flex min-h-[420px] flex-col">
            <div className="flex-1 space-y-5 overflow-auto px-5 py-5" style={{ maxHeight: '62vh' }} aria-live="polite">
              {msgs.length === 0 && <div className="py-10 text-center text-sm text-muted">Choose a question on the right, or type your own below.</div>}
              {msgs.map((m, i) => m.role === 'user' ? (
                <div key={i} className="ml-auto max-w-[80%] rounded-md bg-accent px-3.5 py-2 text-sm text-white">{m.content}</div>
              ) : (
                <div key={i} className="max-w-[92%]">
                  <div className="prose-analysis text-sm leading-relaxed"><ReactMarkdown>{m.content}</ReactMarkdown></div>
                  {m.meta?.notice && <p className="mt-2 text-xs text-sev-medium">{m.meta.notice}</p>}
                  {m.meta?.citations?.length > 0 && (
                    <details className="mt-2 rounded border border-line bg-sunken/60 text-xs">
                      <summary className="cursor-pointer select-none px-2.5 py-1.5 text-muted">Based on {m.meta.citations.length} computed fact{m.meta.citations.length === 1 ? '' : 's'} · {m.meta.mode === 'llm' ? `${m.meta.provider}, number-checked` : 'rule-based'}</summary>
                      <ul className="divide-y divide-line">
                        {m.meta.citations.map((c: J) => (
                          <li key={c.id} className="flex gap-2 px-2.5 py-1.5"><span className="shrink-0 font-medium text-accent">{c.id}</span><span className="min-w-0 flex-1 text-muted">{c.text}</span>
                            {PAGE_KEYS[c.page] && <button className="shrink-0 text-accent hover:underline" onClick={() => go(PAGE_KEYS[c.page], c.columns?.[0] ? { column: c.columns[0] } : {})}>{c.page_label}</button>}</li>
                        ))}
                      </ul>
                    </details>
                  )}
                </div>
              ))}
              {busy && <Spinner label="Reading the analysis" />}
              {error ? <ErrorNote error={error as ApiError} /> : null}
              <div ref={end} />
            </div>
            <form onSubmit={submit} className="flex gap-2 border-t border-line p-3">
              <input className="input" disabled={off} placeholder="Ask about data quality, relationships, a column, what to do first…" value={text} onChange={(e) => setText(e.target.value)} aria-label="Question" maxLength={1000} />
              <button className="btn btn-primary" disabled={off || busy || text.trim().length < 2} type="submit"><Send size={14} />Ask</button>
            </form>
          </div>
        </Panel>
        <Panel title="Suggested questions" bodyClass="p-0">
          <ul>{(sug.data?.questions ?? []).map((q: string) => (
            <li key={q}><button className="block w-full border-b border-line px-4 py-2.5 text-left text-sm last:border-b-0 hover:bg-sunken disabled:opacity-50" disabled={busy || off} onClick={() => void ask(q)}>{q}</button></li>
          ))}</ul>
        </Panel>
      </div>
      <PageExplanation page="analyst" />
    </div>
  )
}
