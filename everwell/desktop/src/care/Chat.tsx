import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  ArrowUp, BadgePlus, Bell, ChevronDown, Copy, Ellipsis, HeartPulse, Menu, MessageCircle, PanelRightOpen,
  Pencil, Pin, PinOff, Search, Settings2, ShieldCheck, Square, SquarePen, Trash2, Wrench, X,
} from 'lucide-react'
import { useConfirmAction } from '../ConfirmDialog'
import { RpcError, careRpc, rpc } from '../rpc'
import { initialChannel, type Channel, type Workspace } from '../apiConfig'
import { reduceAgentEvent, type LiveRunState } from '../liveState'
import { ArtifactInline, InlineApproval, LiveRun, MessageBubble, PlanDecision as GeneralPlan, RenameForm, TaskPanel } from '../ChatParts'
import type { Approval, Artifact, Conversation, Message, PermissionScope, Task } from '../types'
import { Load, Problem } from './Common'
import { threadPreferences, contextLabels, type Metric, metricLabel, type Notify, type OpenChat, type Page } from './data'
import { sourceUrl } from './Guides'
import { PlanDecision } from './Plans'
import { PreferenceCard } from './PreferenceCard'
import { GeneralMemoryRow, type GeneralMemory } from '../MemoryControls'
import { useInvalidate, type CareData } from './queries'
import type { Navigation } from './CareApp'
import { destination, medicationDraft, type MedicationDraft } from './channel'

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
    mutationFn: (approve: boolean) => careRpc.call(approve ? 'approval.approve' : 'approval.deny',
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
  const items: Array<{ role: 'user' | 'assistant' | 'review', content: string, urgent?: boolean, source?: string }> = []
  for (const message of messages) {
    if (message.name === 'care_review') items.push({ role: 'review', content: '系统已发起定时复盘' })
    else if (message.name === 'care_urgent' && message.role === 'assistant' && message.content)
      items.push({ role: 'assistant', content: message.content, urgent: true })
    else if (message.role === 'assistant' && message.content && !message.tool_calls?.length &&
      ['care_deepseek', 'care_qwen', 'care_local'].includes(message.name || ''))
      items.push({role:'assistant', content: message.content, source: message.name === 'care_qwen' ?
        '本机 Qwen3.5-4B · LoRA' : message.name === 'care_deepseek' ? 'DeepSeek API' : '本机规则'})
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
        if (window.everwell?.openExternal) {
          e.preventDefault()
          void window.everwell.openExternal(url)
        }
      }}>{children}</a>
    },
  }}>{text}</ReactMarkdown>
}

type Thread = { id: string, channel: Workspace }
type Engine = 'deepseek' | 'qwen' | 'hybrid'
type Draft = { text: string, plan: boolean, channel: Channel, engine?: Engine }
type Props = {
  nav: Navigation, data: CareData, open: boolean, toggle(): void, request?: Parameters<OpenChat>[0],
  go(page: Page): void, notify: Notify, due: number,
  promptMedication(draft: MedicationDraft, clear: () => void): void
}

const urls = { general: rpc, care: careRpc }
const names = { general: '日常', care: '健康' }
const blank: Thread = { id: '', channel: 'general' }
const emptyDraft: Draft = { text: '', plan: false, channel: 'auto' }
const keyOf = (row: Thread) => row.channel + ':' + row.id
function pins(): string[] {
  try {
    const ids = JSON.parse(localStorage.getItem('everwell:pinned-conversations')
      ?? localStorage.getItem('koreagent:pinned-conversations') ?? '[]')
    return Array.isArray(ids) ? ids : []
  } catch { return [] }
}

