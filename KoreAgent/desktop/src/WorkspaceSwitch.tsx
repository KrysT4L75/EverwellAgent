import { useIsMutating } from '@tanstack/react-query'
import { ArrowLeftRight, HeartPulse } from 'lucide-react'
import { useConfirmAction } from './ConfirmDialog'
import { workspace, workspaceUrl } from './apiConfig'

export default function WorkspaceSwitch({ busy, dirty = false }: { busy: boolean, dirty?: boolean }) {
  const confirm = useConfirmAction()
  const writing = useIsMutating() > 0
  const care = workspace === 'care'
  const label = care ? '通用助手' : '慢病管理'
  const change = async () => {
    const draft = dirty || !!document.querySelector<HTMLTextAreaElement>('.composer textarea')?.value.trim()
    if (busy || writing || draft) {
      const yes = await confirm({
        title: `切换到${label}？`,
        message: (busy || writing ? '当前还有操作在进行，切换可能中断回复或确认。' : '') +
          (draft ? '未保存的内容会丢失。' : '') + '两个工作区的对话和记录相互独立。',
        confirmLabel: '仍要切换',
      })
      if (!yes) return
    }
    // Reload so no message buffer, RPC subscription, draft or query cache crosses the boundary.
    window.location.replace(workspaceUrl(window.location.href, care ? 'general' : 'care'))
  }
  return <button className={care ? 'care-switch' : 'general-switch'} onClick={change}
    aria-label={`切换到${label}`} title={`切换到${label} · 两个工作区的对话和记录相互独立`}>
    {care ? <ArrowLeftRight size={17}/> : <HeartPulse size={18}/>}<span>{label}</span>
  </button>
}
