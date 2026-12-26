<script setup lang="ts">
import CampusTableTools from './CampusTableTools.vue'
import { createConversationRequests } from './conversation-request-scope'
import { mergeLatestHistory, overlapsHistory, prependHistory, type PagedHistory } from './conversation-history'
import CampusDesktopSettings from './CampusDesktopSettings.vue'
import CampusContextMeter from './CampusContextMeter.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { RouterView, useRoute, useRouter } from 'vue-router'
import { campusStatus, campusScope, campusEpoch, campusLoginReason, campusRequest, CampusRequestError, leaveCampus, refreshCampusStatus, subscribeCampusChat, type AnswerHighlight, type GuestReply } from './runtime'
import BrandLogo from '@/components/common/BrandLogo.vue'
import Icon from '@/components/common/Icon.vue'
import DesktopWindowChrome from '@/components/layout/DesktopWindowChrome.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppDialog from '@/components/ui/AppDialog.vue'
import AppInput from '@/components/ui/AppInput.vue'
import { desktopInboxLogin, desktopLogin, desktopPanel, desktopPanels, inboxTab, type DesktopPanel, type InboxTab } from './desktop-panels'
import CampusNotificationBell from './CampusNotificationBell.vue'
import MessageCampusResult from '@/features/chat/components/MessageCampusResult.vue'
import CampusReplyBody from './CampusReplyBody.vue'
import CampusRankedReply from './CampusRankedReply.vue'
import CampusSources from './CampusSources.vue'
import type { RegulationCard, RegulationsStatus } from './regulation-evidence'
import type { CampusResult } from '@/features/chat/types'
import { desktopAvatar } from './desktop-avatar'
import { playDesktopMotion } from './desktop-motion'
import './campus-chat.css'
import type { ContextUsage } from './runtime'

type ChatReply = { kind:'message'; text:string; simulation:boolean }
  | { kind:'tool'; tool:'empty_classroom'; text:string; simulation:boolean; result:CampusResult }
  | { kind:'regulation'; text:string; simulation:boolean; cards:RegulationCard[]; status:RegulationsStatus; highlights?:AnswerHighlight[] }
type FileLink = {handle:string;name:string}
type ChatTurn = { id:number; question:string; userHandle?:string; assistantHandle?:string; attachments?:FileLink[]; files?:FileLink[]; reply?:ChatReply; error?:string; retryId?:string; retryable?:boolean; statusText?:string }
type SavedConversation = { id:string; title:string; updatedAt:string }
type SavedMessage = { id:string; role:'user'|'assistant'; content:string; files?:FileLink[]; campusResult?:CampusResult; regulationCards?:RegulationCard[]; regulationsStatus?:RegulationsStatus; answerHighlights?:AnswerHighlight[] }
type SavedPage = PagedHistory<SavedMessage> & {conversation:SavedConversation}
type Session = { draftId:string; titleRevision:number; history?:PagedHistory<SavedMessage>; guestSessionId?:string; serverId?:string; attached?:{name:string;handle:string}; id:number; title:string; pinned:boolean; draft:string; turns:ChatTurn[]; contextUsage?:ContextUsage }

const router=useRouter(), route=useRoute()
const loginOpen=computed(()=>route.name==='campus-login')
const activePanel=computed(()=>desktopPanel(route.name))
const chatOpen=computed(()=>route.name==='campus-chat')
const mainContent=ref<HTMLElement>()
const pageTitle=computed(()=>loginOpen.value?'校园登录':activePanel.value.label)
const routeIcon=computed(()=>loginOpen.value?'user':activePanel.value.icon)
const navPanels=desktopPanels.filter(panel=>panel.name!=='campus-profile')
const navSelection=computed(()=>navPanels.findIndex(panel=>panel.name===route.name))
const browserInbox=computed(()=>inboxTab(route.query.inbox))
const access=computed(()=>campusStatus.value.authenticated&&campusScope.value==='school'?'authenticated':'guest')
const connection=computed(()=>{
  const state=campusStatus.value
  if(access.value==='guest'){
    if(state.state==='expired')return 'expired'
    if(state.state==='offline')return 'offline'
    return state.configured?'blocked':'unconfigured'
  }
  if(state.state==='offline')return 'offline'
  return state.configured?'ready':'unconfigured'
})
const accountName=computed(()=>campusStatus.value.name)
const serviceMode=computed(()=>campusStatus.value.serviceMode)
const accountBusy=ref(false)
const accountError=ref('')
const accountNotice=computed(()=>{
  if(access.value!=='guest')return ''
  if(campusLoginReason.value==='expired')return '校园登录已失效，重新登录后可查看原会话。'
  if(campusLoginReason.value==='logout')return '已退出校园账号。'
  return ''
})
let nextSession=1, nextTurn=1
const create = (): Session => ({ id: nextSession++, draftId:crypto.randomUUID(), titleRevision:0, title: '新建会话', pinned: false, draft:'',turns:[] })
const sessions=ref<Session[]>([create()])
const selected=ref(sessions.value[0]!.id)
const showAll=ref(false), renameItem=ref<number>(), renameDraft=ref(''), removeItem=ref<number>()
const pinnedItems=computed(()=>sessions.value.filter(item=>item.pinned))
const otherItems=computed(()=>sessions.value.filter(item=>!item.pinned))
const historyGroups=computed(()=>[
  {key:'pinned',items:pinnedItems.value},
  {key:'recent',items:showAll.value?otherItems.value:otherItems.value.slice(0,5)},
])
const inboxReauth=ref<InboxTab>()
const chatSession=computed(()=>sessions.value.find(item=>item.id===selected.value))
const chatLayout=computed(()=>chatSession.value?.turns.length?'active':'empty')
const composer=ref<HTMLTextAreaElement>(), log=ref<HTMLElement>()
const activeTurn=ref<number>()
const dashscopeProbe=computed(()=>access.value==='authenticated'&&campusStatus.value.dashscopeProbe===true)
const dashscopeLive=computed(()=>access.value==='authenticated'&&campusStatus.value.dashscopeLive===true)
const dashscopeDirect=computed(()=>access.value==='authenticated'&&dashscopeLive.value&&campusStatus.value.dashscopeDirectSend===true)
const consentDialog=ref<HTMLDialogElement>()
const pendingConsent=shallowRef<{owner:number;epoch:number;text:string}>()
let priorConsentFocus:HTMLElement|null=null

function clearConsent(restore=false) {
  pendingConsent.value=undefined
  if(consentDialog.value?.open)consentDialog.value.close()
  if(restore&&priorConsentFocus?.isConnected) {
    priorConsentFocus.focus()
    if(document.activeElement!==priorConsentFocus)composer.value?.focus()
  }
  priorConsentFocus=null
}

function editConsent() {
  clearConsent()
  composer.value?.focus()
}

function confirmConsent(event:MouseEvent) {
  if(!event.isTrusted)return
  const pending=pendingConsent.value
  if(!pending)return
  clearConsent(true)
  if(!dashscopeLive.value||pending.epoch!==campusEpoch.value||pending.owner!==chatSession.value?.id||
    pending.text!==prompt.value.trim())return
  void sendTurn(pending)
}

