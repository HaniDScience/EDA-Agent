import { useApp } from '@/lib/state'

/** Lightweight stand-in for a dashboard page so tests exercise the app shell and state, not Plotly. */
export function makeStub(name: string) {
  return function Stub() {
    const { filters, setFilters, params, go } = useApp()
    return (
      <div>
        <h1 data-testid="page">PAGE:{name}</h1>
        <p data-testid="filters">filters:{filters.length}</p>
        <p data-testid="params">params:{JSON.stringify(params)}</p>
        <button onClick={() => setFilters([{ column: 'country', op: 'in', values: ['US'] }])}>add filter</button>
        <button onClick={() => go('relationships', { x: 'age', y: 'income' })}>open pair</button>
      </div>
    )
  }
}
