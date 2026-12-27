import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { careRpc, rpc } from './rpc'
import type { MemoryItem } from './types'

export type Retrieval = { local_bge: boolean, reranker: boolean, remote_enabled: boolean }
export type GeneralNote = MemoryItem & {
  source_verified?: boolean, source_ref?: string, risk_flags?: Record<string, boolean>,
  source_type?: string, supersedes_id?: string, preference?: {
    quote?: string, conversation_id?: string, starts_on?: string, through?: string
  }
}
export type GeneralMemory = {
  candidates: GeneralNote[], active: GeneralNote[], quarantined: GeneralNote[], archived: GeneralNote[],
  superseded: GeneralNote[], retrieval: Retrieval, core_entries: { key: string, value: string, revision: number }[]
}

export function MemoryRetrieval({ value, care = false }: { value?: Retrieval, care?: boolean }) {
  const cache = useQueryClient()
  const [pending, setPending] = useState<boolean>()
  const change = useMutation({
    mutationFn: (enabled: boolean) => (care ? careRpc : rpc).call('memory.remote', { enabled }),
    onSuccess: () => cache.invalidateQueries({ queryKey: care ? ['care', 'preferences'] : ['memory'] }),
    onSettled: () => setPending(undefined),
  })
  if (!value) return null
  return <div className="memory-retrieval">
    <strong>{care ? '健康对话' : '日常对话'}的记忆检索</strong>
    <p>{value.local_bge ? '优先在本机按关键词和语义查找，语义模型不可用时仅查关键词。' : '先按关键词查找。'}</p>
    {value.reranker && <>
      <label><input type="checkbox" checked={pending ?? value.remote_enabled} disabled={change.isPending}
        onChange={e => { setPending(e.target.checked); change.mutate(e.target.checked) }}/>用云端 BGE 再排序</label>
      <p>开启后，在联网对话中可能将当前问题和最多 8 条已确认记忆的标题、摘要发送给硅基流动。摘要可能包含你的原话。{care && '本机 Qwen 不调用此服务。'}</p>
    </>}
    {change.error && <p role="alert">未能更新检索设置，请重试。</p>}
  </div>
}

export function GeneralMemoryRow({ item, notify }: { item: GeneralNote, notify?: (s: string) => void }) {
  const cache = useQueryClient()
  const pending = item.status === 'candidate'
  const safe = item.source_verified !== false && !Object.values(item.risk_flags || {}).some(Boolean)
  const choose = useMutation({
    mutationFn: (yes: boolean) => {
      const identity = { memory_id: item.id, revision: item.revision }
      return yes ? rpc.call('memory.approve', { ...identity, decision: 'confirmed' }) :
        rpc.call('memory.quarantine', { ...identity, reason: pending ? 'declined' : 'disabled', expected_status: item.status })
    },
    onSuccess: (_, yes) => notify?.(yes ? '已记住，今后的日常对话会参考。' : pending ? '未采用这条记忆。' : '已停用。'),
    onSettled: () => cache.invalidateQueries({ queryKey: ['memory'] }),
  })
  const status: Record<string, string> = { candidate: '待确认', active: '已记住', archived: '已归档', quarantined: '未启用', superseded: '已替换' }
  const quote = item.preference?.quote
  const busy = choose.isPending || choose.isSuccess
  return <article className="ew-preference general-note" aria-label={item.title}>
    <header><span>{status[item.status] || item.status}</span><span>日常对话 · 第 {item.revision} 版</span></header>
    <h3>{item.title === '个人记忆' ? item.summary : item.title}</h3>
    {item.title !== '个人记忆' && item.summary !== item.title && <p>{item.summary}</p>}
    {item.content && item.content !== item.summary && <p className="note-body">{item.content}</p>}
    {item.preference?.through && <p>仅在 {item.preference.starts_on} 至 {item.preference.through} 使用</p>}
    {pending && item.supersedes_id && <small>确认后替换原来的版本。</small>}
    {(quote || item.source_ref) && <details>
      <summary>查看依据</summary>
      {quote && <p>你说过「{quote}」</p>}
      <small>{item.source_type === 'run' ? '对话记录 ' : '来源 '}{item.source_ref}</small>
    </details>}
    {pending && !safe && <small>来源或内容无法核实，请重新提出。</small>}
    {choose.error && <p role="alert">未能更新这条记忆，请刷新后再试。</p>}
    {(pending || item.status === 'active') && <footer className="note-actions">
      {pending && <button className="primary" disabled={busy || !safe} onClick={() => choose.mutate(true)}>记住</button>}
      <button disabled={busy} className="care-quiet" onClick={() => choose.mutate(false)}>{pending ? '不采用' : '停用'}</button>
    </footer>}
  </article>
}
