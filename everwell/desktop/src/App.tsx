import { useCallback, useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Archive, Bot, Brain, CheckCircle2, ChevronRight, Clock3, Cpu, ExternalLink,
  FileOutput, MessageSquare, PauseCircle,
  Plus, RefreshCw, Search, Settings, ShieldCheck,
  X, XCircle, Zap,
} from 'lucide-react'
import { artifactContentUrl, computerScreenshotUrl } from './apiConfig'
import { approvalFacts, approvalTitle, permissionScopeLabel } from './approvalPresentation'
import { queryKeysForAgentEvent } from './eventInvalidation'
import { ConfirmProvider, useConfirmAction } from './ConfirmDialog'
import PreferencesView from './PreferencesView'
import { GeneralMemoryRow, MemoryRetrieval, type GeneralMemory } from './MemoryControls'
import RunExplorer from './RunExplorer'
import { rpc } from './rpc'
import CareApp, { type ChatAction } from './care/CareApp'
import { openUrl, Status, statusChinese } from './ChatParts'
import type { Approval, Artifact, Automation, PermissionScope, Run, Task } from './types'

export type View='chat'|'runs'|'automations'|'approvals'|'artifacts'|'computer'|'memory'|'settings'
const nav:Array<[View,string,typeof MessageSquare]>=[
  ['chat','对话',MessageSquare],['runs','运行',Archive],['automations','自动化',Clock3],
  ['approvals','审批',ShieldCheck],['artifacts','交付物',FileOutput],['computer','电脑',Cpu],
  ['memory','记忆',Brain],['settings','设置',Settings],
]

type Toast={id:number;message:string;tone:'success'|'danger'|'info'}
type Command={id:string;label:string;hint:string;run():void}
// 订阅 Host 的持久事件，并按事件类型刷新受影响的页面数据。
function useHostEvents(pushToast:(message:string,tone:Toast['tone'])=>void){
  const query=useQueryClient()
  useEffect(()=>{
    rpc.connect()
    // Token 增量由实时状态归并器处理；持久事件只刷新相关查询，避免反复拉取整条轨迹。
    const invalidate=(...keys:string[])=>keys.forEach(key=>query.invalidateQueries({queryKey:[key]}))
    const agent=rpc.on('agent.event',(event:any)=>{
      const kind=String(event?.type||'')
      invalidate(...queryKeysForAgentEvent(kind))
      if(kind==='agent_completed'&&document.hidden)window.everwell?.notify('Everwell','任务已完成')
      if(kind==='agent_failed'){window.everwell?.notify('Everwell','任务执行失败，请查看运行记录');pushToast('任务执行失败，请查看运行记录','danger')}
    })
    const run=rpc.on('run.status',()=>invalidate('runs'))
    const required=rpc.on('approval.required',(approval:any)=>{invalidate('approvals');if(approval?.ui_scope==='desktop'||approval?.tool_name?.startsWith('computer_'))window.everwell?.showApproval()})
    const resolved=rpc.on('approval.resolved',()=>invalidate('approvals'))
    const artifact=rpc.on('artifact.created',(item:any)=>{invalidate('artifacts');const message=`已生成交付物：${item?.title||'未命名'}`;window.everwell?.notify('Everwell',message);pushToast(message,'success')})
    const conversationUpdated=rpc.on('conversation.updated',(item:any)=>{invalidate('conversations');if(item?.conversation_id)query.invalidateQueries({queryKey:['conversation',item.conversation_id]})})
    return()=>{agent();run();required();resolved();artifact();conversationUpdated()}
  },[pushToast,query])
}

export default function App(){return <ConfirmProvider><AppContent/></ConfirmProvider>}

