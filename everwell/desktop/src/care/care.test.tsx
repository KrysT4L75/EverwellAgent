import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { PreferenceCard, rationale } from './PreferenceCard'
import type { Message } from '../types'
import { Reply, visibleMessages } from './Chat'
import { DailyTrend, visitParams } from './Records'
import { checkinPrompt, reviewState, stepState } from './Plans'
import { sourceUrl } from './Guides'
import {
  canApprove, threadPreferences, draftFor, localStamp, metricKeys, metrics, readingPayload, readingText,
  type Candidate, type Group, type Plan, type Reading,
} from './data'

const day = '2026-12-24'
const zone = 'Asia/Shanghai'

describe('care measurement form', () => {
  it('requires an explicit glucose context, preserves its unit and rejects an empty value', () => {
    const glucose = draftFor('glucose', day)
    expect(glucose.context).toBe('')
    expect(() => readingPayload(glucose, zone, 'id')).toThrow(/场景/)
    glucose.context = 'fasting'
    expect(() => readingPayload(glucose, zone, 'id')).toThrow(/数值/)
    const payload = readingPayload({ ...glucose, unit: 'mg/dL', value: '91' }, zone, 'id')
    expect(payload).toEqual({ metric: 'glucose', measured_at: day, context: 'fasting', unit: 'mg/dL',
      value: 91, note: '', timezone: zone, request_id: 'id' })
  })

  it('sends a paired blood pressure reading without a synthetic scalar', () => {
    const bp = { ...draftFor('blood_pressure', day), systolic: '116', diastolic: '73' }
    const payload = readingPayload(bp, zone, 'request-a')
    expect(payload).toMatchObject({ systolic: 116, diastolic: 73, unit: 'mmHg', context: 'home' })
    expect(payload).not.toHaveProperty('value')
    expect(payload).not.toHaveProperty('heart_rate')
    expect(() => readingPayload({ ...bp, systolic: '' }, zone, 'id')).toThrow()
  })

  it('preserves timestamp precision during correction and can clear an attached heart rate', () => {
    const original: Reading = {
      id: 'original', metric: 'blood_pressure', systolic: 116, diastolic: 73, heart_rate: 65,
      unit: 'mmHg', context: 'clinic', timezone: zone, measured_at: day + 'T12:33:40.123456+08:00',
    }
    const draft = draftFor(original.metric, localStamp(zone, original.measured_at), original)
    expect(readingText(original)).toBe('116 / 73 mmHg · 心率 65 bpm')
    const payload = readingPayload({ ...draft, heart_rate: '', systolic: '118' }, zone, 'id', original)
    expect(payload).toMatchObject({
      record_id: 'original', systolic: 118, diastolic: 73, heart_rate: null,
      context: 'clinic', measured_at: original.measured_at, request_id: 'id',
    })
    expect(() => readingPayload(draftFor('weight', day), zone, 'id', original)).toThrow(/更换指标/)
  })

  it('supports all native units without converting or carrying over the previous metric', () => {
    expect(metricKeys).toHaveLength(9)
    for (const metric of metricKeys.filter(metric => metric !== 'blood_pressure')) {
      for (const unit of metrics[metric].units) {
        const draft = { ...draftFor(metric, day), context: metrics[metric].contexts[0], value: '4.75', unit }
        const result = readingPayload(draft, zone, 'id')
        expect(result).toMatchObject({ metric, unit, value: 4.75 })
        expect(result).not.toHaveProperty('systolic')
      }
    }
  })

  it('uses the profile timezone for instants and leaves date-only entries unchanged', () => {
    expect(localStamp(zone, '2026-12-23T16:05:00Z')).toBe('2026-12-24T00:05')
    expect(localStamp('America/Los_Angeles', day)).toBe(day)
  })
})

describe('care trends', () => {
  it('uses the displayed dates and metric for the visit report without forwarding individual readings', () => {
    const range = { start_date: '2026-12-18', end_date: day, timezone: zone, records: ['private'] }
    expect(visitParams(range, '')).toEqual({ start_date: range.start_date, end_date: day, timezone: zone })
    expect(visitParams(range, 'glucose')).toEqual({
      start_date: range.start_date, end_date: day, timezone: zone, metric: 'glucose',
    })
  })
  it('leaves gaps in a series, labels missing days, and never connects across a missing measurement', () => {
    const daily = [4.1, null, 6.2, 5.5, null, null, null].map((mean, i) => ({
      date: '2026-12-' + (18 + i), count: mean === null ? 0 : 1, mean, weekday: '周四',
    }))
    const group: Group = {
      metric: 'glucose', unit: 'mmol/L', context: 'postprandial', count: 3, days_recorded: 3, daily,
      missing_days: daily.filter(row => !row.count).map(row => row.date), mean: 5.27, change: 1.4,
      previous_mean: null, change_vs_previous: null,
    }
    const html = renderToStaticMarkup(<DailyTrend group={group}/>)
    expect(html).toContain('血糖 · 餐后')
    expect(html).toContain('4 天无记录')
    expect(html).toContain('上期无可比数据')
    expect(html.match(/<circle /g)).toHaveLength(3)
    expect(html.match(/<line [^>]*stroke="currentColor" stroke-width="2"/g)).toHaveLength(1)
    expect(html.match(/<td>无记录<\/td>/g)).toHaveLength(4)
  })
})