const probeSentence='请只回答：连接成功'
const probeSent=ref(false)
const usesFull=computed(()=>campusStatus.value.fullBackend===true)
const guestChatReady=computed(()=>access.value==='guest'&&campusScope.value==='public'&&
  !campusStatus.value.authenticated&&campusStatus.value.configured&&campusStatus.value.guestChatAvailable===true&&connection.value!=='offline')
const canChat=computed(()=>guestChatReady.value||(access.value==='authenticated'&&connection.value==='ready'&&
  (usesFull.value?campusStatus.value.chatAvailable===true:serviceMode.value==='synthetic-school')))
const historyError=ref('')
const historyBusy=ref(0)
const stopPending=ref(false)
let loadedEpoch=-1
type ChatRun = {streamId:string; epoch:number; owner:number; turn:number;received:boolean;titleRevision?:number;guest?:true;guestFinal?:GuestReply;done?:true}
const runRef=shallowRef<ChatRun>()
const conversationRequests=createConversationRequests((owner,epoch)=>
  mounted&&epoch===campusEpoch.value?sessions.value.find(item=>item.id===owner):undefined)
function finalizeGuest(run:ChatRun, turn:ChatTurn, reply:GuestReply) {
  if(run.done||runRef.value!==run||!mounted||run.epoch!==campusEpoch.value||
     access.value!=='guest'||turn.id!==run.turn||typeof reply?.text!=='string')return
  turn.reply=reply.regulation_cards?.length&&reply.regulations_status
    ?{kind:'regulation',text:reply.text,simulation:false,cards:reply.regulation_cards,status:reply.regulations_status,highlights:reply.answer_highlights}
    :{kind:'message',text:reply.text,simulation:false}
  run.done=true
}

let unsubscribeChat:(()=>void)|undefined

async function loadList() {
  const epoch=campusEpoch.value
  if(!mounted||!usesFull.value||access.value!=='authenticated'||loadedEpoch===epoch)return
  loadedEpoch=epoch
  try {
    const rows=await campusRequest<SavedConversation[]>('conversationList')
    if(!mounted||epoch!==campusEpoch.value)return
    const seen=new Set(sessions.value.map(item=>item.serverId))
    for(const row of rows) {
      if(!seen.has(row.id))sessions.value.push({...create(),serverId:row.id,title:row.title})
      seen.add(row.id)
    }
    historyError.value=''
  } catch {
    if(mounted&&epoch===campusEpoch.value){loadedEpoch=-1;historyError.value='暂时无法读取会话记录。'}
  }
}

function restoreTurns(session:Session,messages:SavedMessage[]) {
  const oldUsers=new Map(session.turns.filter(turn=>turn.userHandle).map(turn=>[turn.userHandle,turn.id]))
  const oldAssistants=new Map(session.turns.filter(turn=>turn.assistantHandle).map(turn=>[turn.assistantHandle,turn.id]))
  const turns:ChatTurn[]=[]
  for(const msg of messages) {
    if(msg.role==='user') {
      turns.push({id:oldUsers.get(msg.id)??nextTurn++,question:msg.content,userHandle:msg.id,attachments:msg.files,retryId:msg.id})
      continue
    }
    let previous=turns[turns.length-1]
    // A byte-bounded page may start with an assistant message. Keep its
    // complete text/cards/files visible; an earlier page will supply the question.
    if(!previous||previous.reply){previous={id:oldAssistants.get(msg.id)??nextTurn++,question:''};turns.push(previous)}
    previous.retryId=msg.id
    previous.assistantHandle=msg.id
    previous.files=msg.files
    const simulation=serviceMode.value==='synthetic-school'&&!dashscopeProbe.value&&!dashscopeLive.value
    previous.reply=msg.campusResult
      ?{kind:'tool',tool:'empty_classroom',text:msg.content,simulation,result:msg.campusResult}
      :msg.regulationsStatus&&msg.regulationCards
        ?{kind:'regulation',text:msg.content,simulation,cards:msg.regulationCards,status:msg.regulationsStatus,highlights:msg.answerHighlights}
        :{kind:'message',text:msg.content,simulation}
  }
  if(turns.length)turns[turns.length-1]!.retryable=true
  session.turns=turns
}

async function loadSaved(owner:number, serverId:string, before?:string) {
  const epoch=campusEpoch.value
  const isCurrent=conversationRequests.read(owner,epoch,serverId)
  const session=sessions.value.find(item=>item.id===owner&&item.serverId===serverId)
  if(!session)return
  const revision=session.titleRevision,prior=session.history
  const read=(cursor?:string)=>campusRequest<SavedPage>('conversationMessages',{id:serverId,limit:50,...(cursor?{before:cursor}:{})})
  const latest=await read(before)
  if(!isCurrent())return
  let page:PagedHistory<SavedMessage>=latest
  if(before){
    if(!prior||prior.nextBefore!==before||session.history!==prior)return
    session.history=prependHistory(prior,page)
  }else{
    // A normal send adds at most two rows. If a large answer occupies a
    // whole page, bridge only those newly committed rows, not the whole log.
    for(let n=0;n<2&&prior?.messages.length&&page.hasMore&&page.nextBefore&&!overlapsHistory(prior,page);n++){
      const earlier=await read(page.nextBefore)
      if(!isCurrent())return
      page=prependHistory(page,earlier)
    }
    session.history=mergeLatestHistory(prior,page)
  }
  if(revision===session.titleRevision)session.title=latest.conversation.title
  restoreTurns(session,session.history.messages)
  if(!before&&selected.value===owner)scrollToReply()
}

async function loadEarlier(){
  const session=chatSession.value,epoch=campusEpoch.value,pane=log.value
  if(!pane||!session?.serverId||!session.history?.hasMore||!session.history.nextBefore||
      historyBusy.value||activeTurn.value!==undefined)return
  const owner=session.id,before=session.history.nextBefore,oldHeight=pane.scrollHeight,oldTop=pane.scrollTop
  historyBusy.value++
  try{
    await loadSaved(owner,session.serverId,before)
    await nextTick()
    if(mounted&&campusEpoch.value===epoch&&selected.value===owner&&log.value===pane)
      pane.scrollTop=oldTop+Math.max(0,pane.scrollHeight-oldHeight)
  }catch{
    if(mounted&&campusEpoch.value===epoch&&selected.value===owner)historyError.value='暂时无法加载更早的会话记录。'
  }finally{if(campusEpoch.value===epoch)historyBusy.value--}
}
function onHistoryScroll(){
  if(log.value&&log.value.scrollTop<24&&!historyBusy.value&&activeTurn.value===undefined&&
      log.value.scrollHeight>log.value.clientHeight)void loadEarlier()
}

