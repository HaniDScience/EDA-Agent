import { useAuth } from '@/lib/auth'

/** Full-page states that stop the app from starting: backend down, missing configuration, suspended account. */
export function AccountStatus() {
  const { status, signOut, retry, maintenanceMessage } = useAuth()
  const content = {
    unreachable: { title: 'Cannot reach the server', body: 'The analysis server did not answer within 90 seconds. Check your connection and try again; if it was asleep, a second try usually works.', action: <button className="btn btn-primary" onClick={retry}>Try again</button> },
    misconfigured: { title: 'Sign-in is not configured', body: 'The server expects user accounts, but this app was built without VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY. Set them and rebuild.', action: null },
    maintenance: { title: 'Down for maintenance', body: maintenanceMessage || 'EDA Analyst is undergoing maintenance. Please try again shortly.', action: <div className="flex gap-2"><button className="btn btn-primary" onClick={retry}>Try again</button><button className="btn" onClick={() => void signOut()}>Sign out</button></div> },
    suspended: { title: 'This account is suspended', body: 'You can no longer open your projects. If you think this is a mistake, please contact the administrator.', action: <button className="btn" onClick={() => void signOut()}>Sign out</button> },
  }[status as 'unreachable' | 'misconfigured' | 'suspended' | 'maintenance']
  return (
    <div className="flex min-h-screen items-center justify-center px-6">
      <div className="w-full max-w-md text-center" role="alert">
        <h1 className="text-xl font-semibold tracking-tight">{content.title}</h1>
        <p className="mt-2 text-sm text-muted">{content.body}</p>
        {content.action && <div className="mt-5 flex justify-center">{content.action}</div>}
      </div>
    </div>
  )
}
