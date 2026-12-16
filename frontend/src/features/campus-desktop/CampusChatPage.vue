<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterView, useRoute, useRouter } from 'vue-router'
import { campusStatus, campusScope, campusEpoch, campusLoginReason, campusRequest, CampusRequestError, leaveCampus, refreshCampusStatus } from './runtime'
import BrandLogo from '@/components/common/BrandLogo.vue'
import Icon from '@/components/common/Icon.vue'
import DesktopWindowChrome from '@/components/layout/DesktopWindowChrome.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppDialog from '@/components/ui/AppDialog.vue'
import AppInput from '@/components/ui/AppInput.vue'
import { desktopInboxLogin, desktopLogin, desktopPanel, desktopPanels, inboxTab, type DesktopPanel, type InboxTab } from './desktop-panels'
import CampusNotificationBell from './CampusNotificationBell.vue'
import MessageCampusResult from '@/features/chat/components/MessageCampusResult.vue'
import type { CampusResult } from '@/features/chat/types'
import { desktopAvatar } from './desktop-avatar'
import { playDesktopMotion } from './desktop-motion'
import './campus-chat.css'

type ChatReply = { kind:'message'; text:string; simulation:true }
  | { kind:'tool'; tool:'empty_classroom'; text:string; simulation:true; result:CampusResult }