async function stopChat() {
  const run=runRef.value
  if(!run||stopPending.value)return
  stopPending.value=true
  try {await campusRequest(run.guest?'cancelGuestChatStream':'cancelChatStream',{streamId:run.streamId})}
  catch {if(runRef.value===run)historyError.value='暂时无法停止，请稍后重试。'}
  finally {if(runRef.value===run)stopPending.value=false}
}
const promptLimit=computed(()=>guestChatReady.value?240:400)
const prompt=computed({
  get:()=>chatSession.value?.draft??'',
  set:(value:string)=>{if(chatSession.value)chatSession.value.draft=value.slice(0,promptLimit.value)},
})
const composerHint=computed(()=>{
  if(guestChatReady.value)return campusStatus.value.guestCloudInterpretation===true
    ? '游客可查公开校规，云端模型使用当前游客会话；个人校园业务需登录。'
    : '游客可查公开校规，个人校园业务需登录。'
  if(dashscopeProbe.value)return probeSent.value?'已提交单次测试，不会重试。':('仅可发送「'+probeSentence+'」，将调用百炼一次。')
  if(canChat.value)return ''
  if(connection.value==='expired')return '请重新登录'
  if(connection.value==='unconfigured')return '未配置校园服务'
  if(connection.value==='offline')return '校园服务暂不可用'
  if(usesFull.value)return access.value==='guest'?'登录后使用校园问答':'模型未启用'
  return serviceMode.value==='synthetic-school'?'登录后试用模拟问答':'模型未启用'
})
const connectionNotice=computed(()=>chatOpen.value?'':({
  ready:'',blocked:'',expired:'登录已失效',
  offline:'校园服务暂不可用',unconfigured:'未配置校园服务',
})[connection.value])
const desktopSidebarOpen=ref(true), drawerOpen=ref(false), narrow=ref(false), historyOpen=ref(true)
const sidebar=ref<HTMLElement>(), sidebarToggle=ref<HTMLButtonElement>(), drawerClose=ref<HTMLButtonElement>()
const sidebarOpen=computed(()=>narrow.value?drawerOpen.value:desktopSidebarOpen.value)
const sidebarState=computed(()=>narrow.value?(drawerOpen.value?'drawer-open':'drawer-closed'):(desktopSidebarOpen.value?'open':'rail'))
const bodyId='campus-chat-sidebar'
let media: MediaQueryList | undefined
let mounted=true

const hasScopedEndpoint=computed(()=>access.value==='authenticated')
const MAX_SESSIONS=50