describe('care plans and consent', () => {
  it('distinguishes future, unrecorded and explicitly skipped steps', () => {
    const step = (date: string, status = 'pending') => stepState({ id: 's1', status, title: date + ' 记录饮食' }, day)
    expect(step('2026-12-25')).toMatchObject({ editable: false, label: '未到期' })
    expect(step(day)).toMatchObject({ editable: true, label: '未打卡' })
    expect(step('2026-12-23')).toMatchObject({ editable: true, label: '未记录' })
    expect(step(day, 'skipped')).toMatchObject({ observed: true, label: '明确跳过' })
    expect(step(day, 'completed')).toMatchObject({ observed: true, label: '已完成' })
  })

  it('uses the actual review outcome even if the one-time schedule has finished', () => {
    expect(reviewState({ status: 'completed', last_run_status: 'failed' })).toBe('复盘失败')
    expect(reviewState({ status: 'completed', last_run_status: 'running' })).toBe('复盘中')
    expect(reviewState({ status: 'completed', last_run_status: null })).toBe('待核对复盘结果')
    expect(reviewState({ status: 'completed', last_run_status: 'completed' })).toBe('复盘已完成')
  })

  it('requires a verified candidate and one decision', () => {
    const item: Candidate = { id: 'm', title: '饮食习惯', summary: '早餐后记录', status: 'candidate',
      revision: 4, access_count: 0, created_at: day, updated_at: day, source_verified: true }
    expect(canApprove(item)).toBe(true)
    expect(canApprove({ ...item, source_verified: false })).toBe(false)
    expect(canApprove({ ...item, source_verified: undefined })).toBe(false)
    expect(canApprove({ ...item, risk_flags: { secret: true } })).toBe(false)
    expect(canApprove({ ...item, status: 'active' })).toBe(false)
  })

  it('shows offers only in their own conversation, with a receipt for the latest decision', () => {
    const item: Candidate = { id: 'm', title: '偏好', summary: '睡前整理', status: 'candidate', source_ref: 'r1',
      revision: 1, access_count: 0, created_at: day, updated_at: day,
      preference: { scope: 'routine.blood_pressure', origin: 'inferred', conversation_id: 'c1' } }
    const active = { ...item, status: 'active', source_ref: 'r2' }
    const data = { candidates: [item], active: [active] }
    expect(threadPreferences(data, 'c2', 'r2')).toEqual([])
    expect(threadPreferences(data, 'c1', 'r3')).toEqual([item])
    expect(threadPreferences(data, 'c1', 'r2')).toEqual([item, active])
    expect(threadPreferences(data)).toEqual([])
  })
})

describe('care message privacy', () => {
  it('only shows user text, final answers and the public label of scheduled reviews', () => {
    const messages: Message[] = [
      { role: 'system', content: 'internal' },
      { role: 'user', content: '请帮我回顾' },
      { role: 'assistant', content: 'intermediate', reasoning: 'private', tool_calls: [{ id: 'id', name: 'tool', arguments: {} }] },
      { role: 'tool', content: 'raw result' },
      { role: 'assistant', content: '最终回复', reasoning: 'private' },
      { role: 'user', name: 'care_review', content: 'task id hidden' },
    ]
    expect(visibleMessages(messages)).toEqual([
      { role: 'user', content: '请帮我回顾' }, { role: 'assistant', content: '最终回复' },
      { role: 'review', content: '系统已发起定时复盘' },
    ])
  })

  it('labels each answer by its actual route while hiding intermediate model output', () => {
    expect(visibleMessages([
      { role: 'assistant', name: 'care_qwen', content: 'private', tool_calls: [{ id: '1', name: 'health_log', arguments: {} }] },
      { role: 'tool', content: 'raw receipt' },
      { role: 'assistant', name: 'care_qwen', content: '已记录' },
      { role: 'assistant', name: 'care_deepseek', content: '请补充单位' },
      { role: 'assistant', name: 'care_local', content: '已记住' },
    ])).toEqual([
      { role: 'assistant', content: '已记录', source: '本机 Qwen3.5-4B · LoRA' },
      { role: 'assistant', content: '请补充单位', source: 'DeepSeek API' },
      { role: 'assistant', content: '已记住', source: '本机规则' },
    ])
  })

  it('renders only known source links and never loads remote images', () => {
    const text = '[原文](https://example.test/paper) [其他](https://other.test) ![图](https://other.test/image)'
    const html = renderToStaticMarkup(<Reply text={text} sources={new Set(['https://example.test/paper'])}/>)
    expect(html).toContain('href="https://example.test/paper"')
    expect(html).not.toContain('other.test')
    expect(html).not.toContain('<img')
    for (const raw of ['file:///private', 'javascript:alert(1)', 'https://demo@invalid.test', 'invalid'])
      expect(sourceUrl(raw)).toBeNull()
  })
})

