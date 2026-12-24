import { useEffect, useRef, useState } from 'react'
import {
  Activity, ArrowRight, BookOpen, CalendarCheck2, Check, ChevronRight, Circle, ClipboardList, Droplets, HeartPulse,
  House, MessageSquareText, Plus, Scale, Settings2, TestTubeDiagonal, UserRound, X,
} from 'lucide-react'
import { ConfirmProvider, useConfirmAction } from '../ConfirmDialog'
import WorkspaceSwitch from '../WorkspaceSwitch'
import { useCareData, useSummary, type CareData } from './queries'
import { localStamp, type Metric, type Notify, type OpenChat, type Page } from './data'
import { Load, Problem } from './Common'
import Chat from './Chat'
import Records, { EntryDialog, ReadingList, type Entry } from './Records'
import Plans, { Checkin, planPrompt, Progress } from './Plans'
import Guides from './Guides'
import ProfilePage, { ModelSettings } from './Profile'
import './care.css'

const pages: [Page, string, typeof Activity][] = [
  ['today', '今日概览', House], ['records', '指标记录', Activity], ['plans', '我的计划', ClipboardList],
  ['chat', '健康对话', MessageSquareText], ['guides', '指南查询', BookOpen],
  ['profile', '档案与偏好', UserRound], ['settings', '模型设置', Settings2],
]
const quickEntries: [Metric, string, typeof Activity][] = [
  ['blood_pressure', '血压', HeartPulse], ['glucose', '血糖', Droplets], ['ldl', '血脂', TestTubeDiagonal], ['weight', '体重', Scale],
]
const introKey = 'koreagent:care:dismissed-profile-intro'

function Intro({ go }: { go(page: Page): void }) {
  const [hidden, setHidden] = useState(() => {
    try { return localStorage.getItem(introKey) === 'yes' } catch { return false }
  })
  if (hidden) return null
  return <section className="care-welcome">
    <span className="care-emblem"><UserRound size={22}/></span>
    <div><h3>先选想关注的健康问题</h3><p>档案可以稍后补填。记录指标和查看指南都不需要模型密钥。</p></div>
    <div className="care-tools">
      <button className="care-quiet" onClick={() => {
        setHidden(true)
        try { localStorage.setItem(introKey, 'yes') } catch { /* Private windows can disable storage. */ }
      }}>稍后再说</button>
      <button onClick={() => go('profile')}>完善档案<ArrowRight size={15}/></button>
    </div>
  </section>
}

function Week({ today, missing }: { today: string, missing: string[] }) {
  return <div className="care-week" aria-label="最近七天记录情况">
    {Array.from({ length: 7 }, (_, i) => {
      const date = new Date(today + 'T00:00:00Z')
      date.setUTCDate(date.getUTCDate() - 6 + i)
      const day = date.toISOString().slice(0, 10)
      const done = !missing.includes(day)
      return <div key={day} aria-current={day === today ? 'date' : undefined}
        aria-label={`${day} ${done ? '已记录' : '无记录'}`}>
        <small>{day === today ? '今天' : '周' + '日一二三四五六'[date.getUTCDay()]}</small>
        <strong>{date.getUTCDate()}</strong>
        {done ? <Check size={15}/> : <Circle size={8}/>}
      </div>
    })}
  </div>
}