type ChatTurn = { id:number; question:string; reply?:ChatReply; error?:string }
type Session = { id:number; title:string; pinned:boolean; draft:string; turns:ChatTurn[] }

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
  if(campusLoginReason.value==='expired')return '校园登录已失效，已清空校内会话。'
  if(campusLoginReason.value==='logout')return '已退出校园账号。'
  return ''
})
let nextSession=1, nextTurn=1
const create = (): Session => ({ id: nextSession++, title: '新建会话', pinned: false, draft:'',turns:[] })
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
const canChat=computed(()=>access.value==='authenticated'&&serviceMode.value==='synthetic-school'&&connection.value==='ready')
const prompt=computed({
  get:()=>chatSession.value?.draft??'',
  set:(value:string)=>{if(chatSession.value)chatSession.value.draft=value.slice(0,400)},
})
const composerHint=computed(()=>{
  if(canChat.value)return ''
  if(connection.value==='expired')return '请重新登录'
  if(connection.value==='unconfigured')return '未配置校园服务'
  if(connection.value==='offline')return '校园服务暂不可用'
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
}
function resetSessionScope() {
  const item=create()
  sessions.value=[item]
  selected.value=item.id
  showAll.value=false;renameItem.value=undefined;renameDraft.value='';removeItem.value=undefined
  activeTurn.value=undefined;inboxReauth.value=undefined
}
function chatError(error:unknown) {
  const code=error instanceof CampusRequestError?error.code:'client_unavailable'
  if(code==='invalid_classroom_tool_arguments')return '查询条件不完整或超出范围。请补充日期、时段；指定教室时也请写上教学楼。'
  if(code==='invalid_campus_tool_call')return '模型没有给出可执行的空教室查询，未发起教务请求。'
  if(code==='campus_model_unavailable')return '对话模型未启用，没有发起查询。'
  return '查询暂未完成，没有返回教室结果。'
}
function scrollToReply() {
  void nextTick(()=>{if(chatOpen.value&&log.value)log.value.scrollTop=log.value.scrollHeight})
}
async function sendTurn() {
  const session=chatSession.value, text=prompt.value.trim()
  if(!mounted||!chatOpen.value||!canChat.value||activeTurn.value||!session||!text)return
  const owner=session.id, id=nextTurn++, epoch=campusEpoch.value
  playDesktopMotion(document.getElementById('campus-chat-send-motion'),[
    {translate:'0 0',scale:'1',opacity:1},
    {translate:'-3px 3px',scale:'.88',opacity:1,offset:.19},
    {translate:'12px -12px',scale:'1.12',opacity:.15,offset:.55},
    {translate:'-6px 6px',scale:'.90',opacity:0,offset:.58},
    {translate:'0 0',scale:'1',opacity:1},
  ],360,'chat-send')
  session.draft=''
  if(!session.turns.length&&session.title==='新建会话')session.title=text.replace(/\s+/g,' ').slice(0,30)
  session.turns.push({id,question:text})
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
  const current=()=>mounted&&epoch===campusEpoch.value?sessions.value.find(item=>item.id===owner)?.turns.find(turn=>turn.id===id):undefined
  try {
    const reply=await campusRequest<ChatReply>('chatTurn',{text})
    const recent=current()
    if(recent)recent.reply=reply
  }catch(error) {
    const recent=current()
    if(recent)recent.error=chatError(error)
  }finally{
    if(activeTurn.value===id)activeTurn.value=undefined
    if(selected.value===owner)scrollToReply()
  }
}
function composerKey(event:KeyboardEvent){
  if(event.key==='Enter'&&!event.shiftKey&&!event.altKey&&!event.ctrlKey&&!event.metaKey&&!event.isComposing){
    event.preventDefault();void sendTurn()
  }
}
watch(selected,scrollToReply)
function togglePin(item: Session) { item.pinned=!item.pinned }
function startRename(item:Session) {renameItem.value=item.id;renameDraft.value=item.title}
function cancelRename() {renameItem.value=undefined;renameDraft.value=''}
function confirmRename() {
  const item=sessions.value.find(session=>session.id===renameItem.value)
  const title=renameDraft.value.trim()
  if(!item||!title)return
  item.title=title.slice(0,80);cancelRename()
}
function confirmRemove() {
  const id=removeItem.value
  if(id===undefined)return
  sessions.value=sessions.value.filter(item=>item.id!==id)
  if(!sessions.value.length)sessions.value=[create()]
  if(selected.value===id)selected.value=sessions.value[0]!.id
  removeItem.value=undefined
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
watch(campusEpoch,()=>resetSessionScope(),{flush:'sync'})
onMounted(()=>{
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
  mounted=false
  media?.removeEventListener('change',syncLayout)
  window.removeEventListener('keydown',onKey)
  window.removeEventListener('focus',checkActiveCampus)
  document.removeEventListener('visibilitychange',checkActiveCampus)
  window.removeEventListener('campus-startup-revealed',focusAfterStartup)
})
</script>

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
            title="会话仅保留在当前窗口" @click="historyOpen=!historyOpen">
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
            :data-service-mode="serviceMode" title="仅使用合成数据，不访问真实学校">模拟环境</span>
          <span v-else-if="!loginOpen && connectionNotice" id="campus-chat-connection" class="campus-chat-connect"
            :data-connection="connection" role="status">{{connectionNotice}}</span>
          <button v-if="!loginOpen" id="campus-header-schedule" type="button" class="campus-header-schedule"
            aria-label="本学期课表" title="本学期课表" @click="navigatePanel('campus-schedule')">
            <Icon name="calendar" :size="15" /><span>课表</span>
          </button>
          <CampusNotificationBell v-if="!loginOpen" :route-key="route.path" :requested-tab="browserInbox" @close="closeInbox" @sign-in="inboxLogin" />
          <DesktopWindowChrome />
        </div>
      </header>

      <div ref="mainContent" id="campus-live-main" class="campus-live-main" tabindex="-1" :aria-label="pageTitle">
      <div v-show="chatOpen" class="campus-chat-route-body" :inert="!chatOpen" :aria-hidden="!chatOpen?'true':undefined">
      <div v-if="accountNotice||accountError" class="campus-chat-alerts">
        <p v-if="accountNotice" id="campus-chat-account-notice" :data-reason="campusLoginReason" role="status">{{accountNotice}}</p>
        <p v-if="accountError" class="campus-chat-response-error" role="alert">{{accountError}}</p>
      </div>

      <div v-show="chatOpen" class="campus-chat-workspace" :inert="!chatOpen">
        <div ref="log" class="campus-chat-log" role="log" aria-label="校园问答记录" aria-live="polite" aria-relevant="additions text">
          <div v-if="chatLayout==='empty'" class="campus-chat-welcome">
            <BrandLogo :size="38" />
            <h2>向桂电校园提问</h2>
          </div>
          <div v-else class="campus-chat-thread">
            <article v-for="turn in chatSession?.turns" :key="turn.id" class="campus-chat-turn">
              <p class="campus-chat-question" :data-desktop-motion-message="turn.id">{{turn.question}}</p>
              <div v-if="turn.reply" class="campus-chat-reply">
                <span class="sr-only">{{turn.reply.kind==='tool'?'空教室工具 · 模拟':'模拟回复'}}</span>
                <p class="campus-chat-answer">{{turn.reply.text}}</p>
                <div v-if="turn.reply.kind==='tool'" data-tool="empty_classroom">
                  <MessageCampusResult :result="turn.reply.result" />
                </div>
              </div>
              <p v-else-if="turn.error" class="campus-chat-response-error" role="alert">{{turn.error}}</p>
              <p v-else class="campus-chat-response-note" role="status">正在回复…</p>
            </article>
          </div>
        </div>

        <footer class="campus-chat-dock">
          <form class="campus-chat-composer" aria-label="提问" :aria-busy="activeTurn!==undefined" @submit.prevent="sendTurn">
            <div class="campus-chat-field">
              <textarea id="campus-chat-question" ref="composer" v-model="prompt" maxlength="400" rows="2"
                placeholder=" " :disabled="!canChat" :aria-describedby="composerHint?'campus-chat-composer-hint':undefined" @keydown="composerKey" />
              <label for="campus-chat-question" class="campus-chat-field-label">输入问题</label>
            </div>
            <div class="campus-chat-composer-actions">
              <span v-if="prompt.length">{{prompt.length}} / 400</span>
              <button id="campus-chat-send" data-desktop-motion="off" type="submit" class="campus-chat-action" aria-label="发送消息"
                :disabled="!canChat||activeTurn!==undefined||!prompt.trim()"><span id="campus-chat-send-motion" aria-hidden="true" class="campus-chat-send-motion"><Icon name="send" :size="19" /></span></button>
            </div>
          </form>
          <div id="campus-chat-scope" class="campus-chat-scope" :data-access="access">
            <span v-if="composerHint" id="campus-chat-composer-hint" role="status">{{composerHint}}</span>
            <button v-if="access==='guest'" id="campus-chat-guest-login" type="button" :disabled="accountBusy"
              @click="account">{{connection==='expired'?'重新登录':'校园登录'}}</button>
          </div>
        </footer>
      </div>
      </div>
      <div v-if="!chatOpen" class="campus-nested-route">
        <RouterView v-slot="{ Component }">
          <component :is="Component" :key="route.name" v-bind="route.name==='campus-profile'?{sessionCount:sessions.length}:{}" @sign-in="openLogin" />
        </RouterView>
      </div>
      </div>
    </main>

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
