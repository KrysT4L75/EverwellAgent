import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Copy, MessageSquareText, Plus, Send, ShieldCheck } from 'lucide-react'
import { useConfirmAction } from '../ConfirmDialog'
import { RpcError, rpc } from '../rpc'
import type { Approval, Conversation, Message } from '../types'
import { Load, privacy, Problem } from './Common'
import { contextLabels, type Metric, metricLabel, type Notify, type OpenChat, type Page } from './data'
import { sourceUrl } from './Guides'
import { PlanDecision, planPrompt } from './Plans'
import { useInvalidate, type CareData } from './queries'

const actionLabels: Record<string, string> = {
  automation_create: '安排一次复盘', health_log: '保存测量记录', health_correct: '更正测量记录', care_profile_update: '修改个人档案',
  task_update: '调整计划',
}
const fieldLabels: Record<string, string> = {
  task_id: '计划', changes: '步骤调整', run_at: '复盘时间', conditions: '关注情况', goals: '目标', notes: '补充说明', timezone: '时区',
  metric: '指标', unit: '单位', context: '测量场景', record_id: '原记录编号', measured_at: '测量时间', value: '数值',
  systolic: '收缩压', diastolic: '舒张压', heart_rate: '心率（bpm）', note: '备注', original: '更正前',
}

function ApprovalCard({ item, data }: { item: Approval, data: CareData }) {
  const invalidate = useInvalidate()
  const decision = useMutation({
    mutationFn: (approve: boolean) => rpc.call(approve ? 'approval.approve' : 'approval.deny',
      { approval_id: item.id, scope: 'once' }),
    onSuccess: () => invalidate('approvals'),
  })
  const describe = (key: string, value: unknown) => {
    if (value == null || value === '' || (Array.isArray(value) && !value.length)) return '清空'
    if (key === 'task_id') return data.plans.data?.find(plan => plan.id === value)?.title || String(value)
    if (key === 'metric') return metricLabel(value as Metric)
    if (key === 'context') return contextLabels[String(value)] || String(value)
    return Array.isArray(value) ? value.join('、') : typeof value === 'object' ? JSON.stringify(value) : String(value)
  }
  return <article className="care-panel care-decision" role="alert">
    <h3><ShieldCheck size={17}/>请确认是否{actionLabels[item.tool_name] || '允许本次操作'}</h3>
    <p>{item.reason}</p>
    <dl>{Object.entries(item.arguments).filter(([key]) => !['request_id', 'tool_name'].includes(key))
      .map(([key, value]) => <div key={key}>
        <dt>{fieldLabels[key] || key}</dt><dd>{describe(key, value)}</dd>
      </div>)}</dl>
    {item.tool_name === 'automation_create' && <p>复盘时会调用 DeepSeek，请保持本机服务运行。</p>}
    <Problem error={decision.error}/>
    <footer className="care-actions">
      <button onClick={() => decision.mutate(false)} disabled={decision.isPending || decision.isSuccess}>拒绝</button>
      <button className="primary" onClick={() => decision.mutate(true)}
        disabled={!actionLabels[item.tool_name] || decision.isPending || decision.isSuccess}>仅允许这一次</button>
    </footer>
  </article>
}

// Keep intermediate tool text, reasoning and traces out of the patient-facing history.
export function visibleMessages(messages: Message[]) {
  const items: Array<{ role: 'user' | 'assistant' | 'review', content: string, urgent?: boolean }> = []
  for (const message of messages) {
    if (message.name === 'care_review') items.push({ role: 'review', content: '系统已发起定时复盘' })
    else if (message.name === 'care_urgent' && message.role === 'assistant' && message.content)
      items.push({ role: 'assistant', content: message.content, urgent: true })
    else if (message.content && (message.role === 'user' || (message.role === 'assistant' && !message.tool_calls?.length)))
      items.push({ role: message.role, content: message.content })
  }
  return items
}

export function Reply({ text, sources }: { text: string, sources: Set<string> }) {
  return <ReactMarkdown remarkPlugins={[remarkGfm]} skipHtml components={{
    img: () => null,
    a: ({ href, children }) => {
      const url = sourceUrl(href || '')
      if (!url || !sources.has(url)) return <>{children}</>
      return <a href={url} target="_blank" rel="noopener noreferrer" onClick={e => {
        if (window.koreNext?.openExternal) {
          e.preventDefault()
          void window.koreNext.openExternal(url)
        }
      }}>{children}</a>
    },
  }}>{text}</ReactMarkdown>
}

