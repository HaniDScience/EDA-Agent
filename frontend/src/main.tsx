import React from 'react'
import ReactDOM from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import App from './App'
import { AuthProvider } from './lib/auth'
import { AppProvider } from './lib/state'
import { initInstallPrompt } from './lib/install'
import './index.css'

// Catch the browser's install offer even if it fires before React has rendered.
initInstallPrompt()

const client = new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false } } })

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <QueryClientProvider client={client}>
      <AuthProvider>
        <AppProvider>
          <App />
        </AppProvider>
      </AuthProvider>
    </QueryClientProvider>
  </React.StrictMode>,
)
