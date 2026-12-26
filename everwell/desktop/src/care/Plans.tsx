import { useEffect, useRef, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { CalendarClock, Check, ListChecks, MessageSquareText, Minus, Pencil } from 'lucide-react'
import { useConfirmAction } from '../ConfirmDialog'
import { careRpc as rpc } from '../rpc'
import { PreferenceCard } from './PreferenceCard'
import { Dialog, Load, Problem } from './Common'
import { formatStamp, localStamp, type Notify, type OpenChat, type Plan, type Review } from './data'
import { useInvalidate, type CareData } from './queries'

const planStatus: Record<string, string> = {
  active: '进行中', blocked: '暂时受阻', completed: '已结束', pending: '待确认', cancelled: '已取消',
}
const stepStatus: Record<string, string> = {
  completed: '已完成', skipped: '明确跳过', in_progress: '进行中', blocked: '暂时受阻', pending: '未打卡',
}
export const planPrompt = '请先了解我的目标和可用时间，再和我一起制定一个从今天开始的七天记录计划，每天列出日期。先给我确认，暂不设置提醒。'

export function Progress({ plan }: { plan: Plan }) {
  const done = plan.steps.filter(step => step.status === 'completed').length
  const skipped = plan.steps.filter(step => step.status === 'skipped').length
  if (!plan.steps.length) return null
  return <div className="care-progress">
    <progress aria-label="计划已完成步骤" value={done} max={plan.steps.length}/>
    <small>已完成 {done} / {plan.steps.length} 步 · 跳过 {skipped} 步</small>
  </div>
}

export function PlanDecision({ plan, notify }: { plan: Plan, notify: Notify }) {
  const invalidate = useInvalidate()
  const decision = useMutation({
    mutationFn: (accept: boolean) => rpc.call(accept ? 'task.plan_accept' : 'task.plan_reject', { task_id: plan.id }),
    onSuccess: (_, accepted) => {
      void invalidate('plans')
      notify(accepted ? '计划已接受。可到「我的计划」打卡或单独安排复盘。' : '已退回这份计划。')
    },
  })
  return <article className="care-panel care-decision">
    <header className="care-line"><h3>{plan.title}</h3><span className="care-tag">待确认</span></header>
    {plan.goal && <p>{plan.goal}</p>}
    {plan.description && plan.description !== plan.goal && <p>{plan.description}</p>}
    <ol>{plan.steps.map(step => <li key={step.id}><strong>{step.title}</strong>
      {step.description && <small>{step.description}</small>}</li>)}</ol>
    {plan.constraints?.length ? <p>约定 · {plan.constraints.join('、')}</p> : null}
    {plan.success_criteria?.length ? <p>完成标准 · {plan.success_criteria.join('、')}</p> : null}
    <p className="care-muted">接受后可以打卡。定时复盘需要单独安排。</p>
    <Problem error={decision.error}/>
    <footer className="care-actions">
      <button disabled={decision.isPending || decision.isSuccess} onClick={() => decision.mutate(false)}>退回计划</button>
      <button className="primary" disabled={decision.isPending || decision.isSuccess}
        onClick={() => decision.mutate(true)}>接受计划</button>
    </footer>
  </article>
}

type Step = Plan['steps'][number]
type StepAction = 'completed' | 'skipped' | 'pending'

export function stepState(step: Step, today: string) {
  const date = step.title.match(/\d{4}-\d{2}-\d{2}/)?.[0]
  const future = !!date && date > today
  const observed = step.status === 'completed' || step.status === 'skipped'
  const pending = future ? '未到期' : date && date < today ? '未记录' : '未打卡'
  return {
    label: step.status === 'pending' ? pending : stepStatus[step.status] || pending,
    editable: !!date && !future,
    observed,
  }
}

// Use observed steps only. A missing entry does not mean that a measurement was missed.
export function checkinPrompt(plans: Plan[], today: string) {
  for (const plan of plans) {
    if (plan.status !== 'active' || !plan.steps.length) continue
    const dates = plan.steps.map(s => s.title.match(/\d{4}-\d\d-\d\d/)?.[0] || '')
    const ended = dates.every((d,i) => d && (d < today || d === today && stepState(plan.steps[i],today).observed))
    const gaps = plan.steps.filter((s,i) => dates[i] && dates[i] < today && !stepState(s,today).observed)
    if (!ended && !gaps.length) continue
    const done = plan.steps.filter(s=>s.status === 'completed').length
    return {
      id: plan.id, conversation: plan.owner_conversation_id || undefined,
      label: ended ? `完成 ${done} / ${plan.steps.length} 项，一起回顾` : `有 ${gaps.length} 项还没登记，查看安排`,
      prompt: ended
        ? `请回顾我的「${plan.title}」计划，列出完成、明确跳过、未登记的日期，给一个下次更容易坚持的办法。只读不写。`
        : `帮我查「${plan.title}」哪些日期还没登记，今天还有什么安排？没登记不代表没做，先不用改记录。`,
    }
  }
}

export function reviewState(item: Pick<Review, 'status' | 'last_run_status'>) {
  if (item.status === 'active') return '已安排'
  if (item.status === 'paused') return '已暂停'
  const labels: Record<string, string> = {
    pending: '等待复盘', running: '复盘中', completed: '复盘已完成',
    failed: '复盘失败', cancelled: '复盘已取消', interrupted: '复盘已中断',
  }
  return labels[item.last_run_status || (item.status === 'completed' ? '' : item.status)] || '待核对复盘结果'
}

export function Checkin({ plan, step, notify, close }: {
  plan: Plan, step: Step, notify: Notify, close(): void
}) {
  const [status, setStatus] = useState<StepAction>(step.status === 'skipped' ? 'skipped' : 'completed')
  const [result, setResult] = useState(typeof step.result === 'string' && !['已完成', '用户明确跳过'].includes(step.result) ? step.result : '')
  const invalidate = useInvalidate()
  const save = useMutation({
    mutationFn: () => rpc.call('care.checkin', {
      task_id: plan.id, step_id: step.id, status, result: status === 'pending' ? '' : result.trim(),
    }),
    onSuccess: () => {
      close()
      void invalidate('plans')
      notify(status === 'pending' ? '这一步已恢复为未打卡。' : '计划进度已更新。')
    },
  })
  return <Dialog title="步骤打卡" close={close} busy={save.isPending}>
    <form onSubmit={e => { e.preventDefault(); if (!save.isPending) save.mutate() }}>
      <h3>{step.title}</h3>
      {step.description && <p>{step.description}</p>}
      <p className="care-muted">这里只更新计划进度。血压等测量数值请用「记录指标」单独保存。</p>
      <fieldset className="care-tabs" disabled={save.isPending}>
        {(['completed', 'skipped', 'pending'] as const).map(value =>
          <button type="button" aria-pressed={status === value} key={value}
            onClick={() => setStatus(value)}>{value === 'pending' ? '撤销打卡' : stepStatus[value]}</button>)}
      </fieldset>
      {status === 'pending' ? <p>保存后会清除这一步的打卡结果和备注。</p> :
        <label>打卡备注（选填）<textarea rows={3} maxLength={500} value={result}
          placeholder="记录完成的情况，或这次跳过的原因" onChange={e => setResult(e.target.value)}/></label>}
      <Problem error={save.error}/>
      <footer className="care-actions"><button type="button" onClick={close} disabled={save.isPending}>取消</button>
        <button className="primary" type="submit" disabled={save.isPending}>保存进度</button></footer>
    </form>
  </Dialog>
}

function ScheduleReview({ plan, notify }: { plan: Plan, notify: Notify }) {
  const [when, setWhen] = useState('')
  const confirm = useConfirmAction()
  const invalidate = useInvalidate()
  const systemZone = Intl.DateTimeFormat().resolvedOptions().timeZone
  const schedule = useMutation({
    mutationFn: (run_at: string) => rpc.call<{ automation: Review, duplicate: boolean }>(
      'care.review.schedule', { task_id: plan.id, run_at }),
    onSuccess: response => {
      setWhen('')
      void invalidate('reviews')
      notify(response.duplicate ? '已有这次复盘安排，没有重复创建。' : '已安排一次复盘。')
    },
  })
  const submit = async () => {
    const instant = new Date(when)
    if (!Number.isFinite(instant.getTime()) || instant <= new Date()) return
    const yes = await confirm({
      title: '确认安排一次复盘？', confirmLabel: '确认安排',
      message: `将于 ${formatStamp(instant.toISOString(), systemZone)}（${systemZone}）在原对话复盘「${plan.title}」。届时会向 DeepSeek 发送相关健康上下文并消耗 API 额度。请保持本机服务运行。`,
    })
    if (yes) schedule.mutate(instant.toISOString())
  }
  const valid = when && new Date(when) > new Date() && localStamp(systemZone, new Date(when)) === when
  return <details className="care-disclosure">
    <summary><CalendarClock size={16}/>安排一次复盘</summary>
    <form onSubmit={e => { e.preventDefault(); if (valid && !schedule.isPending) void submit() }}>
      <label>本机时间 · {systemZone}<input type="datetime-local" required min={localStamp(systemZone)}
        value={when} onChange={e => setWhen(e.target.value)}/></label>
      {when && !valid && <p>请选择有效的未来时间。</p>}
      <p className="care-muted">届时需保持本机服务运行并联网。复盘将调用 DeepSeek，结果会留在原对话。</p>
      <button type="submit" disabled={!valid || schedule.isPending}>核对复盘时间</button>
      <Problem error={schedule.error}/>
    </form>
  </details>
}

function Reviews({ data, notify, chat }: { data: CareData, notify: Notify, chat: OpenChat }) {
  const confirm = useConfirmAction()
  const invalidate = useInvalidate()
  const remove = useMutation({
    mutationFn: (id: string) => rpc.call('automation.cancel', { automation_id: id }),
    onSuccess: () => {
      void invalidate('reviews')
      notify('已取消这次安排，计划进度未变。')
    },
  })
  const reviews = data.reviews.data?.filter(item => item.status !== 'cancelled') || []
  if (!reviews.length) return <Load query={data.reviews}/>
  return <section className="care-panel"><h2>复盘与提醒</h2>
    {reviews.map(item => <div className="care-line care-review" key={item.id}>
      <div><h3>{item.title}</h3>
        <small>{reviewState(item)}
          {' · '}{item.next_run_at || item.last_run_at ?
            formatStamp(item.next_run_at || item.last_run_at!, data.timezone) : '—'} {data.timezone}</small></div>
      <div className="care-tools">
        {item.conversation_id && <button onClick={() => chat({ conversation: item.conversation_id })}>打开对话</button>}
        {['active', 'paused'].includes(item.status) && <button disabled={remove.isPending} onClick={async () => {
          if (await confirm({ title: '取消这次安排？', message: `将停止「${item.title}」，已有记录和计划保持不变。`,
            confirmLabel: '确认取消', destructive: true })) remove.mutate(item.id)
        }}>取消安排</button>}
      </div>
    </div>)}
    <Problem error={remove.error}/>
  </section>
}

const slots = ['起床后', '早饭后', '上午', '午饭后', '午休', '下午', '晚饭后', '晚上', '睡前']
const topics = { diet: '饮食', blood_pressure: '血压', glucose: '血糖', weight: '体重', activity: '运动' }

function QuickPlan({ notify }: { notify: Notify }) {
  const [topic, setTopic] = useState('diet')
  const [slot, setSlot] = useState('')
  const [days, setDays] = useState(3)
  const invalidate = useInvalidate()
  const draft = useMutation({
    mutationFn: () => rpc.call('care.plan.draft', { topic, slot, days }),
    onSuccess: async () => {
      setSlot('')
      await invalidate('plans', 'conversations')
      notify('草稿已生成，请核对每天的安排。')
    },
  })
  return <details className="ew-quick-plan">
    <summary>快速制定记录计划</summary>
    <p className="care-muted">从今天开始，只安排整理记录的时间。无需联网。</p>
    <form onSubmit={e => { e.preventDefault(); if (!draft.isPending) draft.mutate() }}>
      <fieldset disabled={draft.isPending}>
        <div className="ew-quick-fields">
          <label>记录项目<select value={topic} onChange={e => setTopic(e.target.value)}>
            {Object.entries(topics).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
          </select></label>
          <label>持续时间<select value={days} onChange={e => setDays(Number(e.target.value))}>
            <option value="3">3 天</option><option value="7">7 天</option>
          </select></label>
        </div>
        <label>记录时段<select value={slot} onChange={e => setSlot(e.target.value)}>
          <option value="">按偏好安排，未设置时留空</option>
          {slots.map(s => <option key={s}>{s}</option>)}
        </select></label>
        <button className="primary" type="submit">生成待确认计划</button>
      </fieldset>
      <Problem error={draft.error}/>
    </form>
  </details>
}

function Reschedule({ step, plan, notify, close }: { step: Step, plan: Plan, notify: Notify, close(): void }) {
  const [slot, setSlot] = useState(step.editable_slot || '')
  const invalidate = useInvalidate()
  const save = useMutation({
    mutationFn: () => rpc.call('care.plan.reschedule', {
      task_id: plan.id, step_id: step.id, expected_title: step.title, slot,
    }),
    onSuccess: async () => {
      await invalidate('plans', 'preferences')
      close()
      notify('已调整这一天的记录时段。')
    },
    onError: () => invalidate('plans'),
  })
  return <Dialog title="调整记录时段" close={close} busy={save.isPending}>
    <h3>{step.title}</h3>
    <label>改到<select value={slot} onChange={e => setSlot(e.target.value)}>
      <option disabled value="">选择时段</option>
      {slots.map(s => <option key={s}>{s}</option>)}
    </select></label>
    <p className="care-muted">只改这一步，保留其他日期和长期偏好。</p>
    <Problem error={save.error}/>
    <footer className="care-actions">
      <button disabled={save.isPending} onClick={close}>取消</button>
      <button className="primary" disabled={!slot || slot === step.editable_slot || save.isPending}
        onClick={() => save.mutate()}>只改这一天</button>
    </footer>
  </Dialog>
}

function PlanCard({ plan, notify, chat, configured, today }: {
  plan: Plan, notify: Notify, chat: OpenChat, configured: boolean, today: string
}) {
  const [editing, setEditing] = useState<Step | null>(null)
  const [moving, setMoving] = useState<Step | null>(null)
  const confirm = useConfirmAction()
  const invalidate = useInvalidate()
  const finish = useMutation({
    mutationFn: () => rpc.call('care.plan.finish', { task_id: plan.id }),
    onSuccess: () => {
      void invalidate('plans')
      notify('计划已结束，可在历史计划中查看或复盘。')
    },
  })
  const active = plan.status === 'active'
  const conversation = plan.owner_conversation_id
  if (plan.status === 'pending') return <PlanDecision plan={plan} notify={notify}/>
  return <article className="care-panel">
    <header className="care-line"><h3>{plan.title}</h3><span className="care-tag">{planStatus[plan.status]}</span></header>
    {plan.goal && <p>{plan.goal}</p>}
    <Progress plan={plan}/>
    {plan.steps.map(step => {
      const { editable, observed, label } = stepState(step, today)
      return <div className="care-step" key={step.id}>
        <span className={`care-step-status ${step.status}`}>
          {step.status === 'completed' ? <Check size={15}/> : observed ? <Minus size={15}/> : null}
          {label}</span>
        <div><strong>{step.title}</strong>
          {step.description && <small>{step.description}</small>}
          {typeof step.result === 'string' && step.result && <p>{step.result}</p>}</div>
        {active && <div className="ew-step-actions">
          {!observed && step.editable_slot !== undefined && (step.title.match(/\d{4}-\d\d-\d\d/)?.[0] || '') >= today &&
            <button className="care-quiet" onClick={() => setMoving(step)}>调时段</button>}
          {editable && <button className="care-quiet" onClick={() => setEditing(step)}>
            {observed ? <><Pencil size={14}/>更正</> : '打卡'}</button>}
        </div>}
      </div>
    })}
    <footer className="care-tools">
      {conversation && <><button onClick={() => chat({ conversation })}><MessageSquareText size={16}/>返回原对话</button>
      <button onClick={() => chat({ conversation,
        prompt: `请复盘原对话中的「${plan.title}」，按已完成、明确跳过、到期未记录和未到期分别列出。请先和我确认下一步，不要自动修改计划。`,
      })}>现在复盘</button></>}
      {active && <button disabled={finish.isPending} onClick={async () => {
        if (await confirm({ title: '结束这份计划？', message: '计划将移到历史，不再接受打卡。未处理的步骤保持原样，仍可在原对话复盘。',
          confirmLabel: '确认结束' })) finish.mutate()
      }}>结束计划</button>}
    </footer>
    <Problem error={finish.error}/>
    {active && configured && conversation && <ScheduleReview plan={plan} notify={notify}/>}
    {moving && <Reschedule plan={plan} step={moving} notify={notify} close={() => setMoving(null)}/>}
    {editing && <Checkin plan={plan} step={editing} notify={notify} close={() => setEditing(null)}/>}
  </article>
}

export default function Plans({ data, chat, notify }: { data: CareData, chat: OpenChat, notify: Notify }) {
  const plans = data.plans.data || []
  const active = plans.filter(plan => ['pending', 'active', 'blocked'].includes(plan.status))
  const suggestion = data.preferences.data?.candidates.find(item => item.preference?.origin === 'plan_edits')
  const proposal = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (suggestion) proposal.current?.scrollIntoView({ block: 'nearest' })
  }, [suggestion?.id])
  const previous = plans.filter(plan => plan.status === 'completed')
  return <div className="care-stack">
    <div className="care-line"><p className="care-muted">先确认计划，再按步骤打卡。需要时可以回到原对话复盘。</p>
      <button onClick={() => chat({ plan: true, prompt: planPrompt })}><ListChecks size={17}/>制定计划</button></div>
    {suggestion && <div ref={proposal}><PreferenceCard item={suggestion} key={suggestion.id + suggestion.revision} notify={notify}
      previous={data.preferences.data?.active.find(item => item.id === suggestion.supersedes_id)}/></div>}
    <QuickPlan notify={notify}/>
    <Load query={data.plans}/>
    {data.plans.data && !active.length && <section className="care-panel">
      <h2>暂时没有进行中的计划</h2><p>可以从一周的记录计划开始，和助手商量适合自己的安排。</p>
    </section>}
    {active.map(plan => <PlanCard key={plan.id} {...{ plan, notify, chat }} today={data.today} configured={!!data.model.data?.configured}/>)}
    <Reviews {...{ data, notify, chat }}/>
    {!!previous.length && <details className="care-disclosure">
      <summary>历史计划（{previous.length}）</summary>
      <div className="care-stack">{previous.map(plan => <PlanCard key={plan.id} {...{ plan, notify, chat }} today={data.today} configured={false}/>)}</div>
    </details>}
  </div>
}
