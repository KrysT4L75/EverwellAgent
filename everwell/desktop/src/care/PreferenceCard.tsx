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
  if (item.status === 'active' && item.effective === false)
    return meta.through ? '会在指定日期使用。' : '临时偏好到期后恢复。'
  if (meta.origin === 'plan_edits') {
    const dates = meta.edits?.map(edit => edit.date.slice(5)).reverse().join('、')
    if (item.status === 'active') return `根据 ${dates} 两次调时段的选择，已用于今后的新计划。`
    return `你分别把 ${dates} 两天的记录安排改到了${meta.slot}。以后也优先用这个时段吗？`
  }
  if (item.status !== 'candidate') {
    if (meta.through) return '仅在这段时间参考，到期后恢复原有偏好。'
    return meta.scope.startsWith('communication.') ? '后续健康对话会参考。' : '只影响今后新建的安排。'
  }
  if (meta.through) return '只在这段时间使用，之后沿用原来的偏好。'
  if (meta.origin === 'followup') return '结合上句讨论的项目，猜测你在说这个记录时段。理解对了吗？'
  if (meta.origin === 'explicit') return '以后新建计划时优先参考，现有安排保持不变。'
  return '从这次对话里发现的习惯，想让我以后也参考吗？'
}

export function PreferenceCard({ item, previous, notify, chat }: {
  item: Candidate, previous?: Candidate, notify: Notify, chat?: OpenChat
}) {
  const meta = item.preference
  const candidate = item.status === 'candidate'
  const actionable = canApprove(item)
  const direct = item.review?.decision === 'explicit_request'
  const invalidate = useInvalidate()
  const action = useMutation({
    mutationFn: (choice: Decision) => careRpc.call('memory.' + choice, {
      memory_id: item.id, revision: item.revision, expected_status: item.status,
    }),
    onSettled: () => invalidate('preferences'),
    onSuccess: (_, choice) => notify(choice === 'approve' ? '已采用，原计划和记录保持不变。' :
      choice === 'undo' ? '已撤销这次记忆。' : candidate ? '不会采用这条建议。' : '已停用，历史记录会保留。'),
  })
  const disabled = action.isPending || action.isSuccess
  const Icon = meta?.through ? Clock3 : candidate ? Lightbulb : BookmarkCheck
  return <article className={'ew-preference' + (candidate ? ' proposed' : '')} aria-label={item.title}>
    <header><Icon size={16}/><span>{candidate ? meta?.origin === 'plan_edits' ? '来自计划调整' :
      meta?.origin === 'explicit' ? '确认偏好' : '可能的习惯' : '已记住'}</span>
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
          {meta?.through ? '仅这段时间使用' : '以后就这样'}</button>
        <button disabled={disabled} onClick={() => action.mutate('quarantine')}>不采用</button>
      </> : <>
        {direct && <button disabled={disabled} onClick={() => action.mutate('undo')}><Undo2 size={14}/>撤销</button>}
        {(!direct || chat) && <button className="care-quiet" disabled={disabled}
          onClick={() => action.mutate('quarantine')}>停用偏好</button>}
      </>}
    </footer>
  </article>
}