type TodayActions = { data: CareData, open(entry: Entry): void, chat: OpenChat, go(page: Page): void, notify: Notify }
function Today({ data, open, chat, go, notify }: TodayActions) {
  const week = useSummary(data, 7)
  const profile = data.profile.data
  const summary = week.data
  const today = summary?.today || data.today
  // The host orders entries by local measurement day, most recent first.
  const records = summary?.records.slice(0, 4).filter(item => localStamp(data.timezone, item.measured_at).slice(0, 10) === today) || []
  const active = data.plans.data?.filter(plan => plan.status === 'active') || []
  const pending = data.plans.data?.filter(plan => plan.status === 'pending') || []
  const steps = active.flatMap(plan => plan.steps.filter(step => step.title.match(/\d{4}-\d{2}-\d{2}/)?.[0] === today)
    .map(step => ({ plan, step })))
  const [editing, setEditing] = useState<(typeof steps)[number] | null>(null)
  const plan = steps[0]?.plan || active[0]
  const prefs = data.preferences.data?.candidates.length || 0
  return <div className="care-stack">
    <Load query={data.profile}/>
    {profile && !profile.conditions.length && !profile.goals.length && !profile.notes &&
      <Intro go={go}/>}
    {profile && (profile.conditions.length + profile.goals.length > 0) &&
      <section className="care-focus">
        <div><small>当前关注</small><h3>{profile.conditions.join(' · ') || profile.goals[0]}</h3>
          {profile.conditions.length > 0 && profile.goals[0] && <p>{profile.goals[0]}</p>}</div>
        <button className="care-quiet" onClick={() => go('profile')}>编辑档案<ChevronRight size={16}/></button>
      </section>}
    <div className="care-grid care-overview">
      <section className="care-panel care-today-records">
        <header className="care-line"><h2>今天的记录</h2>
          <button className="care-quiet" onClick={() => go('records')}>查看趋势<ChevronRight size={15}/></button></header>
        <Load query={week}/>
        {summary && <>
          <p className="care-muted">近 7 天有 <strong>{7 - summary.missing_days.length}</strong> 天记录了指标</p>
          <Week today={today} missing={summary.missing_days}/>
          {records.length > 0
            ? <ReadingList records={records.slice(0, 3)} timezone={data.timezone} edit={open} notify={notify} compact/>
            : <p>今天还没有记录。选一个指标开始吧。</p>}
          {records.length > 3 && <button className="care-quiet" onClick={() => go('records')}>查看全部记录</button>}
        </>}
        <div className="care-quick">
          {quickEntries.map(([metric, label, Icon]) =>
            <button key={metric} onClick={() => open({ metric })} disabled={!profile || !data.connected}>
              <Icon size={17}/>{label}</button>)}
        </div>
      </section>
      <section className="care-panel care-today-plan">
        <header className="care-line"><h2>今天的计划</h2>
          <button className="care-quiet" onClick={() => go('plans')}>全部计划<ChevronRight size={15}/></button></header>
        <Load query={data.plans}/>
        {!!pending.length && <button className="care-link-row" onClick={() => go('plans')}>
          {pending.length} 份计划待确认<ChevronRight size={15}/></button>}
        {plan && <><h3>{plan.title}</h3><Progress plan={plan}/></>}
        {steps.map(({ plan, step }) => {
          const checked = step.status === 'completed' || step.status === 'skipped'
          return <div key={plan.id + step.id} className="care-line care-today-step">
            <div>{active.length > 1 && <small>{plan.title}</small>}<strong>{step.title}</strong>
              {checked && <small>{step.status === 'completed' ? '已完成' : '已跳过'}</small>}</div>
            <button onClick={() => setEditing({ plan, step })}>{checked ? '更正' : '打卡'}</button>
          </div>
        })}
        {!!plan && !steps.length && <p>今天没有安排步骤。可以在「我的计划」查看其他日期。</p>}
        {!plan && data.plans.data && !pending.length && <div className="care-start-plan">
          <span className="care-emblem"><CalendarCheck2 size={24}/></span>
          <h3>还没有进行中的计划</h3><p>告诉助手你想坚持的事，确认安排后，就能在这里打卡。</p>
          <button onClick={() => chat({ plan: true, prompt: planPrompt })}>制定七天计划<ArrowRight size={15}/></button>
        </div>}
      </section>
    </div>
    <section className="care-panel">
      <h2>常用入口</h2>
      <div className="care-shortcuts">
        <button onClick={() => chat({})}><MessageSquareText size={19}/><div><strong>开始健康对话</strong>
          <small>整理记录或准备复诊问题</small></div><ChevronRight size={15}/></button>
        <button onClick={() => go('guides')}><BookOpen size={19}/><div><strong>查询指南</strong>
          <small>在本机查阅摘要和出处</small></div><ChevronRight size={15}/></button>
        {prefs > 0 ? <button onClick={() => go('profile')}><UserRound size={19}/><div><strong>待确认偏好</strong>
          <small>有 {prefs} 条偏好等你核对</small></div><ChevronRight size={15}/></button> :
          <button onClick={() => go('settings')}><Settings2 size={19}/><div><strong>模型设置</strong>
            <small>{data.model.data?.configured ? 'DeepSeek 密钥已配置' : '配置 DeepSeek 密钥'}</small></div><ChevronRight size={15}/></button>}
      </div>
    </section>
    <p className="care-muted">记录和指南用于日常管理与健康教育。诊断和用药请咨询医生。</p>
    {editing && <Checkin {...editing} notify={notify} close={() => setEditing(null)}/>}
  </div>
}

