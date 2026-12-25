import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ExternalLink, Search } from 'lucide-react'
import { careRpc as rpc } from '../rpc'
import { Load } from './Common'
import type { Guide } from './data'

export function sourceUrl(raw: string) {
  try {
    const url = new URL(raw)
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : null
  } catch { return null }
}

export function Reference({ guide }: { guide: Guide }) {
  const href = sourceUrl(guide.url)
  return <div className="care-source">
    <span>{[guide.source, guide.year, guide.section].filter(Boolean).join(' · ')}</span>
    {href && <a href={href} target="_blank" rel="noreferrer noopener" onClick={e => {
      if (window.everwell?.openExternal) {
        e.preventDefault()
        void window.everwell.openExternal(href)
      }
    }}>查看来源<ExternalLink size={13}/></a>}
  </div>
}

export default function Guides({ connected }: { connected: boolean }) {
  const [draft, setDraft] = useState('')
  const [query, setQuery] = useState('')
  const search = useQuery({
    queryKey: ['care', 'guides', query], enabled: connected && !!query,
    queryFn: () => rpc.call<{ results: Guide[], status?: string, guidance?: string }>(
      'guideline.search', { query, limit: 8 }),
  })
  return <div className="care-stack">
    <section className="care-panel">
      <h2>查找内置指南</h2>
      <form className="care-search" onSubmit={e => { e.preventDefault(); setQuery(draft.trim()) }}>
        <input type="search" aria-label="查询内置指南" required maxLength={300}
          placeholder="例如，高血压如何安排饮食" value={draft} onChange={e => setDraft(e.target.value)}/>
        <button type="submit" className="primary" disabled={!draft.trim() || !connected}><Search size={16}/>查询</button>
      </form>
      <div className="care-tools">{['高血压与减盐', '糖尿病饮食', '血脂异常'].map(term =>
        <button key={term} onClick={() => { setDraft(term); setQuery(term) }}>{term}</button>)}</div>
      <p className="care-muted">查询在本机完成。打开来源需要联网，部分链接提供摘要。指南仅供健康教育，具体方案请与医生讨论。</p>
    </section>
    {query && <Load query={search}/>}
    {search.data && <div><h2>「{query}」的查询结果</h2>
      {search.data.guidance && <p>{search.data.guidance}</p>}
      {!search.data.results.length && <p>没有找到足够的相关内容，可换个关键词或咨询专业人员。</p>}
    </div>}
    {search.data?.results.map(guide => <article className="care-panel" key={guide.id}>
      <h3>{guide.title}</h3><p>{guide.summary}</p><Reference guide={guide}/>
    </article>)}
  </div>
}
