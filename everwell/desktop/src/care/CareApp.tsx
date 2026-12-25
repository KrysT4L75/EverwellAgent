import { useEffect, useRef, useState } from 'react'
import { Activity, ArrowLeft, Bell, BookOpen, Check, ChevronRight, ClipboardList, PanelRightClose,
  Plus, UserRound, X, type LucideIcon } from 'lucide-react'
import type { View } from '../App'
import type { Approval, Run } from '../types'
import { useConfirmAction } from '../ConfirmDialog'
import { useCareData, useSummary, type CareData } from './queries'
import { localStamp, metricGroup, readingValue, type Notify, type OpenChat, type Page, type Plan } from './data'
import { Load, Problem } from './Common'
import Chat from './Chat'
import Records, { EntryDialog, type Entry } from './Records'
import Plans, { Checkin, checkinPrompt, planPrompt, stepState } from './Plans'
import Guides from './Guides'
import ProfilePage, { ModelSettings } from './Profile'
import { AddMedication, DoseLine, MedicationPanel, useMedication, type Meds } from './Medication'
import type { MedicationDraft } from './channel'
import './care.css'

export type ChatAction = { conversation?: string, mode?: 'normal' | 'plan' }
export type Navigation = {
  active: boolean, tools: [View, string, LucideIcon][], openTool(view: View): void, openCommands(): void,
  approvals: Approval[], generalRuns: Run[], action?: ChatAction, openRun(id: string): void
}
const labels: Record<Page, string> = {
  today: '我的健康', plans: '我的计划', records: '指标记录', guides: '指南查询', profile: '档案与偏好',
  medication: '用药提醒', settings: '模型设置',
}

