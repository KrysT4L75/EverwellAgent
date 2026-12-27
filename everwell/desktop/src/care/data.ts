import type { Automation, MemoryItem, Task } from '../types'

export type Page = 'today' | 'records' | 'plans' | 'medication' | 'guides' | 'profile' | 'settings'
export type Profile = { conditions: string[], goals: string[], timezone: string, notes: string }
export type ModelConfig = { configured: boolean, model: string, provider: string, base_url: string }
export type Candidate = MemoryItem & {
  risk_flags?: Record<string, boolean>, source_verified?: boolean, source_type?: string,
  source_ref?: string, applicability?: string, effective?: boolean, supersedes_id?: string,
  review?: { decision: 'explicit_request' | 'confirmed' | 'restored' },
  preference?: {
    scope: string, origin: 'explicit' | 'inferred' | 'model' | 'followup' | 'plan_edits', conversation_id?: string,
    starts_on?: string, through?: string, quote?: string, slot?: string, weekday?: number | null,
    context?: { steps?: number, records?: number },
    edits?: { date: string, task_id: string, step_id: string }[],
  }
}
export type Preferences = { retrieval?: import("../MemoryControls").Retrieval, discovery?: boolean, candidates: Candidate[], active: Candidate[], superseded?: Candidate[] }
export type Guide = {
  id: string, title: string, summary: string, source: string, url: string, section: string, year: string | number
}
export type Plan = Omit<Task, 'steps'> & {
  owner_conversation_id: string | null
  steps: Array<Task['steps'][number] & { result?: string | null, editable_slot?: string }>
  constraints?: string[]
  success_criteria?: string[]
}
export type Review = Automation & { conversation_id?: string, task_id?: string, last_run_status?: string | null }
export type OpenChat = (request: { conversation?: string, prompt?: string, plan?: boolean }) => void
export type Notify = (message: string) => void

export const metrics = {
  blood_pressure: { label: '血压', units: ['mmHg'], contexts: ['home', 'clinic', 'unspecified'] },
  heart_rate: { label: '心率', units: ['bpm'], contexts: ['home', 'clinic', 'unspecified'] },
  glucose: { label: '血糖', units: ['mmol/L', 'mg/dL'], contexts: ['fasting', 'postprandial', 'random'] },
  hba1c: { label: '糖化血红蛋白', units: ['%', 'mmol/mol'], contexts: ['unspecified'] },
  ldl: { label: '低密度脂蛋白胆固醇', units: ['mmol/L', 'mg/dL'], contexts: ['unspecified'] },
  hdl: { label: '高密度脂蛋白胆固醇', units: ['mmol/L', 'mg/dL'], contexts: ['unspecified'] },
  tg: { label: '甘油三酯', units: ['mmol/L', 'mg/dL'], contexts: ['unspecified'] },
  tc: { label: '总胆固醇', units: ['mmol/L', 'mg/dL'], contexts: ['unspecified'] },
  weight: { label: '体重', units: ['kg', 'lb'], contexts: ['unspecified'] },
}
export type Metric = keyof typeof metrics
export type Component = Metric | 'systolic' | 'diastolic'
export const metricKeys = Object.keys(metrics) as Metric[]
export const contextLabels: Record<string, string> = {
  fasting: '空腹', postprandial: '餐后', random: '随机', home: '家庭', clinic: '诊室', unspecified: '未指定',
}
export function metricLabel(metric: Component) {
  return metric === 'systolic' ? '收缩压' : metric === 'diastolic' ? '舒张压' : metrics[metric]?.label || metric
}
export function metricGroup(metric: Component, context: string) {
  return [metricLabel(metric), context !== 'unspecified' && (contextLabels[context] || context)].filter(Boolean).join(' · ')
}
export type Reading = {
  id: string, metric: Metric, measured_at: string, timezone: string, unit: string, context: string,
  value?: number, systolic?: number, diastolic?: number, heart_rate?: number | null,
  note?: string | null, supersedes?: string | null
}
export type Daily = { date: string, count: number, mean: number | null, weekday: string }
export type Group = {
  metric: Component, unit: string, context: string, count: number, days_recorded: number,
  missing_days: string[], daily: Daily[], mean: number | null, change: number | null,
  previous_mean: number | null, change_vs_previous: number | null
}
export type HealthSummary = {
  start_date: string, end_date: string, today: string, timezone: string, days: number,
  missing_days: string[], record_count: number, records: Reading[], groups: Group[]
}

