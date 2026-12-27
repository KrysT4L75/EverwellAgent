import { useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import { CalendarDays, ChevronDown, Copy, FileText, Pencil, Printer, Undo2 } from 'lucide-react'
import { careRpc as rpc } from '../rpc'
import { useConfirmAction } from '../ConfirmDialog'
import { Dialog, Load, Problem } from './Common'
import {
  contextLabels, draftFor, formatNumber, formatStamp, localStamp, metricGroup, metricKeys, metricLabel,
  metrics, readingPayload, readingText,
} from './data'
import type { Daily, Group, HealthSummary, Metric, Notify, Reading, ReadingDraft } from './data'
import { useInvalidate, useSummary, type CareData } from './queries'

export type Entry = { metric: Metric, original?: Reading, date?: string }

export function EntryDialog({ entry, timezone, close, notify, connected }: {
  entry: Entry, timezone: string, close(): void, notify: Notify, connected: boolean
}) {
  const { original } = entry
  const zone = original?.timezone || timezone
  const [draft, setDraft] = useState(() => draftFor(entry.metric,
    original ? localStamp(zone, original.measured_at) : entry.date || localStamp(zone), original))
  const [dateOnly, setDateOnly] = useState(draft.measured_at.length === 10)
  const config = metrics[draft.metric]
  const requestId = useRef('')
  const invalidate = useInvalidate()
  const save = useMutation({
    mutationFn: () => {
      // Retries of the same payload keep the same id, including after a lost response.
      requestId.current ||= crypto.randomUUID()
      const payload = readingPayload(draft, zone, requestId.current, original)
      return rpc.call<{ record: Reading, duplicate: boolean }>(original ? 'health.correct' : 'health.log', payload)
    },
    onSuccess: result => {
      void invalidate('summary','plans')
      close()
      notify(result.duplicate ? '已有这笔记录，没有重复保存。' : (original ? '已更正' : '已记录') +
        ` · ${metricLabel(result.record.metric)} ${readingText(result.record)}`)
    },
  })
  const change = (patch: Partial<ReadingDraft>) => {
    requestId.current = ''
    if (save.isError) save.reset()
    setDraft(previous => ({ ...previous, ...patch }))
  }
  const number = (key: 'value' | 'systolic' | 'diastolic' | 'heart_rate', label: string) =>
    <label>{label}<input type="number" required={key !== 'heart_rate'} step="any" inputMode="decimal"
      placeholder="输入数值" value={draft[key]} onChange={e => change({ [key]: e.target.value })}/></label>
  return <Dialog title={original ? '更正记录' : '记录指标'} close={close} busy={save.isPending}>
    <form onSubmit={e => { e.preventDefault(); if (!save.isPending && connected) save.mutate() }}>
      {original && <p className="care-muted">原记录为 {readingText(original)}。更正后按新数值统计，改换指标请先撤销原记录。</p>}
      <fieldset className="care-fields" disabled={save.isPending}>
        <label>指标<select aria-label="指标" disabled={!!original} value={draft.metric}
          onChange={e => change(draftFor(e.target.value as Metric, draft.measured_at))}>
          {metricKeys.map(m => <option key={m} value={m}>{metricLabel(m)}</option>)}
        </select></label>
        <label>单位<select aria-label="单位" value={draft.unit} disabled={config.units.length === 1}
          onChange={e => change({ unit: e.target.value, value: '' })}>
          {config.units.map(unit => <option key={unit}>{unit}</option>)}
        </select></label>
        {draft.metric === 'blood_pressure' ? <>
          {number('systolic', '收缩压（高压）')}{number('diastolic', '舒张压（低压）')}
          {number('heart_rate', '心率（bpm，选填）')}
        </> : number('value', '测量值')}
        {config.contexts.length > 1 && <label>测量场景<select aria-label="测量场景" required value={draft.context}
          onChange={e => change({ context: e.target.value })}>
          {draft.metric === 'glucose' && <option value="" disabled>请选择</option>}
          {config.contexts.map(context => <option key={context} value={context}>{contextLabels[context]}</option>)}
        </select></label>}
        <div className="care-span">
          <label>测量时间 · {zone}<input required type={dateOnly ? 'date' : 'datetime-local'}
            value={draft.measured_at} onChange={e => change({ measured_at: e.target.value })}/></label>
          <label className="care-check"><input type="checkbox" checked={dateOnly}
            onChange={e => {
              const date = (draft.measured_at || localStamp(zone)).slice(0, 10)
              setDateOnly(e.target.checked)
              change({ measured_at: e.target.checked ? date : date + localStamp(zone).slice(10) })
            }}/>只记日期</label>
        </div>
        <label className="care-span">备注（选填）<textarea rows={2} value={draft.note} maxLength={500}
          onChange={e => change({ note: e.target.value })} placeholder="例如，使用了不同的测量仪器"/></label>
      </fieldset>
      <Problem error={save.error}/>
      {!connected && <p role="status">与本机服务断开，内容尚未保存。连接恢复后可重试。</p>}
      <footer className="care-actions">
        <button type="button" onClick={close} disabled={save.isPending}>取消</button>
        <button className="primary" type="submit" disabled={save.isPending || !connected}>
          {save.isPending ? '正在保存…' : original ? '保存更正' : '保存记录'}
        </button>
      </footer>
    </form>
  </Dialog>
}

export function DailyTrend({ group }: { group: Group }) {
  const { daily, days_recorded, count, metric, unit, context, mean, change_vs_previous: change } = group
  const values = daily.flatMap(day => day.mean != null ? [day.mean] : [])
  const high = Math.max(...values)
  const low = Math.min(...values)
  const left = daily.length > 7 ? 60 : 28
  const x = (n: number) => left + (452 - left) * n / Math.max(1, daily.length - 1)
  const y = (day: Daily) => high === low ? 58 : 93 - ((day.mean! - low) * 70 / (high - low))
  const label = metricGroup(metric, context)
  const difference = change == null ? '上期无可比数据' : `较上期均值 ${change > 0 ? '+' : ''}${formatNumber(change)} ${unit}`
  return <article className="care-panel care-trend">
    <header className="care-line"><h3>{label}</h3><small>{days_recorded} 天有记录 · {count} 次</small></header>
    <div className="care-line"><span>均值 <strong>{formatNumber(mean)}</strong> {unit}</span><small>{difference}</small></div>
    <svg viewBox="0 0 480 130" role="img" aria-label={`${label}日均趋势，${daily.length - days_recorded} 天无记录`}>
      {[23, 58, 93].map(height => <line key={height} x1={left - 2} y1={height} x2="454" y2={height}
        stroke="currentColor" opacity=".12" strokeDasharray="4 4"/>)}
      {daily.length > 7 && values.length > 0 && (high === low ?
        <text x="47" y="62" textAnchor="end">{formatNumber(high)}</text> :
        <><text x="47" y="27" textAnchor="end">{formatNumber(high)}</text>
          <text x="47" y="97" textAnchor="end">{formatNumber(low)}</text></>)}
      {daily.map((day, i) => <g key={day.date}>
        {day.mean != null && <>
          {i > 0 && daily[i - 1].mean != null && <line x1={x(i - 1)} x2={x(i)} y1={y(daily[i - 1])}
            y2={y(day)} stroke="currentColor" strokeWidth={2}/>}
          <circle cx={x(i)} cy={y(day)} r={4} stroke="white" strokeWidth={1.5} fill="currentColor">
            <title>{`${day.date} · ${formatNumber(day.mean)} ${unit} · ${day.count} 次`}</title>
          </circle>
          {daily.length <= 7 && <text x={x(i)} y={y(day) - 9} textAnchor="middle">{formatNumber(day.mean)}</text>}
        </>}
        {(daily.length <= 7 || i % 6 === 0 || i === daily.length - 1) &&
          <text x={x(i)} y={122} textAnchor="middle">{day.date.slice(5).replace('-', '/')}</text>}
      </g>)}
    </svg>
    <details><summary>查看逐日均值 · {daily.length - days_recorded} 天无记录</summary>
      <table><thead><tr><th>日期</th><th>次数</th><th>均值（{unit}）</th></tr></thead>
        <tbody>{daily.map(day => <tr key={day.date}><td>{day.date} {day.weekday}</td>
          <td>{day.count}</td><td>{day.mean == null ? '无记录' : formatNumber(day.mean)}</td></tr>)}</tbody>
      </table>
    </details>
  </article>
}

export function ReadingList({ records, timezone, edit, notify, compact = false }: {
  records: Reading[], timezone: string, edit(entry: Entry): void, notify: Notify, compact?: boolean
}) {
  const confirm = useConfirmAction()
  const invalidate = useInvalidate()
  const undo = useMutation({
    mutationFn: (id: string) => rpc.call('health.void', { record_id: id }),
    onSuccess: () => {
      void invalidate('summary','plans')
      notify('已撤销这笔记录，统计已更新。')
    },
  })
  const remove = async (item: Reading) => {
    const yes = await confirm({
      title: '撤销这笔记录？', confirmLabel: '确认撤销', destructive: true,
      message: `${formatStamp(item.measured_at, timezone)} 的${metricLabel(item.metric)} ${readingText(item)} 将从记录列表和统计中移除。`,
    })
    if (yes) undo.mutate(item.id)
  }
  return <div className="care-reading-list">
    {records.map(item => <div className="care-reading" key={item.id}>
      <div><strong>{metricGroup(item.metric, item.context)}</strong>
        <small>{formatStamp(item.measured_at, timezone)}{item.supersedes ? ' · 已更正' : ''}</small>
        {!compact && item.note && <p>{item.note}</p>}</div>
      <b>{readingText(item)}</b>
      <div className="care-tools">
        <button className="care-quiet" onClick={() => edit({ metric: item.metric, original: item })}>
          <Pencil size={14}/>更正</button>
        {!compact && <button className="care-quiet" onClick={() => void remove(item)} disabled={undo.isPending}>
          <Undo2 size={15}/>撤销</button>}
      </div>
    </div>)}
    <Problem error={undo.error}/>
  </div>
}

export function visitParams(range: Pick<HealthSummary, 'start_date' | 'end_date' | 'timezone'>, metric: Metric | '') {
  // Pin to the dates currently displayed so a midnight change cannot shift the report.
  const { start_date, end_date, timezone } = range
  return { start_date, end_date, timezone, ...(metric && { metric }) }
}

function VisitDialog({ params, close }: { params: ReturnType<typeof visitParams>, close(): void }) {
  const [message, setMessage] = useState('')
  const report = useQuery({
    queryKey: ['care', 'visit', params], gcTime: 0, refetchOnWindowFocus: false,
    queryFn: () => rpc.call<{ text: string }>('care.visit.summary', params),
  })
  const content = report.data?.text
  const copy = async () => {
    if (!content) return
    try {
      await navigator.clipboard.writeText(content)
      setMessage('已复制到系统剪贴板，请妥善保管个人健康信息。')
    } catch { setMessage('无法访问剪贴板，请选中文字手动复制。') }
  }
  return <Dialog title="复诊单" close={close} busy={false}>
    <p className="care-muted">按当前筛选条件从本机记录生成，不调用模型。分享前请核对数据和个人信息。</p>
    <Load query={report}/>
    {content && <>
      <pre className="care-report">{content}</pre>
      <p role="status" className="care-muted">{message}</p>
      <footer className="care-actions">
        <button onClick={() => window.print()}><Printer size={16}/>打印</button>
        <button className="primary" onClick={() => void copy()}><Copy size={16}/>复制复诊单</button>
      </footer>
      {createPortal(<pre className="care-print-sheet" aria-hidden="true">{content}</pre>, document.body)}
    </>}
  </Dialog>
}

export default function Records({ data, open, notify }: {
  data: CareData, open(entry: Entry): void, notify: Notify
}) {
  const [period, setPeriod] = useState(7)
  const [day, setDay] = useState('')
  const [metric, setMetric] = useState<Metric | ''>('')
  const [visit, setVisit] = useState<ReturnType<typeof visitParams> | null>(null)
  const [limit, setLimit] = useState(15)
  const summary = useSummary(data, period, day, metric)
  const result = summary.data
  return <div className="care-stack">
    <div className="care-line care-filter">
      <div className="care-tabs">{[7, 30].map(days => <button key={days} aria-pressed={!day && period === days}
        onClick={() => { setPeriod(days); setDay(''); setLimit(15) }}>近 {days} 天</button>)}</div>
      <select aria-label="筛选指标" value={metric} onChange={e => {
        setMetric(e.target.value as Metric | '')
        setLimit(15)
      }}><option value="">全部指标</option>
        {metricKeys.map(key => <option value={key} key={key}>{metricLabel(key)}</option>)}
      </select>
      <label className="care-inline"><CalendarDays size={16}/>查某天
        <input aria-label="按测量日期查询" type="date" value={day} max={data.today}
          onChange={e => { setDay(e.target.value); setLimit(15) }}/></label>
      <button disabled={!result || !data.connected} onClick={() => result && setVisit(visitParams(result, metric))}>
        <FileText size={16}/>生成复诊单</button>
    </div>
    <Load query={summary}/>
    {result && <>
      <p className="care-muted">{result.start_date}{!day && ' 至 ' + result.end_date} · {result.timezone}
        </p>
      {!day && result.groups.length > 0 && <details className="ew-stat-note"><summary>均值怎么算？</summary>
        <p>按单位和测量场景分别统计。先算每天的均值，再对有记录的天数取平均。缺失日留空。</p>
      </details>}
      {!day && result.groups.length > 0 && <div className="care-grid">
        {result.groups.map(group => <DailyTrend key={[group.metric, group.unit, group.context].join('/')} group={group}/>)}
      </div>}
      <section className="care-panel">
        <header className="care-line"><h2>测量明细</h2><small>共 {result.record_count} 笔</small></header>
        {result.records.length === 0 && <p className="care-muted">这段时间没有记录。可以补记，也可以查看其他日期。</p>}
        <ReadingList records={result.records.slice(0, limit)} timezone={result.timezone} edit={open} notify={notify}/>
        {result.records.length > limit && <button className="care-quiet" onClick={() => setLimit(limit + 15)}>
          查看更多<ChevronDown size={16}/></button>}
        {result.record_count > result.records.length && <p className="care-muted">
          列表仅显示最近 {result.records.length} 笔，可按日期查询更早的记录。</p>}
        {day && <button onClick={() => open({ metric: metric || 'blood_pressure', date: day })}>补记这一天</button>}
      </section>
    </>}
    {visit && <VisitDialog params={visit} close={() => setVisit(null)}/>}
  </div>
}
