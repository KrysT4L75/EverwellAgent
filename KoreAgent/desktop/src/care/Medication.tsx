import { useEffect, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Bell, Check, ChevronRight, Plus } from 'lucide-react'
import { careRpc } from '../rpc'
import { useConfirmAction } from '../ConfirmDialog'
import { Dialog, Load, Problem } from './Common'
import { useInvalidate, type CareData } from './queries'
import { formatStamp, type Notify } from './data'
import type { MedicationDraft } from './channel'

type Mark = 'taken' | 'skipped'
type Medication = MedicationDraft & {
  id: string, result: Mark | null, notified: number, state: 'active' | 'paused'
}
type List = {
  clock: string, today: string, timezone: string, items: Medication[],
  history: { reminder_id: string, label: string, day: string, result: Mark, marked_at: string, clock: string }[]
}
const status = { taken: '已服', skipped: '已跳过' }
export function due(item: Medication, day: string, clock: string) {
  return item.state === 'active' && !item.result && item.first_day <= day &&
    (item.repeat === 'daily' || item.first_day === day) && item.clock <= clock
}

const permission = () => typeof Notification === 'undefined' ? 'unsupported' : Notification.permission
export function useMedication(data: CareData) {
  const invalidate = useInvalidate()
  const [access, setAccess] = useState(permission)
  const query = useQuery({
    queryKey: ['care','medication',data.timezone,data.today], enabled: data.connected && !!data.profile.data,
    queryFn: () => careRpc.call<List>('medication.list'), refetchInterval: q => q.state.data?.items.length ? 15_000 : 60_000,
    refetchIntervalInBackground: true, refetchOnWindowFocus: 'always',
  })
  const list = query.data
  const pending = list?.items.filter(item => due(item, list.today, list.clock)) || []
  const [warn, setWarn] = useState(false)
  useEffect(() => {
    if (!list || !data.connected || access !== 'granted') return
    const minutes = (clock: string) => Number(clock.slice(0, 2)) * 60 + Number(clock.slice(3))
    for (const item of list.items) {
      if (item.notified || !due(item, list.today, list.clock) || minutes(list.clock) - minutes(item.clock) >= 5) continue
      void careRpc.call<{ claimed: boolean }>('medication.change', { id: item.id, day: list.today, action: 'notify' })
        .then(({ claimed }) => {
          if (claimed) new Notification('EverwellAgent', { body: '有一条用药提醒待核对。', tag: item.id + list.today })
        }).catch(() => setWarn(true))
    }
  }, [access, list, data.connected, query.dataUpdatedAt])
  const allow = async () => {
    try { setAccess(await Notification.requestPermission()) } catch { setWarn(true) }
  }
  const update = useMutation({
    mutationFn: ({ item, action, day }: { item: Medication, action: string, day: string }) =>
      careRpc.call('medication.change', { id: item.id, action, day, previous: item.result }),
    onSettled: () => invalidate('medication'),
  })
  return { query, pending, access, allow, warn, update }
}
export type Meds = ReturnType<typeof useMedication>

export function AddMedication({ draft, timezone, close, saved, notify }: {
  draft: MedicationDraft, timezone: string, close(): void, saved(): void, notify: Notify
}) {
  const invalidate = useInvalidate()
  const [form, set] = useState(draft)
  const save = useMutation({
    mutationFn: () => careRpc.call('medication.add', form),
    onSuccess: async () => { await invalidate('medication'); saved(); notify('用药提醒已保存在本机。') },
  })
  return <Dialog title="添加用药提醒" close={close} busy={save.isPending}>
    <form onSubmit={e => { e.preventDefault(); if (!save.isPending && form.label.trim()) save.mutate() }}>
      <fieldset disabled={save.isPending}>
        <label>提醒名称<input autoFocus required maxLength={60} placeholder="例如，早餐后服药" value={form.label}
          onChange={e => set({ ...form, label: e.target.value })}/></label>
        <div className="care-fields">
          <label>提醒时间<input type="time" required value={form.clock} onChange={e => set({ ...form, clock: e.target.value })}/></label>
          <label>重复<select aria-label="重复" value={form.repeat} onChange={e => set({ ...form, repeat: e.target.value as MedicationDraft['repeat'] })}>
            <option value="once">仅一次</option><option value="daily">每天</option>
          </select></label>
        </div>
        <label>{form.repeat === 'daily' ? '开始日期' : '提醒日期'}<input type="date" required value={form.first_day}
          onChange={e => set({ ...form, first_day: e.target.value })}/></label>
      </fieldset>
      <p className="care-muted">使用 {timezone} 时区。请按医嘱核对时间，保持本机服务和页面打开。</p>
      <Problem error={save.error}/>
      <footer className="care-actions"><button type="button" onClick={close} disabled={save.isPending}>取消</button>
        <button type="submit" className="primary" disabled={save.isPending || !form.label.trim()}>保存提醒</button></footer>
    </form>
  </Dialog>
}