// 这里组合导航、会话、运行和审批视图，子页面通过 RPC 与 Host 通信。
function AppContent(){
  const confirmAction=useConfirmAction()
  const [view,setView]=useState<View>('chat');const [status,setStatus]=useState(rpc.status);const [palette,setPalette]=useState(false);const [hadConnection,setHadConnection]=useState(false);const [toasts,setToasts]=useState<Toast[]>([]);const [action,setAction]=useState<ChatAction>();const [focusedRunId,setFocusedRunId]=useState<string|null>(null)
  const pushToast=useCallback((message:string,tone:Toast['tone'])=>{const id=Date.now()+Math.random();setToasts(items=>[...items.slice(-3),{id,message,tone}]);window.setTimeout(()=>setToasts(items=>items.filter(item=>item.id!==id)),5000)},[])
  useHostEvents(pushToast)
  const runSummary=useQuery({queryKey:['runs','rail'],queryFn:()=>rpc.call<{runs:Run[]}>('run.list',{limit:100}).then(value=>value.runs),refetchInterval:15000,retry:false})
  const approvalSummary=useQuery({queryKey:['approvals','rail'],queryFn:()=>rpc.call<{approvals:Approval[]}>('approval.list',{status:'pending',limit:100}).then(value=>value.approvals),refetchInterval:15000,retry:false})
  const runningCount=runSummary.data?.filter(item=>['pending','running'].includes(item.status)).length||0
  const approvalCount=approvalSummary.data?.length||0
  const activeRun=runSummary.data?.find(item=>['pending','running'].includes(item.status))
  const commands:Command[]=[
    {id:'new-conversation',label:'新建会话',hint:'对话',run:()=>{setAction({conversation:''});setView('chat')}},
    {id:'mode-normal',label:'切换为执行模式',hint:'对话',run:()=>{setAction({mode:'normal'});setView('chat')}},
    {id:'mode-plan',label:'切换为计划模式',hint:'对话',run:()=>{setAction({mode:'plan'});setView('chat')}},
    ...(activeRun?[{id:'view-active-run',label:'查看当前运行',hint:activeRun.user_message.slice(0,40),run:()=>{setFocusedRunId(activeRun.id);setView('runs')}},{id:'stop-active-run',label:'中断当前运行',hint:'保留检查点',run:()=>{void confirmAction({title:'中断当前运行？',message:'当前执行将停止，已有进度会保存为检查点，可稍后恢复。',confirmLabel:'中断并保存'}).then(yes=>{if(yes)void rpc.call('run.interrupt',{run_id:activeRun.id}).catch(error=>pushToast(String(error),'danger'))})}}]:[]),
    ...nav.map(([id,label]):Command=>({id:`go-${id}`,label:`打开${label}`,hint:'页面',run:()=>setView(id)})),
  ]
  useEffect(()=>{rpc.onStatus=value=>{setStatus(value);if(value==='connected')setHadConnection(true)};rpc.connect();return()=>{rpc.onStatus=undefined}},[])
  useEffect(()=>{const key=(event:KeyboardEvent)=>{if(document.querySelector('[role="alertdialog"]'))return;if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='k'){event.preventDefault();setPalette(value=>!value)}if(event.key==='Escape')setPalette(false)};window.addEventListener('keydown',key);return()=>window.removeEventListener('keydown',key)},[])
  const chat = view === 'chat'
  return <div className={chat ? 'everwell' : 'app-shell'}>
    {!chat && <aside className="sidebar" aria-label="主导航">
      <button className="brand" title="回到对话" aria-label="回到对话" onClick={() => setView('chat')}><Bot size={20}/></button>
      <nav>{nav.map(([id,label,Icon]) => {
        const count = id === 'runs' ? runningCount : id === 'approvals' ? approvalCount : 0
        return <button key={id} aria-label={label} aria-current={view===id?'page':undefined} title={label}
          className={view===id?'active':''} onClick={()=>setView(id)}>
          <Icon size={19}/><span>{label}</span>{count>0 && <b className="nav-badge">{count}</b>}</button>
      })}</nav>
      <button className="palette-trigger" aria-label="打开操作面板" onClick={()=>setPalette(true)}><Search size={17}/><span>操作</span></button>
      <div className={`host-dot ${status}`} role="status" aria-label={`Host ${status}`}/>
    </aside>}
    <main>
      {hadConnection && status==='offline' && <div className="host-banner" role="status"><span/>本机连接已断开，正在重连…</div>}
      <CareApp active={chat} tools={nav.slice(1)} openTool={setView} openCommands={()=>setPalette(true)}
        approvals={approvalSummary.data || []} generalRuns={runSummary.data || []} action={action}
        openRun={id=>{setFocusedRunId(id);setView('runs')}}/>
      {chat ? null : view==='runs' ? <RunExplorer initialRunId={focusedRunId} onOpenConversation={id=>{
        setAction({ conversation:id });setView('chat')
      }}/> : view==='automations' ? <Automations/> : view==='approvals' ? <Approvals/> : view==='artifacts' ?
        <Artifacts/> : view==='computer' ? <Computer/> : view==='memory' ? <Memory/> : <PreferencesView/>}
    </main>
    {palette && <CommandPalette commands={commands} close={()=>setPalette(false)}/>}
    <ToastTray items={toasts} dismiss={id=>setToasts(values=>values.filter(item=>item.id!==id))}/>
  </div>
}