function syncLayout() {
  const next=Boolean(media?.matches)
  if(next===narrow.value)return
  const active=document.activeElement
  const moveFocus=next?sidebar.value?.contains(active):active===drawerClose.value
  narrow.value=next
  drawerOpen.value=false
  if(moveFocus)void nextTick(()=>{if(mounted&&narrow.value===next)sidebarToggle.value?.focus({preventScroll:true})})
}
function focusAfterStartup(){
  if(mounted&&chatOpen.value&&!browserInbox.value&&document.activeElement===document.body)void focusMainContent()
}
function toggleSidebar() {
  if(!narrow.value){desktopSidebarOpen.value=!desktopSidebarOpen.value;return}
  if(drawerOpen.value){closeMobileSidebar();return}
  drawerOpen.value=true
  void nextTick(()=>{if(mounted&&narrow.value&&drawerOpen.value)drawerClose.value?.focus({preventScroll:true})})
}
function closeMobileSidebar(focus = true) {
  if(!narrow.value||!drawerOpen.value)return
  drawerOpen.value=false
  if(focus)void nextTick(()=>{if(mounted&&narrow.value&&!drawerOpen.value)sidebarToggle.value?.focus({preventScroll:true})})
}
function drawerTab(event:KeyboardEvent){
  if(!narrow.value||!drawerOpen.value||event.key!=='Tab')return
  const items=[...sidebar.value?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')||[]]
    .filter(button=>button.tabIndex>=0&&button.getClientRects().length)
  const first=items[0],last=items[items.length-1]
  if(event.shiftKey&&document.activeElement===first&&last){event.preventDefault();last.focus()}
  else if(!event.shiftKey&&document.activeElement===last&&first){event.preventDefault();first.focus()}
}
async function newChat() {
  if(sessions.value.length>=MAX_SESSIONS) return
  const item=create()
  sessions.value.unshift(item)
  selected.value=item.id
  closeMobileSidebar(false)
  if(!chatOpen.value)await router.push({name:'campus-chat'})
  await focusMainContent()
}
async function selectChat(item: Session) {
  if(item.id!==selected.value) {
      selected.value=item.id
  }
  closeMobileSidebar(false)
  if(!chatOpen.value)await router.push({name:'campus-chat'})
  await focusMainContent()
  if(item.serverId&&runRef.value?.owner!==item.id) {
    historyBusy.value++
    const epoch=campusEpoch.value
    try {await loadSaved(item.id,item.serverId);if(epoch===campusEpoch.value&&selected.value===item.id)historyError.value=''}
    catch {if(epoch===campusEpoch.value&&selected.value===item.id)historyError.value='暂时无法读取会话记录。'}
    finally {if(epoch===campusEpoch.value)historyBusy.value--}
  }
}
function resetSessionScope() {
  const run=runRef.value
  if(run?.guest)void campusRequest('cancelGuestChatStream',{streamId:run.streamId}).catch(()=>{})
  clearConsent()
  conversationRequests.reset()
  const item=create()
  sessions.value=[item]
  selected.value=item.id
  showAll.value=false;renameItem.value=undefined;renameDraft.value='';removeItem.value=undefined
  activeTurn.value=undefined;inboxReauth.value=undefined
  runRef.value=undefined;stopPending.value=false;historyBusy.value=0;historyError.value='';actionFeedback.value='';loadedEpoch=-1
}
function chatError(error:unknown) {
  const code=error instanceof CampusRequestError?error.code:'client_unavailable'
  if(code==='invalid_classroom_tool_arguments')return '查询条件不完整或超出范围。请补充日期、时段；指定教室时也请写上教学楼。'
  if(code==='invalid_campus_tool_call')return '模型没有给出可执行的空教室查询，未发起教务请求。'
  if(code==='campus_model_unavailable')return '对话模型未启用，没有发起查询。'
  if(code==='dashscope_sensitive_input')return '检测到可能的个人信息或凭据。本条未外发，请删除后再试。'
  if(dashscopeLive.value)return '本轮未完成。系统不会自动重试。'
  return '查询暂未完成，没有返回教室结果。'
}
function scrollToReply() {
  void nextTick(()=>{
    const pane=log.value
    if(!chatOpen.value||!pane)return
    const ranked=pane.querySelector('.campus-chat-turn:last-child [data-campus-ranked-answer]')
    // Keep the start of a long inline evidence reply visible, not just its last line.
    pane.scrollTop=ranked?pane.scrollTop+ranked.getBoundingClientRect().top-pane.getBoundingClientRect().top-12:pane.scrollHeight
  })
}
async function sendTurn(approved?:{owner:number;epoch:number;text:string}, event?:Event) {
  const session=chatSession.value, text=prompt.value.trim()
  if(!mounted||!chatOpen.value||!canChat.value||activeTurn.value||!session||!text)return
  if(dashscopeProbe.value&&(probeSent.value||prompt.value!==probeSentence))return
  if(historyBusy.value)return
  const guest=guestChatReady.value
  if(guest&&(!event?.isTrusted||text.length>promptLimit.value))return
  if(dashscopeDirect.value) {
    if(!event?.isTrusted||approved)return
  } else if(!guest&&dashscopeLive.value) {
    if(!approved) {
      if(pendingConsent.value)return
      const dialog=consentDialog.value
      if(!dialog?.isConnected)return
      priorConsentFocus=document.activeElement instanceof HTMLElement?document.activeElement:null
      pendingConsent.value={owner:session.id,epoch:campusEpoch.value,text}
      try {dialog.showModal()}
      catch {clearConsent(true)}
      return
    }
    if(approved.owner!==session.id||approved.epoch!==campusEpoch.value||approved.text!==text)return
  } else if(approved)return
  if(dashscopeProbe.value)probeSent.value=true
  historyError.value=''
  const owner=session.id, id=nextTurn++, epoch=campusEpoch.value, selectedAttachment=session.attached
  playDesktopMotion(document.getElementById('campus-chat-send-motion'),[
    {translate:'0 0',scale:'1',opacity:1},
    {translate:'-3px 3px',scale:'.88',opacity:1,offset:.19},
    {translate:'12px -12px',scale:'1.12',opacity:.15,offset:.55},
    {translate:'-6px 6px',scale:'.90',opacity:0,offset:.58},
    {translate:'0 0',scale:'1',opacity:1},
  ],360,'chat-send')
  session.draft=''
  session.contextUsage=undefined
  if((guest||!usesFull.value)&&!session.turns.length&&session.title==='新建会话')session.title=text.replace(/\s+/g,' ').slice(0,30)
  session.turns.push({id,question:text,...(selectedAttachment?{attachments:[selectedAttachment]}:{})})
  activeTurn.value=id;scrollToReply()
  void nextTick(()=>{
    if(!mounted||epoch!==campusEpoch.value||!chatOpen.value||chatSession.value?.id!==owner)return
    const outgoing=log.value?.querySelector('[data-desktop-motion-message="'+id+'"]')
    playDesktopMotion(outgoing,[
      {translate:'13px 14px',scale:'.94',opacity:.55},
      {translate:'-2px -2px',scale:'1.01',opacity:1,offset:.73},
      {translate:'0 0',scale:'1',opacity:1},
    ],350,'chat-outgoing')
  })
  const current=()=>mounted&&epoch===campusEpoch.value&&(!guest||access.value==='guest')?sessions.value.find(item=>item.id===owner)?.turns.find(turn=>turn.id===id):undefined
  try {
    if(guest) {
      const run:ChatRun={streamId:crypto.randomUUID(),epoch,owner,turn:id,received:false,guest:true}
      runRef.value=run
      try {
        session.guestSessionId??=crypto.randomUUID()
        const receipt=await campusRequest<{completed:true;result?:GuestReply}>('guestChatStream',{streamId:run.streamId,message:text,sessionId:session.guestSessionId})
        const recent=current()
        if(!recent||runRef.value!==run)return
        // Native IPC invoke replies and delivered events use distinct channels.
        // Either verified terminal path may arrive first; apply it only once.
        if(receipt?.completed===true&&receipt.result)finalizeGuest(run,recent,receipt.result)
        if(!run.done)throw new CampusRequestError('incomplete_stream')
      } finally {
        if(runRef.value===run){runRef.value=undefined;stopPending.value=false}
      }
      return
    }
    if(usesFull.value) {
      await runFull(owner,id,session.serverId,{text,title:session.title,draftId:session.draftId,fileHandles:selectedAttachment?[selectedAttachment.handle]:undefined,outboundConsent:approved?true:undefined,intentional:dashscopeDirect.value})
      return
    }
    const reply=await campusRequest<ChatReply>('chatTurn',{text})
    const recent=current()
    if(recent)recent.reply=reply
  }catch(error) {
    const recent=current()
    if(recent){if(guest)recent.reply=undefined;recent.error=guest&&error instanceof CampusRequestError&&error.code==='cancelled'?'已停止回复。':guest?'\u8fd9\u6b21\u672a\u80fd\u5b8c\u6210\u6e38\u5ba2\u67e5\u8be2\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5\u3002':chatError(error)}
  }finally{
    if(activeTurn.value===id)activeTurn.value=undefined
    if(selected.value===owner)scrollToReply()
  }
}
async function runFull(owner:number, turnId:number, serverId:string|undefined, request:{text:string;title:string;draftId:string;fileHandles?:string[];outboundConsent?:true;intentional?:boolean}|{retryId:string}) {
  const initial=sessions.value.find(item=>item.id===owner)
  const priorIds=new Set(initial?.history?.messages.map(msg=>msg.id))
  const run:ChatRun={streamId:crypto.randomUUID(),epoch:campusEpoch.value,owner,turn:turnId,received:false,titleRevision:initial?.titleRevision}
  runRef.value=run
  let failure:unknown
  const body='retryId' in request?{id:serverId,retryId:request.retryId}
    :serverId?{id:serverId,text:request.text,...(request.fileHandles?{fileHandles:request.fileHandles}:{})} :{text:request.text,title:request.title,draftId:request.draftId}
  try {await campusRequest('retryId' in request?'regenerateAnswer':'intentional' in request&&request.intentional?'chatIntentionalSend':'chatStream',{streamId:run.streamId,...body,
    ...('outboundConsent' in request&&request.outboundConsent===true?{outboundConsent:true}:{})})}
  catch(error) {failure=error}
  finally {
    if(runRef.value===run){runRef.value=undefined;stopPending.value=false}
    if(mounted&&run.epoch===campusEpoch.value) {
      const session=sessions.value.find(item=>item.id===owner)
      if(session) {
        if(failure)session.contextUsage=undefined
        const optimistic=session.turns.find(turn=>turn.id===turnId)
        try {
          const serverConversation=session.serverId
          if(serverConversation)await loadSaved(owner,serverConversation)
          else if(failure)session.turns=session.turns.filter(turn=>turn.id!==turnId)
          if(failure&&run.epoch===campusEpoch.value) {
            if(selected.value===owner)historyError.value=failure instanceof CampusRequestError&&failure.code==='cancelled'?'已停止回复。':chatError(failure)
            if(optimistic&&'text' in request&&!session.draft&&!session.history?.messages.some(msg=>msg.role==='user'&&!priorIds.has(msg.id)&&msg.content===request.text))
              session.draft=request.text
          }
        } catch {
          if(run.epoch===campusEpoch.value&&selected.value===owner)historyError.value='暂时无法同步会话记录。'
        }
      }
    }
  }
}

function ensureConversation(owner:number){
  if(access.value!=='authenticated')return Promise.reject(Error('sign_in_required'))
  return conversationRequests.ensure(owner,campusEpoch.value,session=>
    campusRequest<SavedConversation>('conversationCreate',{title:session.title,draftId:session.draftId}))
}
function attachToSession(owner:number,epoch:number,file:{handle:string;name:string}|undefined) {
  if(epoch!==campusEpoch.value)return
  const session=sessions.value.find(item=>item.id===owner)
  if(session)session.attached=file
}
const actionFeedback=ref('')
function feedbackFor(owner:number,epoch:number,message:string){
  if(mounted&&selected.value===owner&&campusEpoch.value===epoch)actionFeedback.value=message
}
async function messageAction(turn:ChatTurn,format:'md'|'docx'|'copy'){
  const session=chatSession.value,epoch=campusEpoch.value
  if(!turn.reply||!session?.turns.some(item=>item.id===turn.id))return
  try{
    if(format==='copy'){await campusRequest('copyReply',{text:turn.reply.text});feedbackFor(session.id,epoch,'已复制')}
    else{const status=await campusRequest<{saved:boolean}>('exportAnswer',{id:session.serverId,handle:turn.retryId,format});feedbackFor(session.id,epoch,status.saved?'已保存文件':'已取消保存')}
  }catch{feedbackFor(session.id,epoch,'操作未完成，请重试。')}
}
async function downloadChatFile(turn:ChatTurn,file:FileLink){
  const session=chatSession.value,epoch=campusEpoch.value
  if(!session?.serverId||!session.turns.some(item=>item.id===turn.id)||
      ![...(turn.attachments??[]),...(turn.files??[])].some(item=>item.handle===file.handle))return
  try{
    const status=await campusRequest<{saved:boolean}>('downloadArtifact',{id:session.serverId,handle:file.handle})
    feedbackFor(session.id,epoch,status.saved?'已保存文件':'已取消保存')
  }catch{feedbackFor(session.id,epoch,'文件未能保存，请重试。')}
}
async function retryTurn(turn:ChatTurn) {
  const session=chatSession.value
  if(dashscopeProbe.value||!session?.serverId||!turn.retryId||!turn.retryable||!canChat.value||activeTurn.value!==undefined||historyBusy.value)return
  activeTurn.value=turn.id;historyError.value='';turn.error=undefined;session.contextUsage=undefined
  try {await runFull(session.id,turn.id,session.serverId,{retryId:turn.retryId})}
  finally {if(activeTurn.value===turn.id)activeTurn.value=undefined}
}

function composerClick(event:MouseEvent){
  if(!dashscopeDirect.value&&!guestChatReady.value)return
  event.preventDefault()
  if(event.button===0&&event.isTrusted)void sendTurn(undefined,event)
}
function composerKey(event:KeyboardEvent){
  if(event.key==='Enter'&&!event.shiftKey&&!event.altKey&&!event.ctrlKey&&!event.metaKey&&!event.isComposing){
    event.preventDefault();if(!event.repeat)void sendTurn(undefined,event)
  }
}
watch(selected,()=>{actionFeedback.value='';scrollToReply()})
function togglePin(item: Session) { item.pinned=!item.pinned }
function startRename(item:Session) {if(!item.serverId&&(runRef.value?.owner===item.id||conversationRequests.isCreating(item.id)))return;renameItem.value=item.id;renameDraft.value=item.title}
function cancelRename() {renameItem.value=undefined;renameDraft.value=''}
async function confirmRename() {
  const item=sessions.value.find(session=>session.id===renameItem.value)
  const title=renameDraft.value.trim()
  if(!item||!title)return
  if(!item.serverId&&(runRef.value?.owner===item.id||conversationRequests.isCreating(item.id)))return
  const epoch=campusEpoch.value,revision=++item.titleRevision
  try {
    const saved=item.serverId?await campusRequest<SavedConversation>('conversationRename',{id:item.serverId,title:title.slice(0,80)}):undefined
    if(epoch===campusEpoch.value&&item.titleRevision===revision){item.title=saved?.title??title.slice(0,80);cancelRename();historyError.value=''}
  } catch {if(epoch===campusEpoch.value&&item.titleRevision===revision)historyError.value='暂时无法重命名会话。'}
}
async function confirmRemove() {
  const id=removeItem.value
  if(id===undefined||activeTurn.value!==undefined)return
  const epoch=campusEpoch.value
  const saved=sessions.value.find(item=>item.id===id)?.serverId
  let cleanupComplete=true
  try {
    if(saved){const result=await campusRequest<{ok:true;cleanupComplete?:boolean}>('conversationDelete',{id:saved});cleanupComplete=result.cleanupComplete!==false}
  } catch {if(epoch===campusEpoch.value)historyError.value='暂时无法删除会话。';return}
  if(epoch!==campusEpoch.value)return
  historyError.value=''
  sessions.value=sessions.value.filter(item=>item.id!==id)
  if(!sessions.value.length)sessions.value=[create()]
  removeItem.value=undefined
  if(selected.value===id){
    const next=sessions.value[0]!
    selected.value=next.id
    if(next.serverId&&!next.history)await selectChat(next)
  }
  if(epoch!==campusEpoch.value)return
  if(!cleanupComplete)historyError.value='会话已删除，部分本地文件暂未清理。'
  if(chatOpen.value)void focusMainContent()
}
async function becomeGuest(reason:'logout'|'expired') {
  if(accountBusy.value) return
  accountBusy.value=true
  accountError.value=''
  try { await leaveCampus(reason) }
  catch { accountError.value='未能切换为游客，请重试。' }
  finally { accountBusy.value=false }
}
function openLogin(){
  if(accountBusy.value||loginOpen.value||access.value==='authenticated')return
  closeMobileSidebar(false)
  void router.push(desktopLogin(activePanel.value))
}
function account() {
  if(accountBusy.value||loginOpen.value)return
  if(access.value==='authenticated')void becomeGuest('logout')
  else openLogin()
}
function closeInbox(){
  if(!browserInbox.value)return
  const query={...route.query}
  delete query.inbox
  void router.replace({path:route.path,query})
}
async function inboxLogin(tab:InboxTab,reauth:boolean) {
  if(loginOpen.value||accountBusy.value)return
  if(access.value==='authenticated'){
    if(reauth)inboxReauth.value=tab
    return
  }
  closeMobileSidebar(false)
  await router.push(desktopInboxLogin(tab))
}
async function confirmInboxReauth(){
  const value=inboxReauth.value
  if(!value)return
  inboxReauth.value=undefined
  await leaveCampus('relogin')
  await router.push(desktopInboxLogin(value))
}
async function focusMainContent(){
  await nextTick()
  mainContent.value?.focus({preventScroll:true})
}
async function navigatePanel(name:DesktopPanel['name']){
  if(route.name!==name||browserInbox.value)await router.push({name})
  closeMobileSidebar(false)
  await focusMainContent()
}
function onKey(event:KeyboardEvent){
  if(event.key==='Escape'&&narrow.value&&sidebarOpen.value){event.preventDefault();closeMobileSidebar();return}
  if(!chatOpen.value)return
  if(event.ctrlKey&&event.shiftKey&&!event.altKey&&!event.metaKey&&event.code==='KeyN'){
    event.preventDefault()
    void newChat()
  }
}
function checkActiveCampus(){
  if(document.visibilityState==='visible'&&hasScopedEndpoint.value)void refreshCampusStatus().catch(()=>{})
}
watch([selected,chatOpen,canChat,dashscopeLive],()=>{if(pendingConsent.value)clearConsent()},{flush:'sync'})
watch(campusEpoch,()=>resetSessionScope(),{flush:'sync'})
watch([campusEpoch,usesFull,access],()=>{void loadList()})
onMounted(()=>{
  unsubscribeChat=subscribeCampusChat(event=>{
    const run=runRef.value
    if(!run||run.streamId!==event.streamId||run.epoch!==campusEpoch.value||!mounted)return
    const session=sessions.value.find(item=>item.id===run.owner)
    if(!session)return
    if(event.kind==='conversation') {
      if(!session.serverId)session.serverId=event.conversation.id
      if(session.serverId===event.conversation.id&&run.titleRevision===session.titleRevision)session.title=event.conversation.title
      return
    }
    const turn=session.turns.find(item=>item.id===run.turn)
    if(!turn)return
    if(event.kind==='context_usage') {
      if(!run.done)session.contextUsage=event.usage
      return
    }
    if(run.guest) {
      if(run.done)return
      if(event.kind==='guest_status')turn.statusText=event.text
      else if((event.kind==='delta'||event.kind==='replace')&&typeof event.text==='string') {
        turn.reply={kind:'message',text:event.kind==='replace'?event.text:(turn.reply?.text??'')+event.text,simulation:false}
      } else if(event.kind==='guest_result')run.guestFinal=event.result
      else if(event.kind==='guest_done'&&run.guestFinal)finalizeGuest(run,turn,run.guestFinal)
      if(run.owner===selected.value)scrollToReply()
      return
    }
    if(event.kind==='guest_status'||event.kind==='guest_result'||event.kind==='guest_done')return
    if(!run.received&&event.kind!=='error'){run.received=true;turn.reply=undefined}
    const simulation=serviceMode.value==='synthetic-school'&&!dashscopeProbe.value&&!dashscopeLive.value
    if(event.kind==='campus_result') {
      turn.reply={kind:'tool',tool:'empty_classroom',text:turn.reply?.text??'',simulation,result:event.campusResult}
    } else if(event.kind==='regulation_cards') {
      turn.reply={kind:'regulation',text:turn.reply?.text??'',simulation,cards:event.regulationCards,status:event.regulationsStatus,highlights:event.answerHighlights}
    } else if(event.kind!=='error'&&typeof event.text==='string') {
      const text=event.kind==='replace'?event.text:(turn.reply?.text??'')+event.text
      turn.reply=turn.reply&&turn.reply.kind!=='message'?{...turn.reply,text}:{kind:'message',text,simulation}
    }
    if(run.owner===selected.value)scrollToReply()
  })
  void loadList()
  media=window.matchMedia('(max-width: 820px)')
  syncLayout()
  media.addEventListener('change',syncLayout)
  window.addEventListener('keydown',onKey)
  window.addEventListener('focus',checkActiveCampus)
  document.addEventListener('visibilitychange',checkActiveCampus)
  // This event fires only after the startup overlay releases the main content.
  // Do not autofocus on later account navigation or if the user selected a control.
  window.addEventListener('campus-startup-revealed',focusAfterStartup,{once:true})
})
onBeforeUnmount(()=>{
  clearConsent()
  mounted=false
  unsubscribeChat?.()
  if(runRef.value)void stopChat()
  media?.removeEventListener('change',syncLayout)
  window.removeEventListener('keydown',onKey)
  window.removeEventListener('focus',checkActiveCampus)
  document.removeEventListener('visibilitychange',checkActiveCampus)
  window.removeEventListener('campus-startup-revealed',focusAfterStartup)
})
</script>
<style scoped>.campus-turn-actions{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-top:10px}.campus-turn-actions button{font:inherit;font-size:var(--fs-small);border:1px solid var(--border);border-radius:var(--radius-pill);padding:4px 10px;background:var(--surface);color:var(--text-muted);cursor:pointer}.campus-turn-actions button:hover{color:var(--accent-ink);border-color:var(--accent-border)}.campus-turn-actions button:active{transform:scale(.95)}</style>

<template>
  <div id="campus-chat-shell" :data-route="route.name" class="campus-chat-shell" :data-layout="chatLayout" :data-sidebar="sidebarState"
    :class="{ 'campus-chat-shell--narrow': narrow }">
    <button v-if="narrow" class="campus-chat-scrim" aria-hidden="true" tabindex="-1" type="button" @click="closeMobileSidebar()" />
    <aside :id="bodyId" ref="sidebar" class="campus-chat-sidebar" aria-label="校园会话侧栏"
      :role="narrow?'dialog':undefined" :aria-modal="narrow&&drawerOpen?'true':undefined"
      :inert="narrow&&!drawerOpen" :aria-hidden="narrow&&!drawerOpen?'true':undefined" @keydown="drawerTab">
      <div class="campus-chat-side-top">
        <div class="campus-chat-brand">
          <BrandLogo :size="28" />
          <div class="campus-chat-brand-text"><strong>SAI</strong><small>桂林电子科技大学</small></div>
          <button v-if="narrow" id="campus-chat-sidebar-close" ref="drawerClose" class="campus-chat-icon" type="button"
            aria-label="关闭侧栏" :aria-controls="bodyId" @click="closeMobileSidebar()"><Icon name="close" :size="18" /></button>
        </div>
        <button id="campus-chat-new" class="campus-chat-new" type="button" :disabled="sessions.length>=MAX_SESSIONS"
          aria-label="新建会话" :title="sidebarState==='rail'?'新建会话':undefined" @click="newChat">
          <Icon name="plus" :size="16" /><span class="campus-chat-side-label">新建会话</span>
        </button>
        <nav class="campus-chat-primary-nav" :data-selection="navSelection>=0" :style="{'--desktop-nav-index':Math.max(navSelection,0)}" aria-label="校园功能">
          <button v-for="panel in navPanels" :id="'campus-nav-'+panel.name.slice(7)" :key="panel.name" type="button"
            class="campus-chat-nav-item" :aria-current="route.name===panel.name?'page':undefined" :aria-label="panel.label"
            :title="sidebarState==='rail'?panel.label:undefined" @click="navigatePanel(panel.name)">
            <Icon :name="panel.icon" :size="17" /><span class="campus-chat-side-label">{{panel.label}}</span>
          </button>
        </nav>
      </div>
      <section class="campus-chat-history" aria-label="本次打开后的会话"
        :inert="sidebarState==='rail'" :aria-hidden="sidebarState==='rail'?'true':undefined">
        <header>
          <button class="campus-chat-history-toggle" type="button" :aria-expanded="historyOpen"
            :title="usesFull?'当前账号的会话':'会话仅保留在当前窗口'" @click="historyOpen=!historyOpen; void loadList()">
            <Icon :name="historyOpen?'chevronDown':'chevronRight'" :size="13" />会话
          </button>
          <span v-if="sessions.length>1">{{sessions.length}}</span>
        </header>
        <div v-show="historyOpen" class="campus-chat-history-list" :data-history-open="historyOpen">
          <template v-for="group in historyGroups" :key="group.key">
            <p v-if="group.key==='pinned'&&group.items.length" class="campus-chat-history-group"><Icon name="pin" :size="12" />置顶</p>
            <div v-for="item in group.items" :key="item.id" class="campus-chat-history-item">
              <button type="button" :data-campus-session="item.id" class="campus-chat-history-row"
                :title="item.title" :aria-current="item.id===selected?'true':undefined" @click="selectChat(item)">
                <span>{{item.title}}</span>
              </button>
              <div class="campus-chat-history-actions">
                <button type="button" :aria-label="item.pinned?'取消置顶':'置顶会话'" :title="item.pinned?'取消置顶':'置顶会话'"
                  :aria-pressed="item.pinned" @click="togglePin(item)"><Icon name="pin" :size="12" /></button>
                <button type="button" aria-label="重命名会话" title="重命名会话" @click="startRename(item)"><Icon name="edit" :size="12" /></button>
                <button type="button" aria-label="删除会话" title="删除会话" @click="removeItem=item.id"><Icon name="trash" :size="12" /></button>
              </div>
            </div>
          </template>
          <button v-if="otherItems.length>5" type="button" class="campus-chat-history-toggle campus-chat-history-more"
            :aria-expanded="showAll" @click="showAll=!showAll">{{showAll?'收起':'显示所有会话'}}</button>
        </div>
      </section>
      <div class="campus-chat-account">
        <button id="campus-nav-profile" class="campus-chat-profile-button" type="button"
          :aria-current="route.name==='campus-profile'?'page':undefined" aria-label="个人中心"
          :title="sidebarState==='rail'?'个人中心':undefined" @click="navigatePanel('campus-profile')">
          <span class="campus-chat-account-avatar" aria-hidden="true"><img v-if="access==='authenticated'&&desktopAvatar" :src="desktopAvatar" alt="" /><Icon v-else name="user" :size="17" /></span>
          <span class="campus-chat-account-meta">
            <strong>{{access==='authenticated' ? (accountName || '校园账号') : '访客'}}</strong>
            <small>个人中心 <Icon name="chevronRight" :size="11" /></small>
          </span>
        </button>
        <button id="campus-chat-account" type="button" :data-account-action="access==='authenticated'?'logout':'login'"
          :disabled="accountBusy" :inert="sidebarState==='rail'" :aria-hidden="sidebarState==='rail'?'true':undefined" @click="account">
          {{access==='authenticated'?'退出登录':campusLoginReason==='expired'?'重新登录':'校园登录'}}
        </button>
      </div>
    </aside>

    <main class="campus-chat-main" :inert="narrow && sidebarOpen">
      <header class="campus-chat-header">
        <button id="campus-chat-sidebar-toggle" ref="sidebarToggle" class="campus-chat-icon campus-chat-sidebar-toggle"
          type="button" data-desktop-motion="off" :aria-controls="bodyId" :aria-expanded="sidebarOpen"
          :aria-label="sidebarOpen?'收起侧栏':'展开侧栏'" :title="sidebarOpen?'收起侧栏':'展开侧栏'"
          @click="toggleSidebar">
          <Icon v-if="narrow" name="menu" :size="18" />
          <svg v-else viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
            <rect x="3" y="5" width="18" height="14" rx="2" /><path d="M9 5v14" class="campus-sidebar-toggle-divider" />
            <path d="m16.5 9.5-2.5 2.5 2.5 2.5" class="campus-sidebar-toggle-arrow" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
        </button>
        <div class="campus-chat-title"><Icon :name="routeIcon" :size="17" /><h1 v-if="!loginOpen">{{pageTitle}}</h1><span v-else>{{pageTitle}}</span></div>
        <div class="campus-chat-header-right">
          <span v-if="!loginOpen && serviceMode==='synthetic-school'" id="campus-chat-local-mode" class="campus-chat-connect"
            :data-service-mode="serviceMode" title="仅使用合成数据，不访问真实学校">{{dashscopeProbe?'百炼连接测试':'模拟环境'}}</span>
          <span v-else-if="!loginOpen && connectionNotice" id="campus-chat-connection" class="campus-chat-connect"
            :data-connection="connection" role="status">{{connectionNotice}}</span>
          <button v-if="!loginOpen" id="campus-header-schedule" type="button" class="campus-header-schedule"
            aria-label="本学期课表" title="本学期课表" @click="navigatePanel('campus-schedule')">
            <Icon name="calendar" :size="15" /><span>课表</span>
          </button>
          <CampusNotificationBell v-if="!loginOpen" :route-key="route.path" :requested-tab="browserInbox" @close="closeInbox" @sign-in="inboxLogin" />
          <CampusDesktopSettings v-if="!loginOpen" />
          <DesktopWindowChrome />
        </div>
      </header>

      <div ref="mainContent" id="campus-live-main" class="campus-live-main" tabindex="-1" :aria-label="pageTitle">
      <div v-show="chatOpen" class="campus-chat-route-body" :inert="!chatOpen" :aria-hidden="!chatOpen?'true':undefined">
      <div v-if="accountNotice||accountError||historyError" class="campus-chat-alerts">
        <p v-if="accountNotice" id="campus-chat-account-notice" :data-reason="campusLoginReason" role="status">{{accountNotice}}</p>
        <p v-if="historyError" class="campus-chat-response-error" role="alert">{{historyError}}</p>
        <p v-if="accountError" class="campus-chat-response-error" role="alert">{{accountError}}</p>
      </div>

      <div v-show="chatOpen" class="campus-chat-workspace" :inert="!chatOpen">
        <div ref="log" class="campus-chat-log" role="log" @scroll.passive="onHistoryScroll" aria-label="校园问答记录" aria-live="polite" aria-relevant="additions text">
          <div v-if="chatLayout==='empty'" class="campus-chat-welcome">
            <BrandLogo :size="38" />
            <h2>向桂电校园提问</h2>
          </div>
          <div v-else class="campus-chat-thread">
            <div v-if="chatSession?.history?.hasMore" class="campus-turn-actions">
              <button type="button" :disabled="historyBusy>0||activeTurn!==undefined" @click="loadEarlier">加载更早记录</button>
            </div>
            <article v-for="turn in chatSession?.turns" :key="turn.id" class="campus-chat-turn" :aria-busy="activeTurn===turn.id">
              <p v-if="turn.question" class="campus-chat-question" :data-desktop-motion-message="turn.id">{{turn.question}}</p>
              <div v-if="turn.reply" class="campus-chat-reply">
                <span class="sr-only">{{dashscopeProbe?'百炼测试回复':turn.reply.simulation?'模拟回复':'校园回复'}}</span>
                <CampusRankedReply v-if="turn.reply.kind==='regulation' && turn.reply.cards.some(card=>card.rank_group==='primary')"
                  :cards="turn.reply.cards" :interpretation="turn.reply.text" />
                <template v-else>
                  <CampusReplyBody v-if="turn.reply.text" :text="turn.reply.text" :highlights="turn.reply.kind==='regulation'&&activeTurn!==turn.id?turn.reply.highlights:undefined" />
                  <div v-if="turn.reply.kind==='tool'" data-tool="empty_classroom">
                    <MessageCampusResult :result="turn.reply.result" />
                  </div>
                  <p v-else-if="turn.reply.kind==='regulation'&&turn.reply.status==='partial'&&!turn.reply.text" class="campus-chat-answer">只找到部分原文。</p>
                  <CampusSources v-if="turn.reply.kind==='regulation'&&activeTurn!==turn.id&&chatOpen&&turn.reply.cards.length" :cards="turn.reply.cards" />
                </template>
              </div>
              <p v-else-if="turn.error" class="campus-chat-response-error" role="alert">{{turn.error}}</p>
              <p v-else-if="activeTurn===turn.id" class="campus-chat-response-note" role="status">{{turn.statusText||'正在回复…'}}</p>
              <div v-if="activeTurn!==turn.id && (turn.reply||turn.retryable||turn.attachments?.length)" class="campus-turn-actions">
                <button v-if="turn.reply?.text" type="button" @click="messageAction(turn,'copy')">复制</button>
                <template v-if="access==='authenticated' && chatSession?.serverId && turn.reply && turn.retryId">
                  <button type="button" @click="messageAction(turn,'md')">Markdown</button><button type="button" @click="messageAction(turn,'docx')">Word</button>
                </template>
                <template v-if="access==='authenticated' && chatSession?.serverId">
                  <button v-for="file in [...(turn.attachments??[]),...(turn.files??[])]" :key="file.handle" type="button" @click="downloadChatFile(turn,file)">{{file.name}}</button>
                </template>
                <button v-if="turn.retryable&&canChat&&!dashscopeProbe" type="button" :data-retry-id="turn.retryId" :disabled="activeTurn!==undefined||historyBusy>0" @click="retryTurn(turn)">重新生成</button>
              </div>
            </article>
          </div>
        </div>

        <p v-if="actionFeedback" role="status" class="campus-action-feedback">{{actionFeedback}}</p>
        <footer class="campus-chat-dock">
          <form class="campus-chat-composer" aria-label="提问" :aria-busy="activeTurn!==undefined" @submit.prevent="!dashscopeDirect&&!guestChatReady&&sendTurn(undefined,$event)">
            <div class="campus-chat-field">
              <textarea id="campus-chat-question" ref="composer" v-model="prompt" :maxlength="promptLimit" rows="2"
                placeholder=" " :disabled="!canChat" :aria-describedby="dashscopeDirect?'campus-direct-send-note':composerHint?'campus-chat-composer-hint':undefined" @keydown="composerKey" />
              <label for="campus-chat-question" class="campus-chat-field-label">输入问题</label>
            </div>
            <CampusTableTools v-if="access==='authenticated'&&usesFull&&chatSession" :key="chatSession.id" :owner="chatSession.id" :conversation="chatSession.serverId" :attached="chatSession.attached" :ensure-conversation="ensureConversation" @attached="attachToSession" />
            <div class="campus-chat-composer-actions">
              <span v-if="prompt.length">{{prompt.length}} / 400</span>
              <div class="campus-chat-composer-command">
              <CampusContextMeter :key="selected" :usage="chatSession?.contextUsage"
                :pending="activeTurn!==undefined&&chatSession?.turns.some(turn=>turn.id===activeTurn)===true" />
              <button v-if="runRef&&activeTurn!==undefined" type="button" :disabled="stopPending" @click="stopChat">停止</button>
              <button id="campus-chat-send" data-desktop-motion="off" :type="dashscopeDirect||guestChatReady?'button':'submit'" @click="composerClick" class="campus-chat-action" aria-label="发送消息"
                :disabled="!canChat||activeTurn!==undefined||historyBusy>0||!prompt.trim()||(dashscopeProbe&&(probeSent||prompt!==probeSentence))"><span id="campus-chat-send-motion" aria-hidden="true" class="campus-chat-send-motion"><Icon name="send" :size="19" /></span></button>
              </div>
            </div>
          </form>
          <div id="campus-chat-scope" class="campus-chat-scope" :data-access="access">
            <span v-if="dashscopeDirect" id="campus-direct-send-note">公开校规解读会向阿里云百炼发送本条公开问题和最多三条原文。查询本人课表、通知或待办时，也会发送本轮所需的已授权结果以组织答复；公开追问或压缩时可附已核实的公开问答摘要，不发送整段聊天历史或账号凭据。</span>
            <span v-if="composerHint" id="campus-chat-composer-hint" role="status">{{composerHint}}</span>
            <button v-if="access==='guest'" id="campus-chat-guest-login" type="button" :disabled="accountBusy"
              @click="account">{{connection==='expired'?'重新登录':'校园登录'}}</button>
          </div>
        </footer>
      </div>
      </div>
      <div v-if="!chatOpen" class="campus-nested-route">
        <RouterView v-slot="{ Component }">
          <component :is="Component" :key="route.name" @sign-in="openLogin" />
        </RouterView>
      </div>
      </div>
    </main>

    <Teleport to="body">
      <dialog v-if="!dashscopeDirect" ref="consentDialog" class="campus-consent" aria-labelledby="campus-consent-title"
        aria-describedby="campus-consent-description" @cancel.prevent="editConsent">
        <h2 id="campus-consent-title">确认发送到阿里云百炼</h2>
        <p id="campus-consent-description">公开解读会发送本条公开问题与相关校规原文；查询本人校园事务时，发送本轮所需的已授权工具结果和读取状态以组织答复。公开追问或压缩时可附已核实的公开问答摘要。不会发送账号、验证码、登录凭据或整段聊天历史。</p>
        <blockquote class="campus-consent-question">{{pendingConsent?.text}}</blockquote>
        <div class="campus-consent-actions">
          <AppButton autofocus @click="editConsent">返回编辑</AppButton>
          <AppButton id="campus-live-confirm" variant="primary" @click="confirmConsent">确认发送</AppButton>
        </div>
      </dialog>
    </Teleport>
    <AppDialog :model-value="inboxReauth!==undefined" title="重新登录校园账号" @update:model-value="value=>{if(!value)inboxReauth=undefined}">
      教学平台需要重新验证。继续会结束当前校园会话，清除这次登录的校内数据。
      <template #footer>
        <AppButton type="button" @click="inboxReauth=undefined">取消</AppButton>
        <AppButton id="campus-notification-reauth-confirm" type="button" variant="primary" @click="confirmInboxReauth">退出并重新登录</AppButton>
      </template>
    </AppDialog>

    <AppDialog :model-value="renameItem!==undefined" title="重命名会话" width="380px" @update:model-value="open=>{if(!open)cancelRename()}">
      <AppInput id="campus-session-name" v-model="renameDraft" label="会话名称" :maxlength="80" @enter="confirmRename" />
      <template #footer>
        <AppButton type="button" @click="cancelRename">取消</AppButton>
        <AppButton id="campus-session-save" type="button" variant="primary" :disabled="!renameDraft.trim()" @click="confirmRename">保存</AppButton>
      </template>
    </AppDialog>
    <AppDialog :model-value="removeItem!==undefined" title="删除会话" width="400px" @update:model-value="open=>{if(!open)removeItem=undefined}">
      仅删除本窗口的这条临时会话，不会删除 Web 记录。
      <template #footer>
        <AppButton type="button" @click="removeItem=undefined">取消</AppButton>
        <AppButton id="campus-session-delete" type="button" variant="danger" @click="confirmRemove">删除</AppButton>
      </template>
    </AppDialog>
  </div>
</template>