describe('sidebar review prompts', () => {
  const plan = (statuses: string[]) => ({
    id:'one', status:'active', owner_conversation_id:'thread', title:'早晨测量',
    steps:statuses.map((status,i) => ({ status, title: '2026-12-' + (23+i) + ' 早晨测量' })),
  } as Plan)
  it('ignores future steps, empty plans, explicit skips and pending acceptance', () => {
    expect(checkinPrompt([plan([]), plan(['skipped','pending','pending']),
      {...plan(['pending']), status:'pending'}],day)).toBeUndefined()
  })
  it('distinguishes unanswered steps from the end of a plan and returns to its owner', () => {
    const overdue = checkinPrompt([plan(['pending','pending','pending'])],day)
    expect(overdue?.label).toContain('1 项还没登记')
    const review = checkinPrompt([plan(['pending','completed'])],day)
    expect(review?.label).toContain('完成 1 / 2')
    expect(review?.prompt).toContain('只读不写')
    expect(review?.conversation).toBe('thread')
  })
})

describe('personal preference cards', () => {
  const item: Candidate = { id: 'm', title: '饮食记录时段', summary: '午休记录饮食', status: 'candidate', source_verified: true,
    revision: 3, access_count: 0, created_at: day, updated_at: day, preference: {
      origin: 'plan_edits', scope: 'routine.diet', slot: '午休', edits: [
        { date: '2026-12-25', step_id: 'd2', task_id: 't' }, { date: day, step_id: 'd1', task_id: 't' },
      ],
    } }
  function render(memory: Candidate) {
    return renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>
      <PreferenceCard item={memory} notify={() => undefined}/>
    </QueryClientProvider>)
  }
  it('shows the two edits and one decision with no checklist', () => {
    const html = render(item)
    expect(html).toContain('12-24、12-25')
    expect(html).toContain('以后就这样')
    expect(html).toContain('不采用')
    expect(html).not.toContain('checkbox')
    expect(rationale({ ...item, status: 'active' })).not.toContain('吗？')
  })
  it('shows the actual scope of temporary decisions', () => {
    const html = render({ ...item, preference: { scope: 'routine.diet', origin: 'inferred', starts_on: day, through: '2026-12-25' } })
    expect(html).toContain('2026-12-24 至 2026-12-25')
    expect(html).toContain('仅这段时间使用')
    expect(html).not.toContain('以后就这样')
  })
  it('provides immediate undo for explicitly requested style changes', () => {
    const html = render({ ...item, status: 'active', review: { decision: 'explicit_request' },
      preference: { origin: 'explicit', scope: 'communication.length' }, summary: '回复简短一些' })
    expect(html).toContain('撤销')
    expect(html).not.toContain('不采用')
  })
})

describe('open notes and scoped suggestions', () => {
  const base: Candidate = { id: 'n', revision: 1, created_at: day, updated_at: day, title: '有条件的习惯',
    access_count: 0, status: 'candidate', summary: '如果值夜班才在午休整理饮食', source_verified: true }
  it('distinguishes a free note from a scheduling instruction', () => {
    const note: Candidate = { ...base, preference: { scope: 'note', origin: 'model', quote: base.summary } }
    const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>
      <PreferenceCard item={note} notify={() => undefined}/>
    </QueryClientProvider>)
    expect(html).toContain(base.summary)
    expect(html).toContain('>记住<')
    expect(html).not.toContain('以后就这样')
    expect(html).not.toContain('checkbox')
    expect(rationale(note)).toContain('对话参考')
  })
  it('names a weekday and both pieces of evidence', () => {
    const text = rationale({ ...base, preference: { scope: 'routine.diet', origin: 'plan_edits', weekday: 1,
      slot: '午休', edits: [{date:'2026-12-15',task_id:'t',step_id:'a'},{date:'2026-12-22',task_id:'t',step_id:'b'}] } })
    expect(text).toContain('12-15、12-22')
    expect(text).toContain('周二')
  })
})