function CommandPalette({commands,close}:{commands:Command[];close():void}){const [term,setTerm]=useState('');const [focused,setFocused]=useState(0);const input=useRef<HTMLInputElement>(null);const previousFocus=useRef<HTMLElement|null>(document.activeElement as HTMLElement|null);useEffect(()=>{input.current?.focus();return()=>previousFocus.current?.focus()},[]);const items=commands.filter(item=>`${item.label} ${item.hint}`.toLowerCase().includes(term.trim().toLowerCase()));useEffect(()=>setFocused(0),[term]);const execute=(item:Command)=>{item.run();close()};const key=(event:React.KeyboardEvent)=>{if(event.key==='ArrowDown'){event.preventDefault();setFocused(value=>(value+1)%Math.max(1,items.length))}else if(event.key==='ArrowUp'){event.preventDefault();setFocused(value=>(value-1+items.length)%Math.max(1,items.length))}else if(event.key==='Enter'&&items[focused]){event.preventDefault();execute(items[focused])}else if(event.key==='Escape'){event.preventDefault();close()}else if(event.key==='Tab'){const controls=Array.from(event.currentTarget.querySelectorAll<HTMLElement>('input,button'));const first=controls[0],last=controls.at(-1);if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus()}else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus()}}};return <div className="modal-back" onMouseDown={event=>{if(event.target===event.currentTarget)close()}}><section className="command-palette" role="dialog" aria-modal="true" aria-labelledby="command-title" onKeyDown={key}><h2 id="command-title">操作面板</h2><label className="search-field"><Search size={16}/><input ref={input} value={term} onChange={e=>setTerm(e.target.value)} placeholder="搜索页面或操作" aria-label="搜索页面或操作"/></label><div role="listbox">{items.map((item,index)=><button role="option" aria-selected={focused===index} key={item.id} className={focused===index?'active':''} onMouseEnter={()=>setFocused(index)} onClick={()=>execute(item)}><Zap size={17}/><span>{item.label}</span><small>{item.hint}</small></button>)}{items.length===0&&<p className="palette-empty">没有匹配的操作</p>}</div><footer><span>↑ ↓ 选择</span><span>Enter 执行</span></footer><button className="close-palette" aria-label="关闭" onClick={close}><X size={16}/></button></section></div>}
function ToastTray({items,dismiss}:{items:Toast[];dismiss(id:number):void}){return <div className="toast-viewport" aria-live="polite">{items.map(item=><div className={`toast toast-${item.tone}`} role="status" key={item.id}><span>{item.message}</span><button aria-label="关闭通知" onClick={()=>dismiss(item.id)}><X size={14}/></button></div>)}</div>}
function Page({title,subtitle,actions,children}:{title:string;subtitle:string;actions?:React.ReactNode;children:React.ReactNode}){return <section className="page"><header className="page-head"><div><h1>{title}</h1><p>{subtitle}</p></div>{actions}</header><div className="page-body">{children}</div></section>}
function Empty({icon:Icon=Zap,title,hint,action}:{icon?:typeof Zap;title:string;hint:string;action?:React.ReactNode}){return <div className="empty"><Icon size={28}/><h3>{title}</h3><p>{hint}</p>{action}</div>}
function Busy(){return <div className="busy" role="status"><RefreshCw size={18}/><span>加载中</span></div>}
function ErrorBox({error}:{error:unknown}){return <div className="error-box" role="alert">{error instanceof Error?error.message:String(error)}</div>}
function Automations(){const confirmAction=useConfirmAction();const query=useQuery({queryKey:['automations'],queryFn:()=>rpc.call<{automations:Automation[]}>('automation.list',{}).then(x=>x.automations),refetchInterval:30000});const [open,setOpen]=useState(false);const action=useMutation({mutationFn:({method,id}:{method:string;id:string})=>rpc.call(method,{automation_id:id}),onSuccess:()=>query.refetch()});return <Page title="自动化" subtitle="按明确的时区定时或周期运行 Agent 工作。" actions={<button className="primary" onClick={()=>setOpen(true)}><Plus size={15}/>新建</button>}>{open&&<AutomationForm close={()=>setOpen(false)} done={()=>{setOpen(false);query.refetch()}}/>}<div className="card-grid">{query.data?.map(item=><article className="card" key={item.id}><div className="card-head"><Clock3/><Status value={item.status}/></div><h3>{item.title}</h3><p>{item.prompt}</p><dl><dt>计划</dt><dd>{scheduleLabel(item)}</dd><dt>时区</dt><dd>{item.schedule.timezone}</dd><dt>下次运行</dt><dd>{item.next_run_at?new Date(item.next_run_at).toLocaleString():'—'}</dd><dt>上次运行</dt><dd>{item.last_run_at?new Date(item.last_run_at).toLocaleString():'尚未运行'}</dd></dl><div className="card-actions">{item.status==='active'?<button onClick={()=>action.mutate({method:'automation.pause',id:item.id})}>暂停</button>:item.status==='paused'?<button onClick={()=>action.mutate({method:'automation.resume',id:item.id})}>恢复</button>:null}<button className="danger" onClick={()=>{void confirmAction({title:`取消“${item.title}”？`,message:'这项自动化将停止后续触发，已经创建的运行不受影响。',confirmLabel:'取消自动化',destructive:true}).then(yes=>{if(yes)action.mutate({method:'automation.cancel',id:item.id})})}}>取消</button></div></article>)}</div>{query.error&&<ErrorBox error={query.error}/>} {!query.isLoading&&!query.data?.length&&<Empty icon={Clock3} title="暂无自动化" hint="创建一次性、间隔或 Cron 工作。"/>}</Page>}
function scheduleLabel(item:Automation){if(item.schedule.kind==='once')return`一次 · ${item.schedule.run_at?new Date(item.schedule.run_at).toLocaleString():'未设置'}`;if(item.schedule.kind==='interval')return`每 ${item.schedule.interval_seconds} 秒`;return`Cron ${item.schedule.cron_expr}`}
function AutomationForm({close,done}:{close():void;done():void}){const [form,setForm]=useState({title:'',prompt:'',kind:'once',run_at:'',interval_seconds:'3600',cron_expr:'0 9 * * *',timezone:Intl.DateTimeFormat().resolvedOptions().timeZone||'Asia/Shanghai'});const title=useRef<HTMLInputElement>(null);useEffect(()=>{title.current?.focus();const esc=(event:KeyboardEvent)=>{if(event.key==='Escape')close()};window.addEventListener('keydown',esc);return()=>window.removeEventListener('keydown',esc)},[close]);const mutation=useMutation({mutationFn:()=>rpc.call('automation.create',{...form,run_at:form.run_at?new Date(form.run_at).toISOString():undefined,interval_seconds:Number(form.interval_seconds)||undefined}),onSuccess:done});return <div className="modal-back" onMouseDown={event=>{if(event.target===event.currentTarget)close()}}><form className="modal" role="dialog" aria-modal="true" aria-labelledby="automation-title" onSubmit={event=>{event.preventDefault();mutation.mutate()}}><h2 id="automation-title">新建自动化</h2><label>标题<input ref={title} value={form.title} onChange={e=>setForm({...form,title:e.target.value})} required/></label><label>任务<textarea value={form.prompt} onChange={e=>setForm({...form,prompt:e.target.value})} required/></label><label>类型<select value={form.kind} onChange={e=>setForm({...form,kind:e.target.value})}><option value="once">一次</option><option value="interval">间隔</option><option value="cron">Cron</option></select></label>{form.kind==='once'&&<label>运行时间<input type="datetime-local" value={form.run_at} onChange={e=>setForm({...form,run_at:e.target.value})} required/></label>}{form.kind==='interval'&&<label>间隔秒数<input type="number" min="1" value={form.interval_seconds} onChange={e=>setForm({...form,interval_seconds:e.target.value})} required/></label>}{form.kind==='cron'&&<label>Cron 表达式<input value={form.cron_expr} onChange={e=>setForm({...form,cron_expr:e.target.value})} required/></label>}<label>IANA 时区<input value={form.timezone} onChange={e=>setForm({...form,timezone:e.target.value})} required/><small>例如 Asia/Shanghai</small></label><div className="modal-actions"><button type="button" onClick={close}>取消</button><button className="primary" type="submit" disabled={mutation.isPending}>{mutation.isPending?'创建中':'创建'}</button></div>{mutation.error&&<ErrorBox error={mutation.error}/>}</form></div>}

