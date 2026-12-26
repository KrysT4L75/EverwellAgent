import type { Channel, Workspace } from '../apiConfig'
import { localStamp } from './data'

// Never concatenate the two histories. A channel change on send starts a separate thread.
const health = /血压|血脂|血糖|心率|体重|慢病|慢性病|病历|用药|吃药|服药|药物|复诊|饮食记录|记录饮食|健康|三高|测量记录|餐后|空腹|糖尿|糖化|降压|胰岛素|甘油三酯|胆固醇|[\d.]+\s*(?:mmhg|mmol\/l|mg\/dl)|\d{2,3}\s*[/／]\s*\d{2,3}|心梗|中风|(?:七天|7天|一周).{0,6}记录计划|LDL|HDL|HbA1c/i
// Possible warning signs go to the local care check, which handles context and negation.
const caution = /胸.{0,9}[闷痛疼]|心口|心前区|喘不|呼吸困难|无法呼吸|憋气|头[疼痛]|昏迷|偏瘫|口角歪|嘴.{0,6}歪|脸歪|面部不对称|口齿|说不出话|说不了话|说话.{0,4}(清|困难|含)|言语|发麻|麻木|无力|抬不起|没力气|使不上劲|突然.{0,4}(失去平衡|看不|视力|走不稳)|抽搐|晕倒|昏倒|失去意识|神志|意识|不醒|不省人事|呼之不应|[昏晕]过去|吞咽|呕吐|吐个不停|烂苹果味|酮味/
const work = /(?:写|调试|执行|运行|修改|开发|重构|解释|帮我).{0,20}(?:python|javascript|typescript|程序|代码|脚本|shell|sql|简历|求职信|邮件|周报|论文|PPT)|(?:打开|读取|整理|列出|查看|查找|删除|搜索|扫描|分析).{0,15}(?:目录|文件|电脑|终端|网页|浏览器|桌面)|联网搜|上网查|搜索网页/i
export function destination(text: string, choice: Channel, current?: Workspace): Workspace {
  if (choice !== 'auto') return choice
  if (health.test(text) || caution.test(text)) return 'care'
  if (work.test(text)) return 'general'
  return current || 'general'
}

export type MedicationDraft = { label: string, clock: string, repeat: 'daily' | 'once', first_day: string }
const numbers = '零一二三四五六七八九十'
function hourNumber(value: string): number {
  if (/^\d+$/.test(value)) return Number(value)
  if (value === '两') return 2
  const [tens, ones] = value.split('十')
  if (ones === undefined) return numbers.indexOf(value)
  return (tens ? numbers.indexOf(tens) : 1) * 10 + (ones ? numbers.indexOf(ones) : 0)
}

// Only prepare a local, editable draft. The user's explicit save creates the reminder.
export function medicationDraft(input: string, timezone: string): MedicationDraft | null {
  const text = input.trim()
  if (work.test(text) || caution.test(text) || !/提醒|闹钟/.test(text) || !/吃药|服药|用药|吃.{0,10}药|服用|药片/.test(text)
      || /不用|不要|别|不必|不想|不需要|先不|无需|拒绝|不提醒|不会|没有|哪些|帮我查|能不能|不再|已经吃|设置过|查询|查看|列出|修改|改成|改为|改到|推迟|提前|停止|暂停|取消|删除|关掉|去掉|怎么|如何|有没有|是否|为什么|如果|假如|能否|忘了|已经|[?？]|胸痛|胸口|呼吸|喘不|昏迷|晕倒|过量|不适|剂量|加量|减量|停药/.test(text)) return null
  const matches = [...text.matchAll(/(凌晨|早上|上午|中午|下午|傍晚|晚上|晚间|夜里|睡前|今晚|明晚|明早|晚|早)?\s*(\d{1,2}|[零一二三四五六七八九十两]{1,3})(?:[:：](\d\d)|[点时](半|\d{1,2}分?)?)/g)]
  let clock = ''
  if (matches.length === 1) {
    const [, part, rawHour, rawMinutes, after] = matches[0]
    let hour = hourNumber(rawHour)
    const minute = after === '半' ? 30 : Number((rawMinutes || after || '0').replace('分', ''))
    if (part && /午后|下午|晚|夜里|睡前/.test(part) && hour < 12) hour += 12
    if (part === '中午' && hour >= 1 && hour < 5) hour += 12
    if ((part === '凌晨' || part === '上午') && hour === 12) hour = 0
    if (hour >= 0 && hour < 24 && minute >= 0 && minute < 60 && !/[点时][一二三四五六七八九十]/.test(text))
      clock = [hour, minute].map(n => String(n).padStart(2, '0')).join(':')
  }
  const tomorrow = /明天|明早|明晚/.test(text)
  const date = new Date(localStamp(timezone).slice(0, 10) + 'T00:00:00Z')
  date.setUTCDate(date.getUTCDate() + Number(tomorrow))
  const custom = text.match(/(?:吃|服用)([\u4e00-\u9fa5]{1,12}?(?:药|片|胶囊))(?=[，。！\s]|$)/)?.[1]
  const specific = text.match(/\d{4}-\d\d-\d\d/)?.[0]
  const first_day = specific || (/后天|星期|周[一二三四五六日天末]|月\d|隔天|每隔|\d+号/.test(text) ? '' : date.toISOString().slice(0, 10))
  return { label: custom || '吃药', repeat: /每天|每日|每晚|每早/.test(text) ? 'daily' : 'once', clock, first_day }
}