function CareWorkspace() {
  const data = useCareData()
  const [page, setPage] = useState<Page>('today')
  const [request, setRequest] = useState<Parameters<OpenChat>[0]>()
  const [entry, setEntry] = useState<Entry | null>(null)
  const [draft, setDraft] = useState(false)
  const [notice, setNotice] = useState('')
  const dirtyRef = useRef(false)
  const [dirty, setDirty] = useState(false)
  const markDirty = (value: boolean) => { dirtyRef.current = value; setDirty(value) }
  const confirm = useConfirmAction()
  const main = useRef<HTMLElement>(null)
  const approval = data.approvals.data?.[0]
  const ongoing = data.runs.data?.some(run => ['running', 'pending'].includes(run.status))
  const navigate = async (target: Page, next?: Parameters<OpenChat>[0]) => {
    if (target !== page && dirtyRef.current) {
      if (!await confirm({ title: '离开当前页面？', message: '未保存的修改会丢失。', confirmLabel: '放弃修改' })) return
      markDirty(false)
    }
    if (next) setRequest(next)
    if (target !== page) setNotice('')
    setPage(target)
    main.current?.scrollTo({ top: 0 })
  }
  const go = (target: Page) => void navigate(target)
  const chat: OpenChat = request => void navigate('chat', request)
  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(''), 3800)
    return () => window.clearTimeout(timer)
  }, [notice])
  const today = new Date(data.today + 'T00:00:00Z').toLocaleDateString('zh-CN', {
    month: 'long', day: 'numeric', weekday: 'long', timeZone: 'UTC',
  })
  const counts: Partial<Record<Page, number>> = {
    chat: data.approvals.data?.length, profile: data.preferences.data?.candidates.length,
    plans: data.plans.data?.filter(item => item.status === 'pending').length,
  }
  return <div className="care-shell">
    <aside className="care-sidebar">
      <div className="care-brand"><span><HeartPulse size={23}/></span>
        <div><strong>慢病管理</strong><small>EverwellAgent</small></div></div>
      <select className="care-mobile-nav" aria-label="慢病管理导航" value={page} onChange={e => go(e.target.value as Page)}>
        {pages.map(([key, title]) => <option value={key} key={key}>
          {title}{counts[key] ? `（${counts[key]}）` : ''}
        </option>)}
      </select>
      <nav aria-label="慢病管理导航">{pages.map(([key, title, Icon]) =>
        <button key={key} aria-label={title} aria-current={key === page ? 'page' : undefined} onClick={() => go(key)}>
          <Icon size={18}/>{title}{!!counts[key] && <span>{counts[key]}</span>}</button>)}</nav>
      <WorkspaceSwitch busy={!!ongoing || !!approval} dirty={dirty || draft}/>
    </aside>
    <main ref={main} className={page === 'chat' ? 'care-main care-chat-main' : 'care-main'}>
      <div className="care-body">
        <header className="care-header">
          <div><h1>{pages.find(item => item[0] === page)?.[1]}</h1><small>{today} · {data.timezone}</small></div>
          <div className="care-tools">
            <span role="status" className={data.connected ? 'care-online' : 'care-offline'}>
              {data.connected ? '本机已连接' : '正在连接本机…'}</span>
            <button className="primary" disabled={!data.connected || !data.profile.data}
              onClick={() => setEntry({ metric: 'blood_pressure' })}><Plus size={18}/>记录指标</button>
          </div>
        </header>
        {!data.connected && <p className="care-alert">请确认本机服务正在运行。重新连接后会刷新数据。</p>}
        {approval && <button className="care-link-row" onClick={() => chat({ conversation: approval.conversation_id || undefined })}>
          有操作需要你的确认，查看原对话<ChevronRight size={16}/></button>}
        <Problem error={data.approvals.error} retry={data.approvals.refetch}/>
        {page === 'today' && <Today data={data} open={setEntry} go={go} chat={chat} notify={setNotice}/>}
        {page === 'records' && <Records data={data} open={setEntry} notify={setNotice}/>}
        {page === 'plans' && <Plans data={data} chat={chat} notify={setNotice}/>}
        {page === 'guides' && <Guides connected={data.connected}/>}
        {page === 'profile' && <ProfilePage data={data} notify={setNotice} go={go} dirty={markDirty} chat={chat}/>}
        {page === 'settings' && <ModelSettings data={data} notify={setNotice} dirty={markDirty}/>}
        <Chat data={data} open={page === 'chat'} request={request} go={go} notify={setNotice} onDraft={setDraft}/>
      </div>
    </main>
    {entry && <EntryDialog entry={entry} timezone={data.timezone} close={() => setEntry(null)}
      notify={setNotice} connected={data.connected}/>}
    {notice && <div className="care-notice" role="status"><Check size={16}/>{notice}
      <button aria-label="关闭提示" onClick={() => setNotice('')}><X size={15}/></button></div>}
  </div>
}

export default function CareApp() {
  return <ConfirmProvider><CareWorkspace/></ConfirmProvider>
}