export function DoseLine({ item, meds, compact = false }: { item: Medication, meds: Meds, compact?: boolean }) {
  const confirm = useConfirmAction()
  const { today, clock } = meds.query.data!
  const paused = item.state === 'paused'
  const active = !paused && item.first_day <= today
  const change = async (action: string) => {
    if (action === 'remove' && !await confirm({ title: '移除这条提醒？', message: '已登记的服药记录仍保留。', confirmLabel: '移除提醒' })) return
    if (action === 'undo' && !await confirm({ title: '撤销今天这次记录？', message: '只撤销本次打卡，提醒时间保持不变。', confirmLabel: '撤销记录' })) return
    meds.update.mutate({ item, action, day: today })
  }
  const state = paused ? '已暂停' : item.result ? status[item.result] : due(item,today,clock) ? '待记录' : ''
  return <div className="ew-dose">
    <div className="ew-dose-head"><span>{item.clock}</span><b>{item.label}</b><small>{state}</small></div>
    {!compact && <small>{item.repeat === 'daily' ? '每天' : '仅一次'} · {item.first_day}{item.repeat === 'daily' && ' 起'}</small>}
    <fieldset className="care-tools" disabled={meds.update.isPending}>
      {active && !item.result && <>
        <button onClick={() => change('taken')}><Check size={14}/>已服</button>
        <button onClick={() => change('skipped')}>跳过</button>
      </>}
      {active && item.result && <button className="care-quiet" onClick={() => change('undo')}>撤销记录</button>}
      {!compact && <><button className="care-quiet" onClick={() => change(paused?'resume':'pause')}>{paused?'恢复':'暂停'}</button>
        <button className="care-quiet" onClick={() => change('remove')}>移除</button></>}
    </fieldset>
  </div>
}

export function MedicationPanel({ meds, add }: { meds: Meds, add(): void }) {
  const list = meds.query.data
  return <section>
    <div className="care-line"><h2>用药提醒</h2><button onClick={add}><Plus size={14}/>添加提醒</button></div>
    <p className="care-muted">按档案时区 {list?.timezone} 显示。提醒只在本机服务和页面运行时生效，休眠或后台限速可能延迟。</p>
    <Load query={meds.query}/>
    {list && !list.items.length && <p>暂时没有提醒。</p>}
    {list?.items.map(item => <DoseLine {...{ meds, item }} key={item.id}/>)}
    <Problem error={meds.update.error}/>
    {meds.access === 'default' && <button className="care-quiet" onClick={meds.allow}><Bell size={15}/>开启浏览器通知<ChevronRight size={14}/></button>}
    <p className="care-muted">{meds.warn || meds.access === 'denied' || meds.access === 'unsupported'
      ? '浏览器通知不可用，仍可在页面内查看提醒。' : meds.access === 'granted' ? '浏览器通知已允许，通知中不显示药名。' : '默认仅在页面内提示。'}</p>
    <h3 className="ew-subheading">最近的用药记录</h3>
    {list?.history.length ? list.history.map(row => <div className="ew-log" key={row.reminder_id + row.day}>
      <span>{row.day} {row.clock} · {row.label}</span>
      <small>{status[row.result]} · 登记于 {formatStamp(row.marked_at, list.timezone)}</small>
    </div>) : <p className="care-muted">还没有登记服药情况。</p>}
  </section>
}