type SummaryProps = {
  data: CareData, meds: Meds, go(page: Page): void, chat: OpenChat, open(entry: Entry): void, add(): void, notify: Notify
}
function Today({ data, meds, go, chat, open, add, notify }: SummaryProps) {
  const summary = useSummary(data, 7)
  const profile = data.profile.data
  const readings = summary.data?.records || []
  const active = data.plans.data?.filter(p => p.status === 'active') || []
  const idea = checkinPrompt(active, data.today)
  const dismissKey = 'everwell:checkin:' + (idea?.id || '')
  const [dismissed, dismiss] = useState('')
  const hidden = () => {
    try { return localStorage.getItem(dismissKey) === data.today } catch { return false }
  }
  const mute = () => {
    dismiss(dismissKey + data.today)
    try { localStorage.setItem(dismissKey, data.today) } catch { /* Session only */ }
  }
  const pending = data.plans.data?.filter(p => p.status === 'pending') || []
  const steps = active.flatMap(plan => plan.steps.filter(step => step.title.includes(data.today)).map(step => ({ plan, step })))
  const [editing, setEditing] = useState<{ plan: Plan, step: Plan['steps'][number] }>()
  const medicines = (meds.query.data?.items || []).filter(row => row.state === 'active')
  const next = [...medicines].sort((a,b) => Number(!!a.result) - Number(!!b.result) ||
    a.first_day.localeCompare(data.today) - b.first_day.localeCompare(data.today) || a.clock.localeCompare(b.clock))
  const date = new Date(data.today + 'T00:00:00Z').toLocaleDateString('zh-CN', {
    month: 'long', day: 'numeric', weekday: 'long', timeZone: 'UTC',
  })
  const preferences = data.preferences.data?.candidates.length || 0
  return <div className="ew-today">
    <div className="ew-person">
      <div className="care-line"><small>{date}</small>
        <button onClick={() => go('profile')} className="ew-link"><UserRound size={14}/>{preferences ? '待确认偏好 ' + preferences : '健康档案'}</button>
      </div>
      <Load query={data.profile}/>
      {!!profile?.conditions.length && <h3>{profile.conditions.join(' · ')}</h3>}
      {!!profile?.goals.length && <ul aria-label="我的管理安排">{profile.goals.map(goal => <li key={goal}>{goal}</li>)}</ul>}
    </div>
    <section>
      <button className="ew-section" onClick={() => go('plans')}><ClipboardList size={17}/>我的计划<ChevronRight size={15}/></button>
      <Load query={data.plans}/>
      {pending.length > 0 && <button className="ew-link" onClick={() => go('plans')}>有 {pending.length} 份计划待确认</button>}
      {steps.slice(0,3).map(({plan,step}) => {
        const state = stepState(step, data.today)
        return <div className="ew-step" key={plan.id+step.id}>
          <span>{step.title.replace(data.today,'').trim()}</span>
          <button onClick={() => setEditing({plan,step})}>{state.observed ? state.label : '打卡'}</button>
        </div>
      })}
      {idea && !hidden() && dismissed !== dismissKey + data.today &&
        <div className="care-line">
          <button className="ew-link" title={idea.prompt} onClick={()=>chat(idea)}>{idea.label}</button>
          <button className="care-quiet" aria-label="今天不再提示" title="今天不再提示" onClick={mute}><X size={14}/></button>
        </div>}
      {steps.length > 3 && <button className="ew-link" onClick={() => go('plans')}>还有 {steps.length - 3} 项</button>}
      {!!active.length && !steps.length && <p>{active[0].title}</p>}
      {!!active.length && <button className="ew-link" onClick={() => go('plans')}>查看进度与复盘</button>}
      {!pending.length && !active.length && data.plans.data &&
        <button className="ew-link" onClick={() => chat({ plan: true, prompt: planPrompt })}><Plus size={14}/>一起制定本周计划</button>}
    </section>
    <section>
      <button className="ew-section" onClick={() => go('medication')}><Bell size={17}/>用药提醒<ChevronRight size={15}/></button>
      <Load query={meds.query}/>
      {next.slice(0,2).map(item => item.first_day > data.today
        ? <p key={item.id}>{item.first_day} {item.clock} · {item.label}</p>
        : <DoseLine key={item.id} {...{item,meds}} compact/>)}
      <Problem error={meds.update.error}/>
      {next.length > 2 && <button className="ew-link" onClick={() => go('medication')}>查看全部 {next.length} 项</button>}
      <button className="ew-link" onClick={add} disabled={!profile}><Plus size={14}/>添加提醒</button>
    </section>
    <section>
      <button className="ew-section" onClick={() => go('records')}><Activity size={17}/>指标记录<ChevronRight size={15}/></button>
      <Load query={summary}/>
      {readings.slice(0,3).map(record => <button className="ew-measure" key={record.id}
        onClick={() => open({ metric: record.metric, original: record })}>
        <span>{metricGroup(record.metric,record.context)}{localStamp(data.timezone, record.measured_at).slice(0,10) !== data.today &&
          <small>{localStamp(data.timezone,record.measured_at).slice(5,10)}</small>}</span>
        <b>{readingValue(record)}{record.metric === 'blood_pressure' && record.heart_rate != null &&
          <small>心率 {record.heart_rate} bpm</small>}</b></button>)}
      <div className="care-line">
        <button className="ew-link" onClick={() => open({metric:'blood_pressure'})} disabled={!profile}><Plus size={14}/>记录指标</button>
        <button className="ew-link" onClick={() => go('records')}>趋势与复诊单</button>
      </div>
    </section>
    <section><button className="ew-section" onClick={() => go('guides')}><BookOpen size={17}/>指南查询<ChevronRight size={15}/></button></section>
    {editing && <Checkin {...editing} notify={notify} close={() => setEditing(undefined)}/>}
  </div>
}

function railHidden() {
  try { return localStorage.getItem('everwell:rail-hidden') === 'true' } catch { return false }
}