function Approvals(){const query=useQuery({queryKey:['approvals'],queryFn:()=>rpc.call<{approvals:Approval[]}>('approval.list',{limit:100}).then(x=>x.approvals),refetchInterval:15000});const [scopes,setScopes]=useState<Record<string,PermissionScope>>({});const action=useMutation({mutationFn:({id,yes,scope}:{id:string;yes:boolean;scope:PermissionScope})=>rpc.call(yes?'approval.approve':'approval.deny',{approval_id:id,scope}),onSuccess:()=>query.refetch()});return <Page title="审批" subtitle="用可读信息审查敏感操作，并选择权限持续范围。"><div className="stack">{query.data?.map(item=><article className="approval" key={item.id}><div><div className="approval-heading"><Status value={item.status}/><code>{item.tool_name}</code></div><h3>{approvalTitle(item)}</h3><p>{item.reason}</p><small>Run {item.run_id?.slice(0,8)||'—'} · {new Date(item.created_at).toLocaleString()}{item.resolution_scope?` · ${permissionScopeLabel(item.resolution_scope)}`:''}</small><dl className="approval-facts">{approvalFacts(item.arguments).map(([key,value])=><div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl><details><summary>查看原始参数</summary><pre>{JSON.stringify(item.arguments,null,2)}</pre></details></div>{item.status==='pending'&&<div className="approval-actions"><select value={scopes[item.id]||'once'} onChange={e=>setScopes({...scopes,[item.id]:e.target.value as PermissionScope})} aria-label="允许范围">{(item.available_scopes||['once','run','conversation','global']).map(scope=><option value={scope} key={scope}>{permissionScopeLabel(scope)}</option>)}</select><button className="danger" disabled={action.isPending} onClick={()=>action.mutate({id:item.id,yes:false,scope:'once'})}><XCircle size={15}/>拒绝</button><button className="primary" disabled={action.isPending} onClick={()=>action.mutate({id:item.id,yes:true,scope:scopes[item.id]||'once'})}><CheckCircle2 size={15}/>允许</button></div>}</article>)}</div>{query.error&&<ErrorBox error={query.error}/>} {!query.isLoading&&!query.data?.length&&<Empty icon={ShieldCheck} title="没有审批请求" hint="需要确认的工具操作会出现在这里。"/>}</Page>}

function Artifacts(){const query=useQuery({queryKey:['artifacts'],queryFn:()=>rpc.call<{artifacts:Artifact[]}>('artifact.list',{limit:100}).then(x=>x.artifacts)});return <Page title="交付物" subtitle="查看 Agent 发布的文件和链接。"><div className="card-grid">{query.data?.map(item=><article className="card" key={item.id}><FileOutput/><h3>{item.title}</h3><p>{item.description||item.filename||item.source_url}</p><small>{item.kind==='file'?formatBytes(item.size_bytes):'外部链接'} · {new Date(item.created_at).toLocaleString()}</small>{item.kind==='url'&&item.source_url?<button className="primary" onClick={()=>openUrl(item.source_url!)}><ExternalLink size={14}/>打开链接</button>:<a className="button primary" href={artifactContentUrl(item.id)}>下载文件</a>}</article>)}</div>{query.error&&<ErrorBox error={query.error}/>} {!query.isLoading&&!query.data?.length&&<Empty icon={FileOutput} title="暂无交付物" hint="Agent 发布的文件和链接会显示在这里。"/>}</Page>}
function formatBytes(value:number){if(value<1024)return`${value} B`;if(value<1048576)return`${(value/1024).toFixed(1)} KB`;return`${(value/1048576).toFixed(1)} MB`}

function Computer(){const status=useQuery({queryKey:['computer'],queryFn:()=>rpc.call<any>('computer.status',{}),refetchInterval:15000});const observation=useQuery({queryKey:['observation'],queryFn:()=>rpc.call<any>('computer.latest_observation',{}),refetchInterval:10000});const permission=useMutation({mutationFn:(name:string)=>rpc.call('computer.request_permission',{permission:name}),onSuccess:()=>status.refetch()});return <Page title="电脑" subtitle="查看 macOS Computer Helper 的状态、权限、租约和最新观察。"><div className="computer-grid"><article className="card"><Cpu size={24}/><h3>Computer Runtime</h3>{status.isLoading?<Busy/>:<><Status value={status.data?.available?'available':'unavailable'}/><dl><dt>平台</dt><dd>{status.data?.platform}</dd><dt>运行时</dt><dd>{status.data?.runtime||'—'}</dd><dt>辅助功能</dt><dd>{status.data?.permissions?.accessibility}</dd><dt>屏幕录制</dt><dd>{status.data?.permissions?.screen_recording}</dd><dt>机器租约</dt><dd>{status.data?.lease?.busy?`Run ${status.data.lease.owner_run_id?.slice(0,8)}`:'空闲'}</dd></dl>{status.data?.platform==='darwin'&&<div className="permission-actions"><button disabled={permission.isPending||status.data?.permissions?.accessibility==='granted'} onClick={()=>permission.mutate('accessibility')}>请求辅助功能权限</button><button disabled={permission.isPending||status.data?.permissions?.screen_recording==='granted'} onClick={()=>permission.mutate('screen_recording')}>请求屏幕录制权限</button></div>}<p>{status.data?.reason}</p>{permission.error&&<ErrorBox error={permission.error}/>}</>}</article><article className="observation"><h3>最新观察</h3>{observation.data?.observation?<><img alt="Computer Helper 最新桌面观察" src={computerScreenshotUrl(observation.data.observation.id)}/><div className="observation-summary"><span>{observation.data.observation.elements?.length||0} 个界面元素</span><span>{observation.data.observation.windows?.length||0} 个窗口</span></div><details><summary>查看元素树数据</summary><pre>{JSON.stringify(observation.data.observation,null,2)}</pre></details></>:<Empty icon={Cpu} title="没有观察数据" hint="运行电脑控制任务后会显示截图和元素树。"/>}</article></div></Page>}

function Memory() {
  const query = useQuery({ queryKey: ['memory'], queryFn: () => rpc.call<GeneralMemory>('memory.list', {}) })
  const tasks = useQuery({ queryKey: ['tasks'], queryFn: () => rpc.call<{tasks:Task[]}>('task.list', {limit:100}).then(x=>x.tasks) })
  const [tab, setTab] = useState<'active'|'archived'>('active')
  const data = query.data
  const memories = data?.[tab] || []
  return <Page title="记忆" subtitle="这里管理日常对话的记忆。健康对话的记忆在「档案与偏好」里。">
    <div className="memory-layout"><section>
      {query.error && <ErrorBox error={query.error}/>}
      {!!data?.candidates.length && <>
        <h2>待确认</h2>
        {data.candidates.map(item => <GeneralMemoryRow key={item.id + item.revision} item={item}/>)}
      </>}
      <h2>核心记忆</h2>
      {data?.core_entries.length ? <dl className="core-entries">{data.core_entries.map(entry =>
        <div key={entry.key}><dt>{entry.key}</dt><dd>{entry.value}</dd></div>)}</dl> :
        <p className="field-note">还没有每次对话都需要参考的内容。</p>}
      <div className="memory-tabs">
        <button aria-pressed={tab === 'active'} onClick={() => setTab('active')}>已记住 {data?.active.length || 0}</button>
        <button aria-pressed={tab === 'archived'} onClick={() => setTab('archived')}>归档 {data?.archived.length || 0}</button>
      </div>
      {memories.map(item => <GeneralMemoryRow key={item.id + item.revision + item.status} item={item}/>)}
      {!query.isLoading && !memories.length && <p className="field-note">{tab === 'active' ?
        '试着在日常对话里说「请记住，我看周报时习惯先看结论」。' : '还没有归档的记忆。'}</p>}
      {!!data?.superseded.length && <details><summary>已替换的版本</summary>
        {data.superseded.map(item => <GeneralMemoryRow key={item.id} item={item}/>)}
      </details>}
      <MemoryRetrieval value={data?.retrieval}/>
    </section><section><h2>持续任务</h2><div className="stack">{tasks.data?.map(task=><article className="memory-card" key={task.id}><Status value={task.status}/><h3>{task.title}</h3><p>{task.description||task.goal}</p><ol className="task-steps">{task.steps.map(step=><li key={step.id}><Status value={step.status}/>{step.title}</li>)}</ol><small>{new Date(task.updated_at).toLocaleString()}</small></article>)}</div>{!tasks.data?.length&&<Empty title="暂无持续任务" hint="Agent 创建的计划和任务会显示在这里。"/>}</section></div></Page>}
