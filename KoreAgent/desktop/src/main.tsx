import React from 'react'
import ReactDOM from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { workspace } from './apiConfig'
import './styles.css'

const care = workspace === 'care'
// The local WebSocket is still usable without an Internet connection.
const client = new QueryClient({ defaultOptions: care ? {
  queries: { networkMode: 'always', retry: false, staleTime: 2000 },
  mutations: { networkMode: 'always', retry: false, gcTime: 0 },
} : { queries: { retry: 1, staleTime: 1500 } } })
const approval = window.location.hash === '#approval'
const Surface = React.lazy(() => approval ? import('./ApprovalWindow') : care ? import('./care/CareApp') : import('./App'))
document.title = `${approval ? '操作确认' : care ? '慢病管理' : '通用助手'} · ${care ? 'EverwellAgent' : 'KoreAgent Next'}`
ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode><QueryClientProvider client={client}>
    <React.Suspense fallback={<div role="status" className="busy">正在打开工作区…</div>}><Surface/></React.Suspense>
  </QueryClientProvider></React.StrictMode>
)
