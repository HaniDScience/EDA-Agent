import { useEffect } from 'react'
import { ApiError } from '@/lib/api'
import { useScoped } from '@/lib/hooks'
import { PageKey, useApp } from '@/lib/state'
import FilterPanel from '@/components/FilterPanel'
import RecordsDrawer from '@/components/RecordsDrawer'
import Shell from '@/components/Shell'
import { ErrorNote, Spinner } from '@/components/ui'
import UploadPage from '@/pages/UploadPage'
import Overview from '@/pages/Overview'
import Quality from '@/pages/Quality'
import Variables from '@/pages/Variables'
import Distributions from '@/pages/Distributions'
import Numerical from '@/pages/Numerical'
import Categorical from '@/pages/Categorical'
import Relationships from '@/pages/Relationships'
import Correlations from '@/pages/Correlations'
import Outliers from '@/pages/Outliers'
import Anomalies from '@/pages/Anomalies'
import TimeSeries from '@/pages/TimeSeries'
import Insights from '@/pages/Insights'
import Analyst from '@/pages/Analyst'
import Report from '@/pages/Report'
import Projects from '@/pages/Projects'

const PAGES: Record<PageKey, () => JSX.Element> = {
  overview: Overview, quality: Quality, variables: Variables, distributions: Distributions, numerical: Numerical, categorical: Categorical,
  relationships: Relationships, correlations: Correlations, outliers: Outliers, anomalies: Anomalies, timeseries: TimeSeries, insights: Insights,
  analyst: Analyst, report: Report, projects: Projects,
}

function Workspace() {
  const { page, setBundle, bundle, go, setDataset } = useApp()
  const q = useScoped('analysis', {})
  // The backend no longer has this dataset (restarted or expired): forget it and return to the upload screen.
  useEffect(() => { if (q.error instanceof ApiError && q.error.status === 404) setDataset(null) }, [q.error, setDataset])
  useEffect(() => { if (q.data) setBundle(q.data) }, [q.data, setBundle])
  useEffect(() => { if (page === 'timeseries' && bundle && !bundle.timeseries?.active) go('overview') }, [page, bundle, go])
  const Page = PAGES[page]
  return (
    <Shell>
      {q.error ? <ErrorNote error={q.error} /> : !bundle ? <Spinner label="Preparing dashboard" /> : (
        <div className={q.isFetching ? 'opacity-60 transition-opacity' : 'transition-opacity'} aria-busy={q.isFetching}>
          <Page />
        </div>
      )}
      <FilterPanel />
      <RecordsDrawer />
    </Shell>
  )
}

export default function App() {
  const { dataset, restoring, restoreError, retryRestore, setDataset } = useApp()
  if (restoring) {
    return (
      <div className="flex min-h-screen items-center justify-center px-6">
        {restoreError ? (
          <div className="w-full max-w-md">
            <ErrorNote error={restoreError as ApiError} />
            <div className="mt-3 flex gap-2">
              <button className="btn btn-primary" onClick={retryRestore}>Try again</button>
              <button className="btn" onClick={() => setDataset(null)}>Start a new analysis</button>
            </div>
          </div>
        ) : <Spinner label="Restoring your analysis" />}
      </div>
    )
  }
  return dataset ? <Workspace key={dataset.id} /> : <UploadPage />
}