export default function Chat({ nav, data, open, toggle, request, go, notify, due, promptMedication }: Props) {
  const confirm = useConfirmAction()
  const cache = useQueryClient()
  const invalidate = useInvalidate()
  const [thread, setThread] = useState<Thread>(blank)
  const [drafts, setDrafts] = useState<Record<string, Draft>>(() => ({
    [keyOf(blank)]: { ...emptyDraft, channel: initialChannel(window.location.search),
      engine: new URLSearchParams(window.location.search).get('engine') === 'qwen' ? 'qwen' : 'deepseek' },
  }))
  const [outgoing, setOutgoing] = useState<{ key: string, text: string, previous: number }>()
  const [failure, setFailure] = useState<{ key: string, error: unknown }>()
  const [drawer, setDrawer] = useState(false)
  const [extras, setExtras] = useState(false)
  const [options, setOptions] = useState(false)
  const [renaming, setRenaming] = useState(false)
  const [pinned, setPinned] = useState(pins)
  const [live, setLive] = useState<LiveRunState | null>(null)
  const scroll = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const { id, channel } = thread
  const key = keyOf(thread)
  const care = channel === 'care'
  const current = urls[channel]
  const draft = drafts[key] || emptyDraft
  const change = (patch: Partial<Draft>) => setDrafts(prev => ({
    ...prev, [key]: { ...(prev[key] || emptyDraft), ...patch },
  }))
  const med = draft.channel === 'general' ? null : medicationDraft(draft.text, data.timezone)
  const refresh = () => Promise.all([
    invalidate('thread','conversations','runs','plans','approvals','preferences','summary','profile','reviews'),
    ...['conversation','conversations','runs','tasks','approvals','artifacts','memory'].map(name =>
      cache.invalidateQueries({ queryKey: [name] })),
  ])
  const select = (next: Thread) => {
    setThread(next)
    setLive(null)
    setDrawer(false)
    setOptions(false)
    setRenaming(false)
    setExtras(false)
  }
  const general = useQuery({
    queryKey: ['conversations'],
    queryFn: async () => (await rpc.call<{ conversations: Conversation[] }>('conversation.list', {limit: 200})).conversations,
  })
  const health = useQuery({
    queryKey: ['care','conversations'], enabled: data.connected,
    queryFn: async () => (await careRpc.call<{ conversations: Conversation[] }>('conversation.list',{limit:200})).conversations,
  })
  const rows = [
    ...(general.data || []).map(row => ({ ...row, channel: 'general' as const })),
    ...(health.data || []).map(row => ({ ...row, channel: 'care' as const })),
  ].sort((a,b) => Number(pinned.includes(b.id)) - Number(pinned.includes(a.id)) || b.updated_at.localeCompare(a.updated_at))
  const detail = useQuery({
    queryKey: care ? ['care','thread',id] : ['conversation',id], enabled: !!id,
    queryFn: () => current.call<{ conversation: Conversation, messages: Message[] }>('conversation.get',{conversation_id:id}),
  })
  const previous = detail.data?.messages.slice().reverse().find(m => m.role === 'user')
  const engine = draft.engine || (previous?.name === 'care_qwen' ? 'qwen' : 'deepseek')
  const target = engine === 'qwen' && draft.channel !== 'general' ? 'care' : destination(draft.text, draft.channel, channel)
  const local = target === 'care' && engine === 'qwen'
  const example = data.localModel.data?.demo ? '我昨天测到空腹血糖6.1，帮我记一下。' : '帮我查一下今天的体重记录。'
  const sources = useQuery({
    queryKey: ['care','sources'], enabled: data.connected && care, staleTime: Infinity,
    queryFn: async () => (await careRpc.call<{sources:{url:string}[]}>('guideline.sources')).sources,
  })
  const tasks = useQuery({
    queryKey: ['tasks',id], enabled: !!id && !care,
    queryFn: async () => (await rpc.call<{ tasks:Task[] }>('task.list',{conversation_id:id,limit:100})).tasks,
  })
  const artifacts = useQuery({
    queryKey: ['artifacts',id], enabled: !!id && !care,
    queryFn: async () => (await rpc.call<{ artifacts:Artifact[] }>('artifact.list',{conversation_id:id,limit:50})).artifacts,
  })
  const pin = () => {
    const next = pinned.includes(id) ? pinned.filter(i => i !== id) : [...pinned,id]
    setPinned(next)
    try { localStorage.setItem('everwell:pinned-conversations', JSON.stringify(next)) } catch { /* Session only. */ }
    setOptions(false)
  }
  const edit = useMutation({
    mutationFn: ({ title, row }: { title?: string, row: Thread }) => urls[row.channel].call(
      title ? 'conversation.rename' : 'conversation.delete', {conversation_id:row.id, ...(title && {title})}),
    onSuccess: (_, { title, row }) => {
      setRenaming(false)
      if (!title) {
        cache.removeQueries({queryKey:['conversation',row.id]})
        if (keyOf(row) === key) select(blank)
      }
      void refresh()
    },
    onError: () => notify('无法修改对话。请检查是否有任务进行中。'),
  })
  const action = useMutation({
    mutationFn: ({ method, params }: { method: string, params: Record<string, unknown> }) => current.call(method, params),
    onSuccess: () => refresh(),
  })
  const approve = (item: Approval, yes: boolean, scope: PermissionScope) =>
    action.mutate({method: yes ? 'approval.approve':'approval.deny',params:{approval_id:item.id, scope}})

  useEffect(() => {
    if (!request) return
    const next: Thread = { channel:'care',id:request.conversation || '' }
    const k = keyOf(next)
    select(next)
    if (request.prompt) {
      if (drafts[k]?.text.trim() && drafts[k].text !== request.prompt) {
        notify('这段对话还有草稿，请先处理草稿，再选择要聊的内容。')
      } else {
        const text = request.prompt
        setDrafts(prev => ({...prev, [k]: { text, plan: !!request.plan, channel:'auto' }}))
      }
    }
    input.current?.focus()
  }, [request])
  useEffect(() => {
    if (!nav.action) return
    if (nav.action.conversation !== undefined) select({channel:'general',id:nav.action.conversation})
    if (nav.action.mode) change({ plan:nav.action.mode === 'plan' })
  }, [nav.action])
  useEffect(() => rpc.on('agent.event', e => {
    if (!care && id && e?.conversation_id === id) setLive(previous => reduceAgentEvent(previous, e))
  }), [id,care])
  useEffect(() => {
    const close = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || document.querySelector('dialog[open],[role=alertdialog]')) return
      setExtras(false); setOptions(false); setDrawer(false); setRenaming(false)
    }
    const outside = (e: MouseEvent) => {
      if (!(e.target as Element).closest('[data-menu]')) { setExtras(false); setOptions(false) }
    }
    document.addEventListener('keydown', close)
    document.addEventListener('pointerdown', outside)
    return () => { document.removeEventListener('keydown', close); document.removeEventListener('pointerdown', outside) }
  }, [])

  const allowed = new Set(sources.data?.flatMap(source => sourceUrl(source.url) || []) || [])
  const raw = detail.data?.messages || []
  const messages = visibleMessages(raw)
  const runs = care ? data.runs.data : nav.generalRuns
  const recent = runs?.find(r => r.conversation_id === id)
  const run = runs?.find(r => r.conversation_id === id && ['pending','running'].includes(r.status))
  const approvals = (care ? data.approvals.data : nav.approvals)?.filter(a => a.conversation_id === id) || []
  const plans = care ? data.plans.data?.filter(p => p.owner_conversation_id === id && p.status === 'pending') || [] : []
  const daily = useQuery({
    queryKey: ['memory'], enabled: !care && !!id,
    queryFn: () => rpc.call<GeneralMemory>('memory.list', {}),
  })
  const generalNotes = !care && id ? daily.data?.candidates.filter(item =>
    item.preference?.conversation_id === id || runs?.some(r => r.conversation_id === id && r.id === item.source_ref)) || [] : []
  const preferences = care ? threadPreferences(data.preferences.data, id || undefined, recent?.id) : []
  const waiting = outgoing?.key === key || !!run
  const send = useMutation({
    mutationFn: async () => {
      const text = draft.text.trim()
      let nextChannel = target
      let destinationKey = key
      let selectedId = id
      setFailure(undefined)
      try {
        let ticket: string | undefined
        if (!local && draft.channel !== 'general' && data.connected && data.model.data?.configured) {
          const route = await careRpc.call<{channel?: Workspace, ticket?: string}>('care.route', {
            content: text, current: id ? channel : undefined, care_only: draft.channel === 'care',
            engine, mode: draft.plan ? 'plan' : 'normal', has_plan: data.plans.data?.some(p => p.status === 'active') || false,
          })
          nextChannel = route.channel || target
          ticket = route.ticket
        }
        const client = urls[nextChannel]
        const newThread = !id || nextChannel !== channel
        if (newThread) {
          const created = await client.call<{conversation: Conversation}>('conversation.create')
          const next = { channel:nextChannel, id:created.conversation.id }
          destinationKey = keyOf(next)
          selectedId = next.id
          select(next)
          void cache.invalidateQueries({queryKey:nextChannel === 'care' ? ['care','conversations'] : ['conversations']})
        }
        setOutgoing({key:destinationKey,text,previous:newThread ? 0 : messages.length})
        const cleared = { ...emptyDraft, channel: draft.channel, engine }
        setDrafts(prev => ({ ...prev, [key]: draft.channel === 'care' ? cleared : emptyDraft, [destinationKey]: cleared }))
        await client.call('conversation.send',{conversation_id:selectedId,content:text,mode:draft.plan ? 'plan':'normal',ticket,
          ...(nextChannel === 'care' ? {engine} : {})})
      } catch (error) {
        if (error instanceof RpcError && /cancelled|interrupted/i.test(error.message)) notify('已停止回复。')
        else {
          setFailure({key:destinationKey,error})
          setDrafts(prev => ({...prev,[destinationKey]:draft}))
        }
      } finally {
        await refresh()
        setOutgoing(undefined)
        setLive(null)
      }
    },
  })
  const canSend = !!draft.text.trim() && !send.isPending && !run && (!id || !!detail.data) &&
    (med || target === 'care' ? data.connected : rpc.status === 'connected')
  const submit = () => {
    if (!canSend) return
    if (med) promptMedication(med, () => change(emptyDraft))
    else send.mutate()
  }
  const empty = !messages.length && !waiting && failure?.key !== key && (!id || !!detail.data)
  useEffect(() => {
    if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight
  }, [key,messages.length,approvals.length,plans.length,preferences.length,generalNotes.length,waiting,live?.content,nav.active])
  useEffect(() => {
    if (input.current) {
      input.current.style.height = 'auto'
      input.current.style.height = Math.min(160, input.current.scrollHeight) + 'px'
    }
  }, [draft.text,nav.active,open])
  return <>
    {drawer && <button className="ew-history-mask" onClick={() => setDrawer(false)} aria-label="关闭会话列表"/>}
    <aside className={'ew-history' + (drawer ? ' expanded' : '')} aria-label="会话列表">
      <header><span>Everwell</span><button onClick={nav.openCommands} aria-label="操作面板" title="操作面板"><Search size={16}/></button>
        <button onClick={()=>setDrawer(false)} className="ew-mobile" aria-label="收起会话"><X size={16}/></button></header>
      <button className="ew-new" onClick={()=>{select(blank); input.current?.focus()}}><SquarePen size={16}/>新对话</button>
      <div className="ew-recents">最近对话</div>
      <div className="ew-threads">
        <Problem error={general.error || health.error} retry={refresh}/>
        {!rows.length && !general.isPending && !health.isPending && <small>还没有对话</small>}
        {rows.map(row => {
          const k = keyOf(row)
          const pending = (row.channel === 'care' ? data.approvals.data : nav.approvals)?.some(item => item.conversation_id === row.id)
          const Icon = pinned.includes(row.id) ? Pin : row.channel === 'care' ? HeartPulse : MessageCircle
          return <button key={k} aria-current={key === k ? 'true' : undefined} onClick={()=>select({id:row.id,channel:row.channel})}
            title={names[row.channel] + ' · ' + row.title}>
            <Icon size={15} aria-label={names[row.channel]}/><span>{row.title}</span>
            {pending ? <small>待确认</small> : drafts[k]?.text ? <small>草稿</small> : null}
          </button>
        })}
      </div>
      <div className="ew-navfoot">
        <div data-menu>
          <button aria-expanded={extras} onClick={()=>setExtras(!extras)}><Wrench size={16}/>工具与设置
            {!!nav.approvals.length && <small>{nav.approvals.length} 项审批</small>}<ChevronDown size={14}/></button>
          {extras && <div className="ew-menu">{nav.tools.map(([view,label,Icon]) =>
            <button key={view} onClick={()=>{ setDrawer(false);setExtras(false);nav.openTool(view) }}><Icon size={15}/>{label}</button>)}</div>}
        </div>
        <button onClick={()=>{setDrawer(false);go('settings')}}><Settings2 size={16}/>模型设置</button>
      </div>
    </aside>
    <section className="ew-thread">
      <header className="ew-head">
        <button className="ew-mobile" aria-label="打开会话列表" onClick={()=>setDrawer(true)}><Menu size={18}/></button>
        {renaming ? <RenameForm initial={detail.data?.conversation.title || ''} cancel={()=>setRenaming(false)}
          save={title=>edit.mutate({row:thread,title})}/> : <h2>{detail.data?.conversation.title || '新对话'}</h2>}
        {!!id && !renaming && <div data-menu>
          <button title="对话操作" aria-label="对话操作" aria-expanded={options} onClick={()=>setOptions(!options)}><Ellipsis size={18}/></button>
          {options && <div className="ew-menu">
            <button onClick={()=>{setOptions(false);setRenaming(true)}}><Pencil size={14}/>重命名</button>
            <button onClick={pin}>{pinned.includes(id)? <PinOff size={14}/>:<Pin size={14}/>}{pinned.includes(id)?'取消置顶':'置顶'}</button>
            {!care && recent && <button onClick={()=>{setOptions(false);nav.openRun(recent.id)}}>查看运行</button>}
            {!care && <button disabled={waiting} onClick={async()=>{
              setOptions(false)
              if (await confirm({title:'删除这个会话？',message:'会话及其消息将被删除。',confirmLabel:'删除会话',destructive:true}))
                edit.mutate({row:thread})
            }}><Trash2 size={14}/>删除会话</button>}
          </div>}
        </div>}
        <div className="ew-end"/>
        {!local && !data.model.data?.configured && data.connected && <button onClick={()=>go('settings')}>设置密钥</button>}
        {!open && <button aria-label="打开健康栏" onClick={toggle}><PanelRightOpen size={17}/>我的健康</button>}
      </header>
      {data.localModel.data?.demo && <div className="ew-demo-note">演示档案 · 正常退出服务后清空记录，请只用模拟数据</div>}
      {!!due && <button className="ew-due" onClick={()=>go('medication')}><Bell size={15}/>有 {due} 项用药提醒待核对</button>}
      <div className={'ew-flow'+(empty ? ' welcome':'')}>
        <div className="care-messages" ref={scroll} aria-live="polite">
          {!!id && <Load query={detail}/>}
          {!!id && !care && !empty && <>
            {tasks.error && <Problem error={tasks.error} retry={tasks.refetch}/>}
            <TaskPanel task={tasks.data?.find(t=>['active','blocked'].includes(t.status))} run={recent?.status === 'completed' ? undefined : recent}
              onOpenRun={nav.openRun} recovering={action.isPending}
              onRecover={run_id=>action.mutate({method:'run.recover',params:{run_id}})}/>
          </>}
          {empty && <h1>今天想聊点什么？</h1>}
          {empty && target === 'care' && !draft.text && !draft.plan && <button className="ew-model-example"
            onClick={() => {change({text:example,channel:'care'}); input.current?.focus()}}>
            <span>试一句</span>{example}</button>}
          {care ? messages.map((item, index) => <article className={`care-bubble ${item.role}${item.urgent ? ' urgent' : ''}`} key={index}>
            {item.role === 'assistant' ? <>
              {item.urgent && <strong role="alert">请优先联系当地急救</strong>}
              {item.source && <span className="ew-model-source">{item.source}</span>}
              <div className="care-answer"><Reply text={item.content} sources={allowed}/></div>
              <button className="care-quiet" aria-label="复制回复" title="复制回复" onClick={async e => {
                const body = e.currentTarget.parentElement!.querySelector<HTMLElement>('.care-answer')!
                try {
                  await navigator.clipboard.writeText([body.innerText,...new Set(Array.from(body.querySelectorAll('a'),a=>a.href))].join('\n'))
                  notify('已复制回复。')
                } catch { notify('请选中回复文字复制。') }
              }}><Copy size={14}/></button>
            </> : item.content}
          </article>) : raw.map((item,i) => item.content && (item.role === 'user' || item.role === 'assistant' && !item.tool_calls?.length)
            ? <MessageBubble message={item} key={i}/> : null)}
          {outgoing?.key === key && messages.length === outgoing.previous && !failure &&
            <article className="care-bubble user">{outgoing.text}</article>}
          {!care && live && waiting && <LiveRun live={live}/>}
          {waiting && !approvals.length && (care || !live) && <p role="status" className="care-muted">{local ?
            '本机 Qwen 正在处理，首次加载需要一点时间…' : '正在回复…'}</p>}
          {!waiting && generalNotes.map(item => <GeneralMemoryRow key={item.id + item.revision} {...{ item, notify }}/>)}
          {!waiting && preferences.map(item => <PreferenceCard {...{item, notify}} key={item.id + item.revision + item.status}
            previous={data.preferences.data?.active.find(p => p.id === item.supersedes_id)}/>)}
          {plans.map(plan => <PlanDecision key={plan.id} {...{plan, notify}}/>)}
          {!care && tasks.data?.filter(t => t.status==='pending').map(task => <GeneralPlan key={task.id} task={task}
            pending={action.isPending} decide={ok => action.mutate({method:ok?'task.plan_accept':'task.plan_reject',params:{task_id:task.id}})}/>)}
          {!care && artifacts.data?.map(item=><ArtifactInline key={item.id} artifact={item}/>)}
          {approvals.map(item=>care ? <ApprovalCard item={item} data={data} key={item.id}/> :
            <InlineApproval key={item.id} approval={item} pending={action.isPending} decide={(yes,scope)=>approve(item,yes,scope)}/>)}
          {failure?.key === key && <Problem error={failure.error}/>}
          <Problem error={action.error}/>
        </div>
        <div className="ew-compose-wrap">
          <div className="care-compose">
            <textarea ref={input} rows={1} aria-label="消息内容" placeholder="输入消息…" disabled={outgoing?.key === key || (send.isPending && !outgoing)}
              value={draft.text} onChange={e=>{change({text:e.target.value});setFailure(undefined)}}
              onKeyDown={e=>{
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) { e.preventDefault(); submit() }
              }}/>
            <div className="ew-compose-tools">
              <select value={draft.channel} aria-label="消息去向" title="选择日常或健康对话。两边的历史和工具分开。"
                onChange={e=>change({channel:e.target.value as Channel,engine:'deepseek'})}>
                <option value="auto">{med ? '本机提醒' : '自动分流'}</option>
                <option value="general">日常对话</option><option value="care">健康对话</option>
              </select>
              {!med && target === 'care' && <select className="ew-model-select" aria-label="健康对话模型"
                value={engine} disabled={waiting} onChange={e=>{change({channel:'care',engine:e.target.value as Engine,
                  plan:e.target.value === 'qwen' ? false : draft.plan});setFailure(undefined)}}>
                <option value="deepseek">DeepSeek API</option><option value="qwen">本机 Qwen 4B</option>
                <option value="hybrid">按任务分配</option>
              </select>}
              {!med && !local && <button className="ew-plan" aria-pressed={draft.plan} onClick={()=>change({plan:!draft.plan})}
                title="计划模式"><BadgePlus size={15}/>计划模式</button>}
              <div className="ew-end"/>
              {run ? <button aria-label="停止回复" disabled={action.isPending} onClick={async()=>{
                if (await confirm({title:'停止回复？',message:'已保存的记录和操作将保留。',confirmLabel:'停止回复'}))
                  action.mutate({method:care?'run.cancel':'run.interrupt',params:{run_id:run.id}})
              }}><Square size={15}/>停止</button> :
                <button className="primary ew-send" aria-label="发送" title={med?'核对用药提醒':'发送'} disabled={!canSend} onClick={submit}>
                  {med?<Bell size={17}/>:<ArrowUp size={20}/>}</button>}
            </div>
          </div>
          <small className="ew-hint">{med ? '仅在本机填写，确认后才会保存提醒' :
            send.isPending && !outgoing ? '正在判断对话类型…' :
            local ? (data.localModel.data?.available === false ? '未找到本机模型，请查看模型设置。不会自动切换到云端' :
              '本机推理 · 体重、血压、血糖的登记、查询和更正') :
            engine === 'hybrid' && target === 'care' ? '简单测量使用本机 Qwen，其他健康问题会发送给 DeepSeek' :
            draft.channel === 'auto' && data.model.data?.configured ? '自动模式由模型判断话题，切换时只带上这条消息' :
            id && target !== channel ? '将新开' + names[target] + '对话，只发送当前这条消息' :
            target === 'care' && !data.model.data?.configured ? '离线可试「请记住，回答简短一点」或右侧快速计划' :
            target === 'care' ? '使用模型时会将相关健康资料发送给 DeepSeek' :
            '日常对话可使用文件、终端和搜索等工具'}</small>
        </div>
      </div>
    </section>
  </>
}
