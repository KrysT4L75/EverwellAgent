import { useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { KeyRound, ShieldCheck } from 'lucide-react'
import { careRpc as rpc } from '../rpc'
import type { Run } from '../types'
import { useConfirmAction } from '../ConfirmDialog'
import { Load, privacy, Problem } from './Common'
import { canApprove, checkKeys, preferenceChecks, type Candidate, type Check, type ModelConfig, type Notify,
  type OpenChat, type Page, type Profile } from './data'
import { type CareData, useInvalidate } from './queries'

const commonConditions = ['高血压', '糖尿病', '血脂异常']
function splitLines(value: string) {
  return [...new Set(value.split(/\n/).map(line => line.trim()).filter(Boolean))]
}

function ProfileForm({ current, notify, go, dirty }: {
  current: Profile, notify: Notify, go(page: Page): void, dirty(value: boolean): void
}) {
  const [selected, setSelected] = useState(current.conditions.filter(item => commonConditions.includes(item)))
  const [others, setOthers] = useState(current.conditions.filter(item => !commonConditions.includes(item)).join('\n'))
  const [goals, setGoals] = useState(current.goals.join('\n'))
  const [notes, setNotes] = useState(current.notes)
  const [timezone, setTimezone] = useState(current.timezone)
  const query = useQueryClient()
  const save = useMutation({
    mutationFn: () => rpc.call<{ profile: Profile }>('care.profile.update', {
      conditions: [...new Set([...selected, ...splitLines(others)])], goals: splitLines(goals),
      notes: notes.trim(), timezone: timezone.trim(),
    }),
    onSuccess: ({ profile }) => {
      query.setQueryData(['care', 'profile'], profile)
      dirty(false)
      void query.invalidateQueries({ queryKey: ['care', 'summary'] })
      void query.invalidateQueries({ queryKey: ['care', 'guides'] })
      go('today')
      notify('个人档案已保存到本机。')
    },
  })
  const zones = [...new Set(['Asia/Shanghai', 'Asia/Hong_Kong', 'Asia/Taipei', 'UTC',
    Intl.DateTimeFormat().resolvedOptions().timeZone, current.timezone])]
  return <section className="care-panel">
    <h2>我的档案</h2><p className="care-muted">只填写你希望助手参考的信息，后续可以随时修改。{privacy}</p>
    <form onChange={() => dirty(true)} onSubmit={e => {
      e.preventDefault()
      if (!save.isPending) save.mutate()
    }}>
      <fieldset disabled={save.isPending}>
        <legend>关注的慢病（选填）</legend>
        <div className="care-tools">{commonConditions.map(item =>
          <label className="care-check" key={item}><input type="checkbox" checked={selected.includes(item)}
            onChange={e => setSelected(e.target.checked ? [...selected, item] : selected.filter(value => value !== item))}/>
            {item}</label>)}</div>
        <label>其他关注情况（选填，每行一项）<textarea value={others} rows={2} onChange={e => setOthers(e.target.value)}/></label>
        <label>管理目标与日常安排（每行一项）<textarea value={goals} rows={3} placeholder="例如，坚持记录一周饮食"
          onChange={e => setGoals(e.target.value)}/></label>
        <label>补充说明（选填）<textarea value={notes} maxLength={1500} rows={2} onChange={e => setNotes(e.target.value)}/></label>
        <label>记录与统计时区<input required value={timezone} list="care-timezones"
          onChange={e => setTimezone(e.target.value)}/></label>
        <datalist id="care-timezones">{zones.map(zone => <option key={zone} value={zone}/>)}</datalist>
      </fieldset>
      <Problem error={save.error}/>
      <footer className="care-actions">
        <button type="button" onClick={() => go('today')} disabled={save.isPending}>暂不填写</button>
        <button type="submit" className="primary" disabled={save.isPending}>保存档案</button>
      </footer>
    </form>
  </section>
}

function Preference({ item, notify, chat }: { item: Candidate, notify: Notify, chat: OpenChat }) {
  const candidate = item.status === 'candidate'
  const [checks, setChecks] = useState<Partial<Record<Check, boolean>>>({})
  const confirm = useConfirmAction()
  const invalidate = useInvalidate()
  const origin = useMutation({
    mutationFn: () => rpc.call<{ run: Run }>('run.get', { run_id: item.source_ref }),
    onSuccess: ({ run }) => {
      if (run.conversation_id) chat({ conversation: run.conversation_id })
      else notify('这条偏好没有可打开的原对话。')
    },
  })
  const action = useMutation({
    mutationFn: (approve: boolean) => approve
      ? rpc.call('memory.approve', { memory_id: item.id, revision: item.revision, checks })
      : rpc.call('memory.quarantine', { memory_id: item.id, revision: item.revision, reason: candidate ? '用户拒绝保存为偏好' : '用户主动停用' }),
    onError: () => {
      setChecks({})
      void invalidate('preferences')
    },
    onSuccess: (_, approved) => {
      void invalidate('preferences')
      notify(approved ? '已启用这条偏好。' : candidate ? '这条偏好不会启用。' : '已停用这条偏好。')
    },
  })
  const forbidden = item.source_verified === false || Object.values(item.risk_flags || {}).some(Boolean)
  return <details className="care-disclosure" open={candidate}>
    <summary>{item.title}</summary>
    <p>{item.summary}</p>
    {item.content !== item.summary && <p className="care-preserve">{item.content}</p>}
    {item.source_type === 'run' && item.source_ref ?
      <button className="care-quiet" onClick={() => origin.mutate()} disabled={origin.isPending}>查看原对话</button> :
      <small>来源 · 本机记录</small>}
    <Problem error={origin.error}/>
    {item.applicability && <small>适用范围 · {item.applicability === 'user' ? '个人' : item.applicability}</small>}
    {candidate && (forbidden ? <p>来源或内容安全检查未通过，无法启用。</p> :
      <fieldset disabled={action.isPending}>{checkKeys.map(key =>
        <label key={key} className="care-check"><input type="checkbox" checked={!!checks[key]}
          onChange={e => setChecks({ ...checks, [key]: e.target.checked })}/>{preferenceChecks[key]}</label>)}</fieldset>)}
    <Problem error={action.error}/>
    <footer className="care-actions">
      <button disabled={action.isPending} onClick={async () => {
        if (candidate || await confirm({ title: '停用这条偏好？',
          message: '后续对话不再主动引用这条偏好，原有对话记录保留。', confirmLabel: '确认停用' })) action.mutate(false)
      }}>{candidate ? '不采用' : '停用偏好'}</button>
      {candidate && <button className="primary" disabled={!canApprove(item, checks) || action.isPending}
        onClick={() => action.mutate(true)}>确认并启用</button>}
    </footer>
  </details>
}

export default function ProfilePage({ data, notify, go, dirty, chat }: {
  data: CareData, notify: Notify, go(page: Page): void, dirty(value: boolean): void, chat: OpenChat
}) {
  const preferences = data.preferences.data
  return <div className="care-grid care-profile-grid">
    <div><Load query={data.profile}/>{data.profile.data &&
      <ProfileForm current={data.profile.data} {...{ go, notify, dirty }}/>}</div>
    <section className="care-panel">
      <h2>待确认的偏好</h2><p className="care-muted">仅在逐项核对并确认后，助手才会在后续健康对话中参考这条偏好。</p>
      <Load query={data.preferences}/>
      {preferences?.candidates.map(item => <Preference key={item.id + item.revision} {...{ item, notify, chat }}/>)}
      {preferences && !preferences.candidates.length && <p>暂无待确认内容。</p>}
      <h2>已启用的偏好</h2>
      {preferences?.active.map(item => <Preference key={item.id + item.revision} {...{ item, notify, chat }}/>)}
      {preferences && !preferences.active.length && <p className="care-muted">暂无已启用偏好。</p>}
    </section>
  </div>
}

export function ModelSettings({ data, notify, dirty }: { data: CareData, notify: Notify, dirty(value: boolean): void }) {
  const input = useRef<HTMLInputElement>(null)
  const query = useQueryClient()
  const config = data.model.data
  const save = useMutation({
    // Read at submission and clear immediately. Never pass a credential as a cached mutation variable.
    mutationFn: async () => {
      const field = input.current!
      const api_key = field.value.trim()
      field.value = ''
      dirty(false)
      if (!api_key || /\s/.test(api_key) || api_key.length < 12 || api_key.length > 512) throw new Error('请检查 DeepSeek 密钥格式')
      return rpc.call<ModelConfig>('care.model.update', { api_key })
    },
    onSuccess: result => {
      query.setQueryData(['care', 'model'], result)
      notify('已更新 DeepSeek 密钥。')
    },
  })
  return <div className="care-stack care-settings">
    <section className="care-panel">
      <header className="care-line"><h2><KeyRound size={19}/>模型设置</h2>
        {config && <span className="care-tag">{config.configured ? '已配置密钥' : '未配置密钥'}</span>}</header>
      <Load query={data.model}/>
      {config && <><h3>DeepSeek V4.1 Flash · 1214</h3><p className="care-muted">{config.model} · {config.base_url} · 版本跟随官方接口</p>
        <p>慢病管理与通用助手共用 DeepSeek 密钥。更新会同时影响两边的 DeepSeek 调用。已保存的密钥不会在此显示。</p>
        <form autoComplete="off" onSubmit={e => {
          e.preventDefault()
          if (data.connected && !save.isPending) save.mutate()
        }}>
          <label>DeepSeek API Key<input type="password" autoComplete="new-password" required ref={input}
            spellCheck={false} placeholder={config.configured ? '仅在更换时输入新密钥' : '输入你的 API Key'}
            disabled={save.isPending} onChange={e => dirty(!!e.target.value)}/></label>
          {save.error && <p role="alert" className="care-problem">{
            save.error.message.includes('环境变量') ? '当前使用环境变量中的密钥，请更新环境变量后重启本机服务。' :
              save.error.message.includes('系统凭据库') ? '写入系统凭据库失败。请检查本机权限后重试。' :
                save.error.message.includes('格式') ? '请核对密钥是否完整，且中间不含空格。' :
                  '密钥未能保存，请检查本机服务并重新输入。'
          }</p>}
          <footer className="care-actions"><button type="submit" className="primary"
            disabled={!data.connected || save.isPending}>{config.configured ? '更新密钥' : '保存密钥'}</button></footer>
        </form></>}
    </section>
    <section className="care-panel"><h2><ShieldCheck size={19}/>数据与使用范围</h2>
      <p>{privacy}</p>
      <p>未配置密钥时，仍可填写档案、管理指标、查看趋势和查询内置指南。使用模型需要联网，费用由服务商按用量收取。</p>
      <p>本工具用于日常记录和健康教育，不能代替医生诊断或调整处方。</p>
    </section>
  </div>
}
