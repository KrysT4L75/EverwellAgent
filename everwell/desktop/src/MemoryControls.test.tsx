import { describe, expect, it } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { GeneralMemoryRow, MemoryRetrieval, type GeneralNote } from './MemoryControls'

const note: GeneralNote = {
  id: 'sample', title: '个人记忆', summary: '只有出周报时用中文', status: 'candidate', revision: 3, access_count: 0,
  created_at: '2026-01-01', updated_at: '2026-01-01', source_verified: true, preference: { quote: '请记住，只有出周报时用中文' },
}
function html(node: React.ReactNode) {
  return renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>)
}
describe('daily conversation memory', () => {
  it('can confirm the current version or decline it without checks', () => {
    const card = html(<GeneralMemoryRow item={note}/>)
    expect(card).toContain('第 3 版')
    expect(card).toContain('>记住<')
    expect(card).toContain('>不采用<')
    expect(card).not.toContain('checkbox')
  })
  it('blocks unverified candidates but permits disabling an active note', () => {
    expect(html(<GeneralMemoryRow item={{...note, source_verified:false}}/>)).toContain('disabled')
    const active = html(<GeneralMemoryRow item={{...note, status:'active'}}/>)
    expect(active).toContain('>停用<')
    expect(active).not.toContain('>记住<')
  })
  it('discloses the external payload only if remote ranking is available', () => {
    const value = { local_bge: true, reranker: true, remote_enabled: false }
    expect(html(<MemoryRetrieval value={value}/>)).toContain('硅基流动')
    expect(html(<MemoryRetrieval value={{...value, reranker:false}}/>)).not.toContain('checkbox')
  })
})