export default function CareApp(nav: Navigation) {
  const data = useCareData()
  const meds = useMedication(data)
  const [page, setPage] = useState<Page>('today')
  const [request, setRequest] = useState<Parameters<OpenChat>[0]>()
  const [entry, setEntry] = useState<Entry>()
  const [medicine, setMedicine] = useState<MedicationDraft>()
  const [notice, setNotice] = useState('')
  const [open, setOpen] = useState(() => window.innerWidth >= 960 && !railHidden())
  const dirty = useRef(false)
  const confirm = useConfirmAction()
  const side = useRef<HTMLElement>(null)
  const navigate = async (target: Page) => {
    if (page !== target && dirty.current) {
      if (!await confirm({ title: '放弃未保存的修改？', message: '关闭后需要重新填写。', confirmLabel: '放弃修改' })) return
      dirty.current = false
    }
    setPage(target)
    setOpen(true)
    side.current?.scrollTo({ top: 0 })
  }
  const go = (target: Page) => void navigate(target)
  const chat: OpenChat = request => {
    setRequest({ ...request })
    if (window.innerWidth < 960) setOpen(false)
  }
  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(''), 3500)
    return () => window.clearTimeout(timer)
  }, [notice])
  useEffect(() => {
    const media = window.matchMedia('(min-width: 960px)')
    const resize = () => setOpen(media.matches && !railHidden())
    media.addEventListener('change', resize)
    return () => media.removeEventListener('change', resize)
  }, [])
  const add = () => setMedicine({ label: '', clock: '', repeat: 'daily', first_day: data.today })
  const [origin, setOrigin] = useState<(() => void) | null>(null)
  const markDirty = (value: boolean) => { dirty.current = value }
  const toggle = () => {
    if (window.innerWidth >= 960) {
      try { localStorage.setItem('everwell:rail-hidden', String(open)) } catch { /* Private window. */ }
    }
    setOpen(!open)
  }
  const close = toggle
  const approval = data.approvals.data?.[0]
  return <div className="care-shell" hidden={!nav.active}>
    <Chat {...{nav,data,request,go,toggle,open}} notify={setNotice}
      promptMedication={(draft, clear) => { setOrigin(() => clear); setMedicine(draft) }}
      due={meds.pending.length} />
    {open && <button aria-label="收起右栏" className="ew-overlay" onClick={close}/>}
    <aside hidden={!open} aria-label="个人健康管理" className={'ew-panel' + (page === 'today' ? '' : ' detail')}
      onKeyDown={e => { if (e.key === 'Escape' && !document.querySelector('dialog[open]')) close() }}>
      <header className="ew-panel-head">
        {page !== 'today' && <button aria-label="返回健康概览" onClick={() => go('today')}><ArrowLeft size={17}/></button>}
        <h2>{labels[page]}</h2>
        {page === 'records' && <button onClick={() => setEntry({metric:'blood_pressure'})}><Plus size={14}/>记录指标</button>}
        <button title="收起健康栏" aria-label="收起健康栏" onClick={close}><PanelRightClose size={17}/></button>
      </header>
      <section className="ew-panel-body" ref={side} key={page}>
        {!data.connected && <p role="status">正在连接本机…</p>}
        {approval && <button className="care-link-row" onClick={() => chat({conversation:approval.conversation_id || undefined})}>
          查看待确认操作<ChevronRight size={15}/></button>}
        {page === 'today' && <Today {...{data, meds, go, chat, add}} open={setEntry} notify={setNotice}/>}
        {page === 'medication' && <MedicationPanel {...{meds,add}}/>}
        {page === 'records' && <Records data={data} open={setEntry} notify={setNotice}/>}
        {page === 'plans' && <Plans data={data} chat={chat} notify={setNotice}/>}
        {page === 'guides' && <Guides connected={data.connected}/>}
        {page === 'profile' && <ProfilePage data={data} notify={setNotice} go={go} dirty={markDirty} chat={chat}/>}
        {page === 'settings' && <ModelSettings data={data} notify={setNotice} dirty={markDirty}/>}
      </section>
    </aside>
    {entry && <EntryDialog entry={entry} timezone={data.timezone} close={() => setEntry(undefined)}
      notify={setNotice} connected={data.connected}/>}
    {medicine && <AddMedication draft={medicine} timezone={data.timezone} notify={setNotice}
      close={() => { setMedicine(undefined);setOrigin(null) }}
      saved={() => {
        setMedicine(undefined);origin?.();setOrigin(null)
        if (!dirty.current) go('medication')
      }}/>}
    {notice && <div className="care-notice" role="status"><Check size={16}/>{notice}
      <button aria-label="关闭提示" onClick={() => setNotice('')}><X size={15}/></button></div>}
  </div>
}
