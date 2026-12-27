import { useEffect, useId, useRef } from 'react'
import type { ReactNode } from 'react'
import { AlertCircle, X } from 'lucide-react'
import { RpcError } from '../rpc'

export function Problem({ error, retry }: { error: unknown, retry?: () => void }) {
  if (!error) return null
  const message = error instanceof Error ? error.message : ''
  // Never render provider payloads, tracebacks or credentials in a patient-facing error.
  const human = /[\u4e00-\u9fff]/.test(message) && !/sk-|api[_ -]?key|https?:\/\//i.test(message)
  const detail = human ? message.slice(0, 250) : error instanceof RpcError && error.code === -32602
    ? '请检查填写的内容和时间后重试。' : '操作没有完成，请检查本机服务或模型设置后重试。'
  return <div role="alert" className="care-problem"><AlertCircle size={17}/><span>{detail}</span>
    {retry && <button onClick={retry} type="button">重试</button>}</div>
}

export function Load({ query }: { query: { isPending: boolean, error: unknown, refetch(): unknown } }) {
  if (query.error) return <Problem error={query.error} retry={() => void query.refetch()}/>
  if (query.isPending) return <p role="status" className="care-muted">正在读取本机数据…</p>
  return null
}

export function Dialog({ title, close, busy, children }: {
  title: string, close(): void, busy: boolean, children: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return <dialog className="care-dialog" ref={ref} aria-labelledby={id}
    onCancel={e => { e.preventDefault(); if (!busy) close() }}>
    <header><h2 id={id}>{title}</h2>
      <button type="button" className="care-quiet" aria-label="关闭" onClick={close} disabled={busy}><X size={18}/></button>
    </header>
    {children}
  </dialog>
}

export const privacy = '使用 DeepSeek 时，相关对话、记忆、档案和记录会发送给它。手动录入和内置指南查询在本机完成。'
