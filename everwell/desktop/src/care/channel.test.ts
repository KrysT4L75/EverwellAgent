import { describe, expect, it, vi } from 'vitest'
import { destination, medicationDraft } from './channel'
import { due } from './Medication'

describe('home conversation', () => {
  it('defaults to chat, routes by intent and retains the current channel for followups', () => {
    for (const text of ['你好', '看一下项目', '列出工作区文件', '最近周末去哪里玩？'])
      expect(destination(text, 'auto')).toBe('general')
    for (const text of ['今天早餐前血糖 6.2','LDL-C 是什么','我想知道明天的用药安排','胸口剧痛','突然说不出话','嘴角歪了','我有三高'])
      expect(destination(text, 'auto', 'general')).toBe('care')
    expect(destination('刚才说的那个单位', 'auto', 'care')).toBe('care')
    expect(destination('帮我写一个 Python 脚本', 'auto', 'care')).toBe('general')
    expect(destination('列出工作区文件', 'care')).toBe('care')
    expect(destination('整理血压表格', 'general')).toBe('general')
    expect(destination('整理我今天的血压文件', 'auto')).toBe('care')
  })
})

describe('local medication reminders', () => {
  it('previews the local date, never schedules a model run', () => {
    vi.useFakeTimers()
    try {
      vi.setSystemTime(new Date('2026-12-31T18:55:00Z'))
      const draft = (text: string) => medicationDraft(text, 'Asia/Shanghai')
      expect(draft('每天晚上八点提醒我吃药')).toEqual({label:'吃药',clock:'20:00',repeat:'daily',first_day:'2027-01-01'})
      expect(draft('明早七点半提醒我吃降压药')).toEqual({label:'降压药',clock:'07:30',repeat:'once',first_day:'2027-01-02'})
      expect(draft('明天 09:15 提醒我服药')?.clock).toBe('09:15')
      expect(draft('每晚十点提醒我服药')?.clock).toBe('22:00')
      expect(draft('每天提醒我吃药')?.clock).toBe('')
      expect(draft('早上八点和晚上九点提醒我吃药')?.clock).toBe('')
      expect(draft('25:30提醒我吃药')?.clock).toBe('')
      expect(draft('后天十点提醒我吃药')?.first_day).toBe('')
      expect(medicationDraft('明天八点提醒我吃药','America/New_York')?.first_day).toBe('2027-01-01')
    } finally { vi.useRealTimers() }
  })
  it('keeps denials, questions and urgent symptoms out of reminder creation', () => {
    for (const text of ['不要提醒我吃药了','我不想收到吃药提醒','删除吃药提醒','现在胸口痛，提醒我服药','吃药提醒怎么关？','写一段吃药提醒的 Python 程序'])
      expect(medicationDraft(text,'Asia/Shanghai')).toBeNull()
  })
  it('uses the profile day and only flags an active, unrecorded dose', () => {
    const day='2026-12-31'
    const row={id:'1',label:'例',first_day:day,clock:'08:00',repeat:'daily',state:'active',notified:0,result:null} as const
    expect(due(row,day,'07:59')).toBe(false)
    expect(due(row,day,'08:00')).toBe(true)
    expect(due({...row,repeat:'once'},'2027-01-01','08:00')).toBe(false)
    expect(due({...row,result:'taken'},day,'08:00')).toBe(false)
    expect(due({...row,result:'skipped'},day,'08:00')).toBe(false)
    expect(due({...row,state:'paused'},day,'08:00')).toBe(false)
  })
})