export function readingValue(item: Reading) {
  const value = item.metric === 'blood_pressure' ? `${item.systolic} / ${item.diastolic}` : item.value
  return `${value} ${item.unit}`
}

export function readingText(item: Reading) {
  const pulse = item.metric === 'blood_pressure' && item.heart_rate != null ? ` · 心率 ${item.heart_rate} bpm` : ''
  return readingValue(item) + pulse
}

export function formatNumber(value?: number | null) {
  return value == null ? '—' : value.toLocaleString('zh-CN', { maximumFractionDigits: 2, useGrouping: false })
}

export function localStamp(timezone: string, when: string | Date = new Date()): string {
  // Do not reinterpret a date-only measurement as UTC midnight.
  if (typeof when === 'string' && /^\d{4}-\d\d-\d\d$/.test(when)) return when
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit',
    hourCycle: 'h23', hour: '2-digit', minute: '2-digit',
  }).formatToParts(new Date(when))
  const at = (part: string) => parts.find(p => p.type === part)?.value
  return `${at('year')}-${at('month')}-${at('day')}T${at('hour')}:${at('minute')}`
}

export function formatStamp(iso: string, timezone: string) {
  return localStamp(timezone, iso).replace('T', ' ')
}

export type ReadingDraft = {
  metric: Metric, unit: string, context: string, measured_at: string, note: string, value: string,
  systolic: string, diastolic: string, heart_rate: string
}
export function draftFor(metric: Metric, when: string, original?: Reading): ReadingDraft {
  return {
    metric, unit: original?.unit || metrics[metric].units[0],
    context: original?.context || (metric === 'glucose' ? '' : metrics[metric].contexts[0]),
    measured_at: when, note: original?.note || '', value: String(original?.value ?? ''),
    systolic: String(original?.systolic ?? ''), diastolic: String(original?.diastolic ?? ''),
    heart_rate: String(original?.heart_rate ?? ''),
  }
}

export function readingPayload(draft: ReadingDraft, timezone: string, requestId: string, original?: Reading) {
  const { metric, unit, context, measured_at, note, value, systolic, diastolic, heart_rate } = draft
  if (!measured_at || !context || !metrics[metric].contexts.includes(context) || !metrics[metric].units.includes(unit))
    throw new Error('请核对测量时间、单位和测量场景。')
  if (original && original.metric !== metric) throw new Error('更换指标时请先撤销原记录，再新增一笔。')
  const required = (input: string) => {
    if (!input.trim() || !Number.isFinite(Number(input))) throw new Error('请填写测量数值。')
    if (Number(input) <= 0) throw new Error('测量值必须大于零，请核对读数。')
    return Number(input)
  }
  if (metric === 'blood_pressure' && required(systolic) <= required(diastolic))
    throw new Error('收缩压应高于舒张压，请核对高压和低压的填写顺序。')
  // Keep the original precision and offset when editing only a value or note.
  const stamp = original && measured_at === localStamp(timezone, original.measured_at) ? original.measured_at : measured_at
  return {
    metric, unit, context, timezone, measured_at: stamp, note: note.trim(), request_id: requestId,
    ...(original ? { record_id: original.id } : {}),
    ...(metric === 'blood_pressure' ? {
      systolic: required(systolic), diastolic: required(diastolic),
      ...(heart_rate.trim() ? { heart_rate: required(heart_rate) } : original ? { heart_rate: null } : {}),
    } : { value: required(value) }),
  }
}

export function canApprove(candidate: Candidate) {
  return candidate.status === 'candidate' && candidate.source_verified === true &&
    !Object.values(candidate.risk_flags || {}).some(Boolean)
}

export function threadPreferences(data: Preferences | undefined, id?: string, latest?: string): Candidate[] {
  if (!id || !data) return []
  return [...data.candidates, ...data.active].filter(item => item.preference?.conversation_id === id &&
    (item.status === 'candidate' || item.source_ref === latest))
}
