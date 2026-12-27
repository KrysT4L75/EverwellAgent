import { useMutation } from '@tanstack/react-query'
import { BookmarkCheck, Clock3, Lightbulb, Undo2 } from 'lucide-react'
import { careRpc } from '../rpc'
import { Problem } from './Common'
import { canApprove, type Candidate, type Notify, type OpenChat } from './data'
import { useInvalidate } from './queries'

type Decision = 'approve' | 'quarantine' | 'undo'

export function rationale(item: Candidate) {
  const meta = item.preference
  if (!meta) return '无法核对这条偏好的来源。'
  if (meta.scope === 'note') {
    if (meta.through) return '只在这段时间聊到相关话题时参考。'
    return item.status === 'candidate' ? '仅供以后对话参考，不会自动排进计划。' : '只在相关对话中参考。'
  }
  if (meta.origin === 'plan_edits') {
    const dates = meta.edits?.map(edit => edit.date.slice(5)).sort().join('、')
    const weekday = meta.weekday != null ? '周' + '一二三四五六日'[meta.weekday] : ''
    if (item.status === 'active') return '根据 ' + dates + ' 两次调整，适用于今后新计划' + (weekday ? '里的' + weekday : '') + '。'
    return '你把 ' + dates + ' 的记录都改到了' + meta.slot + '。以后' + (weekday ? '只在' + weekday : '') + '也这样安排吗？'
  }
  if (item.status === 'active' && item.effective === false)
    return meta.through ? '在指定日期使用。' : '遇到临时或指定星期的安排时，优先参考那些安排。'
  if (meta.through) return '到期后恢复原来的偏好。'
  if (meta.origin === 'followup' && item.status === 'candidate') return '结合上一句的项目，我理解为这个时段。对吗？'
  if (meta.scope.startsWith('routine.')) return '只用于新计划，原有安排保持不变。'
  return '后续健康对话会参考。'
}

export function PreferenceCard({ item, previous, notify, chat }: {
  item: Candidate, previous?: Candidate, notify: Notify, chat?: OpenChat
}) {
  const meta = item.preference
  const candidate = item.status === 'candidate'
  const note = meta?.scope === 'note'
  const actionable = canApprove(item)
  const direct = item.review?.decision === 'explicit_request'
  const invalidate = useInvalidate()
  const action = useMutation({
    mutationFn: (choice: Decision) => careRpc.call('memory.' + choice, {
      memory_id: item.id, revision: item.revision, expected_status: item.status,
    }),
    onSettled: () => invalidate('preferences'),
    onSuccess: (_, choice) => notify(choice === 'approve' ? (note ? '已记住，聊到相关话题时会参考。' : '已采用，原计划和记录保持不变。') :
      choice === 'undo' ? '已撤销这次记忆。' : candidate ? '不会采用这条建议。' : '已停用，历史记录会保留。'),
  })
  const disabled = action.isPending || action.isSuccess
  const Icon = meta?.through ? Clock3 : candidate ? Lightbulb : BookmarkCheck
  return <article className={'ew-preference' + (candidate ? ' proposed' : '')} aria-label={item.title}>
    <header><Icon size={16}/><span>{candidate ? meta?.origin === 'plan_edits' ? '来自计划调整' :
      meta?.origin === 'explicit' ? '待确认' : '可能的习惯' : '已记住'}</span>
      <span>{item.title}</span></header>
    <h3>{item.summary}</h3>
    {meta?.through && <div className="ew-period">{meta.starts_on} 至 {meta.through} · 档案时区</div>}
    <p>{rationale(item)}</p>
    {previous && <small>当前仍在用「{previous.summary}」</small>}
    {!!meta?.quote && <details>
      <summary>查看依据</summary>
      <p>你说过「{meta.quote}」</p>
      {Boolean(meta.context?.steps || meta.context?.records) && <small>
        同主题 · 计划步骤 {meta.context?.steps || 0} 项，近 30 天有效指标记录 {meta.context?.records || 0} 条。时段只取自你的表达。
      </small>}
      {chat && meta.conversation_id && <button className="care-quiet" onClick={() => chat({conversation: meta.conversation_id})}>查看原对话</button>}
    </details>}
    {candidate && !actionable && <small>来源或内容已变化，请重新提出。</small>}
    <Problem error={action.error}/>
    <footer className="care-tools">
      {candidate ? <>
        <button disabled={disabled || !actionable} className="primary" onClick={() => action.mutate('approve')}>
          {meta?.through ? '仅这段时间使用' : note ? '记住' : '以后就这样'}</button>
        <button disabled={disabled} className="care-quiet" onClick={() => action.mutate('quarantine')}>不采用</button>
      </> : <>
        {direct && <button disabled={disabled} onClick={() => action.mutate('undo')}><Undo2 size={14}/>撤销</button>}
        {(!direct || chat) && <button className="care-quiet" disabled={disabled}
          onClick={() => action.mutate('quarantine')}>{note ? '停用记忆' : '停用偏好'}</button>}
      </>}
    </footer>
  </article>
}
