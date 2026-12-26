import { useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { KeyRound, ShieldCheck } from 'lucide-react'
import { careRpc as rpc } from '../rpc'
import { PreferenceCard } from './PreferenceCard'
import { Load, privacy, Problem } from './Common'
import { type ModelConfig, type Notify,
  type OpenChat, type Page, type Profile } from './data'
import { type CareData } from './queries'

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

export default function ProfilePage({ data, notify, go, dirty, chat }: {
  data: CareData, notify: Notify, go(page: Page): void, dirty(value: boolean): void, chat: OpenChat
}) {
  const preferences = data.preferences.data
  const discovery = useMutation({
    mutationFn: (enabled: boolean) => rpc.call('care.preferences.discovery', { enabled }),
    onSuccess: () => data.preferences.refetch(),
  })
  return <div className="care-grid care-profile-grid">
    <div><Load query={data.profile}/>{data.profile.data &&
      <ProfileForm current={data.profile.data} {...{ go, notify, dirty }}/>}</div>
    <section className="care-panel">
      <h2>自动发现偏好</h2>
      <p className="care-muted">从健康对话和你调整的计划中寻找习惯。遇到不明确的表达，可能额外调用一次模型。关闭后仍可主动要求记住。</p>
      {preferences && <button disabled={discovery.isPending} aria-pressed={preferences.discovery}
        onClick={() => discovery.mutate(!preferences.discovery)}>
        {preferences.discovery ? '关闭自动发现' : '开启自动发现'}</button>}
      <Problem error={discovery.error}/>
      <h2>待确认的偏好</h2><p className="care-muted">你可以在这里或原对话里选择。调整偏好会保留原计划和历史记录。</p>
      <Load query={data.preferences}/>
      {preferences?.candidates.map(item => <PreferenceCard key={item.id + item.revision + item.status} {...{ item, notify, chat }}
        previous={preferences.active.find(p => p.id === item.supersedes_id)}/>)}
      {preferences && !preferences.candidates.length && <p>暂无待确认内容。</p>}
      <h2>已启用的偏好</h2>
      <p className="care-muted">明确要求的简单交流习惯会直接记住。临时偏好到期后恢复长期设置。</p>
      {preferences?.active.map(item => <PreferenceCard key={item.id + item.revision + item.status} {...{ item, notify, chat }}/>)}
      {preferences && !preferences.active.length && <p className="care-muted">暂无已启用偏好。</p>}
      {!!preferences?.superseded?.length && <details className="care-disclosure">
        <summary>已替换的版本</summary>
        {preferences.superseded.map(item => <p key={item.id}>{item.title} · {item.summary}（第 {item.revision} 版）</p>)}
      </details>}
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
      {config && <><h3>DeepSeek API</h3><p className="care-muted">{config.model} · {config.base_url} · 版本跟随官方接口</p>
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
    <section className="care-panel">
      <header className="care-line"><h2>本机 Qwen3.5-4B</h2>
        <span className="care-tag">{data.localModel.data?.available ? '已找到模型' : '未配置'}</span></header>
      <p>使用第三版 replay_ce 微调权重。选择「健康对话」后，可在输入框下方切换模型。首次使用时加载，空闲 5 分钟后自动释放显存。</p>
      <p>本机模式只处理体重、血压、血糖记录。选择「按任务分配」时，其他健康请求使用 DeepSeek。已有记录仍可由健康工具按需读取。</p>
      {!data.localModel.data?.available && <p className="care-muted">请按项目说明设置 EVERWELL_V02_QWEN_HOME，重启本机服务。</p>}
    </section>
    <section className="care-panel"><h2><ShieldCheck size={19}/>数据与使用范围</h2>
      <p>{privacy}</p>
      <p>离线可填写档案、管理指标、试用快速计划和常见偏好。自由对话需要联网。遇到含义不明确的个人习惯时，助手可能额外请模型判断一次，费用按用量收取。推断出的偏好需要你确认。</p>
      <p>本工具用于日常记录和健康教育，不能代替医生诊断或调整处方。</p>
    </section>
  </div>
}
