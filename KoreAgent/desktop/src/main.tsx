import React from 'react'
import ReactDOM from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import './styles.css'

// The local WebSocket is still usable without an Internet connection.
const client = new QueryClient({ defaultOptions: {
  queries: { networkMode: 'always', retry: false, staleTime: 2000 },
  mutations: { networkMode: 'always', retry: false, gcTime: 0 },
} })
const approval = window.location.hash === '#approval'
const Surface = React.lazy(() => approval ? import('./ApprovalWindow') : import('./App'))
document.title = approval ? '操作确认 · EverwellAgent' : 'EverwellAgent'
ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode><QueryClientProvider client={client}>
    <React.Suspense fallback={<div role="status" className="busy">正在打开工作区…</div>}><Surface/></React.Suspense>
  </QueryClientProvider></React.StrictMode>
)