type Draft = { text: string, plan: boolean }
type Drafts = Record<string, Draft>
type Request = Parameters<OpenChat>[0]
const emptyDraft: Draft = { text: '', plan: false }
const starters = [
  { label: '制定七天计划', text: planPrompt, plan: true },
  { label: '回顾近期记录', text: '请帮我回顾近七天的测量记录，按单位和测量场景分开，标明没有记录的日期。', plan: false },
  { label: '准备复诊问题', text: '请结合近三十天的记录，帮我整理下次复诊可以向医生确认的问题。', plan: false },
]

export default function Chat({ data, open, request, go, notify, onDraft }: {
  data: CareData, open: boolean, request?: Request, go(page: Page): void, notify: Notify, onDraft(dirty: boolean): void
}) {
  const confirm = useConfirmAction()
  const invalidate = useInvalidate()
  const [selected, setSelected] = useState<string | null>(null)
  const [drafts, setDrafts] = useState<Drafts>({})
  const [sender, setSender] = useState<string | null>(null)
  const [outgoing, setOutgoing] = useState<{ text: string, previous: number } | null>(null)
  const [failure, setFailure] = useState<{ id: string, error: unknown } | null>(null)
  const scroll = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const enabled = open && data.connected
  const conversations = useQuery({
    queryKey: ['care', 'conversations'], enabled,
    queryFn: async () => (await rpc.call<{ conversations: Conversation[] }>('conversation.list', { limit: 200 })).conversations,
  })
  const sources = useQuery({
    queryKey: ['care', 'sources'], enabled, staleTime: Infinity,
    queryFn: async () => (await rpc.call<{ sources: { url: string }[] }>('guideline.sources')).sources,
  })
  const allowed = new Set(sources.data?.flatMap(source => sourceUrl(source.url) || []) || [])
  const id = selected ?? ''
  const draft = drafts[id] || emptyDraft
  const update = (patch: Partial<Draft>) => setDrafts(previous => ({
    ...previous, [id]: { ...(previous[id] || emptyDraft), ...patch },
  }))
  const thread = useQuery({
    queryKey: ['care', 'thread', id], enabled: enabled && !!id,
    queryFn: () => rpc.call<{ conversation: Conversation, messages: Message[] }>('conversation.get', { conversation_id: id }),
  })
  useEffect(() => {
    if (selected == null && conversations.data) setSelected(conversations.data[0]?.id || '')
  }, [conversations.data, selected])
  useEffect(() => {
    if (!request) return
    const target = request.conversation || ''
    setSelected(target)
    if (request.prompt) setDrafts(previous => {
      const existing = previous[target]?.text || ''
      const text = existing && !existing.includes(request.prompt!) ? existing + '\n' + request.prompt : existing || request.prompt!
      return { ...previous, [target]: { text, plan: !!request.plan } }
    })
  }, [request])
  useEffect(() => onDraft(Object.values(drafts).some(draft => !!draft.text.trim())), [drafts, onDraft])

  const messages = visibleMessages(thread.data?.messages || [])
  const run = data.runs.data?.find(item => item.conversation_id === id && ['running', 'pending'].includes(item.status))
  const approvals = data.approvals.data?.filter(item => item.conversation_id === id) || []
  const pending = data.plans.data?.filter(item => item.owner_conversation_id === id && item.status === 'pending') || []
  const waiting = sender === id || !!run
  useEffect(() => {
    if (open && scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight
  }, [open, id, messages.length, approvals.length, pending.length, waiting])
  const send = useMutation({
    mutationFn: async () => {
      const text = draft.text.trim()
      let conversation = id
      setSender(id)
      setFailure(null)
      setOutgoing({ text, previous: messages.length })
      try {
        if (!conversation) {
          const result = await rpc.call<{ conversation: Conversation }>('conversation.create')
          conversation = result.conversation.id
          setSelected(conversation)
          setSender(conversation)
          void invalidate('conversations')
        }
        setDrafts(previous => ({ ...previous, [id]: emptyDraft }))
        await rpc.call('conversation.send', { conversation_id: conversation, content: text, mode: draft.plan ? 'plan' : 'normal' })
      } catch (error) {
        if (error instanceof RpcError && error.message === 'Request cancelled') notify('已停止回复。')
        else {
          setFailure({ id: conversation, error })
          setDrafts(previous => ({ ...previous, [conversation]: draft }))
        }
      } finally {
        await invalidate('thread', 'conversations', 'runs', 'plans', 'approvals', 'preferences', 'summary', 'profile', 'reviews')
        setSender(null)
        setOutgoing(null)
      }
    },
  })
  const cancel = useMutation({
    mutationFn: (run_id: string) => rpc.call('run.cancel', { run_id }),
    onSuccess: () => invalidate('runs', 'approvals', 'thread'),
  })
  const canSend = enabled && !!draft.text.trim() && !send.isPending && !run && (!id || !!thread.data)
  const submit = () => { if (canSend) send.mutate() }
  const addPrompt = (starter: Draft) => {
    update({ text: [draft.text.trim(), starter.text].filter(Boolean).join('\n'), plan: starter.plan })
    input.current?.focus()
  }
  const copyReply = async (article: HTMLElement) => {
    try {
      // Copy the visible answer and only the source links that passed the local allowlist.
      const body = article.querySelector<HTMLElement>('.care-answer')!
      const links = Array.from(body.querySelectorAll('a'), a => a.href)
      await navigator.clipboard.writeText([body.innerText, ...new Set(links)].join('\n'))
      notify('已复制回复和其中的来源。请留意剪贴板中的健康信息。')
    } catch {
      notify('无法访问系统剪贴板，请直接选中回复文字复制。')
    }
  }
  return <div className="care-chat" hidden={!open}>
    <aside className="care-history">
      <div className="care-line"><h2>对话历史</h2>
        <button onClick={() => setSelected('')} disabled={sender === ''}><Plus size={15}/>新对话</button></div>
      <Load query={conversations}/>
      <div className="care-history-list">
        {conversations.data?.map(item => <button key={item.id} title={item.title}
          aria-current={id === item.id ? 'true' : undefined} onClick={() => setSelected(item.id)}>
          <span>{item.title}</span>
          {data.approvals.data?.some(a => a.conversation_id === item.id) ? <small>待确认</small> :
            drafts[item.id]?.text && <small>草稿</small>}
        </button>)}
      </div>
    </aside>
    <section className="care-thread">
      <header className="care-line"><h3>{thread.data?.conversation.title || '新对话'}</h3>
        {data.model.data && !data.model.data.configured &&
          <button onClick={() => go('settings')}>设置 DeepSeek 密钥</button>}</header>
      <div className="care-messages" ref={scroll}>
        {!!id && <Load query={thread}/>}
        {!messages.length && !waiting && (!id || thread.data) && <div className="care-starters">
          <MessageSquareText size={27}/><h2>今天想聊什么？</h2>
          <p>选择一个起点，编辑好问题后再发送。</p>
          <div className="care-tools">{starters.map(item => <button key={item.label}
            onClick={() => addPrompt(item)}>{item.label}</button>)}</div>
        </div>}
        {messages.map((item, index) => <article className={`care-bubble ${item.role}${item.urgent ? ' urgent' : ''}`} key={index}>
          {item.role === 'assistant' ? <>
            {item.urgent && <strong role="alert">请优先联系当地急救</strong>}
            <div className="care-answer"><Reply text={item.content} sources={allowed}/></div>
            <button className="care-quiet" title="复制到系统剪贴板，可能包含健康信息"
              onClick={e => void copyReply(e.currentTarget.parentElement!)}><Copy size={14}/>复制回复</button>
          </> : item.content}
        </article>)}
        {sender === id && outgoing && messages.length === outgoing.previous && !failure &&
          <article className="care-bubble user">{outgoing.text}</article>}
        {waiting && !approvals.length && <p role="status" className="care-muted">正在核对资料…</p>}
        {pending.map(plan => <PlanDecision key={plan.id} {...{ plan, notify }}/>)}
        {approvals.map(item => <ApprovalCard key={item.id} {...{ item, data }}/>)}
        {failure?.id === id && <Problem error={failure.error}/>}
        <Problem error={cancel.error}/>
      </div>
      <div className="care-compose">
        <textarea ref={input} rows={3} aria-label="健康对话内容" placeholder="输入问题，Shift + Enter 换行"
          value={draft.text} disabled={sender === id}
          onChange={e => { update({ text: e.target.value }); if (failure?.id === id) setFailure(null) }}
          onKeyDown={e => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit() }
          }}/>
        <div className="care-line"><select value={draft.plan ? 'plan' : 'normal'} aria-label="对话方式"
          onChange={e => update({ plan: e.target.value === 'plan' })}>
          <option value="normal">日常对话</option><option value="plan">制定计划</option>
        </select>
        {run ? <button disabled={cancel.isPending} onClick={async () => {
          if (await confirm({ title: '停止回复？', message: '已经保存的记录和已确认的操作将保留。', confirmLabel: '停止回复' }))
            cancel.mutate(run.id)
        }}>停止回复</button> : <button className="primary" disabled={!canSend} onClick={submit}><Send size={15}/>发送</button>}
        </div>
      </div>
      <small className="care-privacy">{privacy} 本助手不能代替诊疗或急救。</small>
    </section>
  </div>
}
