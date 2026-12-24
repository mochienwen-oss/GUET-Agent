<script setup lang="ts">
import { notificationAutoRefresh as auto } from './desktop-settings'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import Icon from '@/components/common/Icon.vue'
import { parseAt } from '@/features/campus/portal/format'
import CampusPortalList, { type ServicePortalItem } from './CampusPortalList.vue'
import { campusEpoch, CampusRequestError, campusRequest, campusScope, campusStatus } from './runtime'
import { playDesktopMotion } from './desktop-motion'
import type { InboxTab } from './desktop-panels'

const props=defineProps<{ routeKey:string; requestedTab?:InboxTab }>()
const emit=defineEmits<{ close:[]; 'sign-in':[tab:InboxTab,reauth:boolean] }>()
const tabs=[{name:'notifications',label:'校园通知'},{name:'todos',label:'教学待办'}] as const
type PortalSource = 'todo'|'bulletin'|'notification'
type PortalState = 'ok'|'needs_login'|'failed'
type Snapshot={todos:ServicePortalItem[];notifications:ServicePortalItem[];bulletins:ServicePortalItem[];fetched_at:string;sources?:Record<PortalSource, PortalState>}
type Stage='idle'|'ready'|'unavailable'|'failed'
const anchor=ref<HTMLButtonElement>(), panel=ref<HTMLElement>()
const open=ref(false), positioned=ref(false), tab=ref<InboxTab>('notifications')
const placement=ref({left:'12px',top:'60px',width:'420px',maxHeight:'450px'})
const school=computed(()=>campusScope.value==='school'&&campusStatus.value.authenticated)
const data=ref<Snapshot>(), state=ref<Stage>('idle'), busy=ref(false), note=ref('')
const mfa=ref<'needed'|'code'|'school'|''>(''), otp=ref('')
const foreground=ref(false)
const exams=ref<{title:string;when?:string;due?:string;detail?:string}[]>(),examNote=ref(''),examBusy=ref(false)
async function showExams(){if(examBusy.value||!school.value)return;const epoch=campusEpoch.value;examBusy.value=true;examNote.value=''
 try{const out=await campusRequest<{items:NonNullable<typeof exams.value>}>('upcomingExams')
   if(epoch===campusEpoch.value)exams.value=out.items
 }catch{if(epoch===campusEpoch.value)examNote.value='课表考试标记暂时读不到。'}
 finally{if(epoch===campusEpoch.value)examBusy.value=false}}
const reduceMotion=window.matchMedia('(prefers-reduced-motion: reduce)')
let bellMotion:Animation|undefined
let bellMotionSource:'activation'|'unread'|undefined
const currentTime=ref(Date.now()), seenAnnouncementAt=ref(0), viewCutoff=ref(0)
let serial=0, pendingOpen:InboxTab|undefined

function time(text?:string|null){return parseAt(text)?.getTime()||0}
const pending=computed(()=>data.value?.todos.filter(row=>time(row.due)===0||time(row.due)>currentTime.value).length??0)
const unread=computed(()=>data.value?.notifications.filter(row=>row.unread===true).length??0)
const fresh=computed(()=>data.value?.bulletins.filter(row=>time(row.at)>seenAnnouncementAt.value).length??0)
const badge=computed(()=>school.value&&data.value?pending.value+unread.value+fresh.value:null)
const label=computed(()=>badge.value===null?'校园通知与待办':`校园通知与待办，${unread.value} 条未读通知，${pending.value} 件待办，${fresh.value} 条新公告`)
const tabSources=computed<PortalSource[]>(()=>tab.value==='todos'?['todo']:['notification','bulletin'])
const unavailableSources=computed(()=>tabSources.value.filter(name=>data.value?.sources&&data.value.sources[name]!=='ok'))
const listState=computed(()=>state.value==='ready'&&unavailableSources.value.length===tabSources.value.length?'failed':state.value)
const listNote=computed(()=>{
  const names={todo:'教学待办',notification:'校园通知',bulletin:'课程公告'}
  return state.value==='ready'&&unavailableSources.value.length
    ?unavailableSources.value.map(name=>names[name]+(data.value?.sources?.[name]==='needs_login'?'需要教学平台重新验证。':'暂未读到，不能判断是否有记录。')).join('')
    :note.value
})
function displayCount(value:number){return value>99?'99+':String(value)}
const rows=computed(()=>!data.value?undefined:tab.value==='todos'
  ?data.value.todos.map(row=>({...row,source:'todo' as const}))
  :[...data.value.notifications.map(row=>({...row,source:'notification' as const})),
     ...data.value.bulletins.map(row=>({...row,source:'bulletin' as const,
       newLocal:time(row.at)>(open.value?viewCutoff.value:seenAnnouncementAt.value)}))])

function position() {
  if(!open.value||!anchor.value)return
  const rect=anchor.value.getBoundingClientRect(), w=document.documentElement.clientWidth, h=document.documentElement.clientHeight
  const gap=12, width=Math.max(0,Math.min(448,w-gap*2))
  const left=Math.min(w-gap-width,Math.max(gap,rect.right-width)), top=rect.bottom+8
  placement.value={left:Math.round(left)+'px',top:Math.round(top)+'px',width:Math.round(width)+'px',
    maxHeight:Math.max(0,Math.floor(h-top-gap))+'px'}
  positioned.value=true
}
function focusTab(value=tab.value) {
  void nextTick(()=>{if(open.value)document.getElementById('campus-notification-tab-'+value)?.focus({preventScroll:true})})
}
function layoutReady(){return document.getElementById('campus-content')?.dataset.startupReady!=='false'}
function show(value:InboxTab='notifications'){
  if(!layoutReady()){pendingOpen=value;return}
  pendingOpen=undefined
  if(!open.value){viewCutoff.value=seenAnnouncementAt.value;positioned.value=false}
  currentTime.value=Date.now()
  tab.value=value
  open.value=true
  position()
  // A legacy route or sign-in can remount the header. Wait for actual anchor
  // geometry before displaying or focusing the panel.
  void nextTick(()=>{ if(open.value){position();focusTab(value)} })
}
function stopBellMotion(){
  bellMotion?.cancel()
  bellMotion=undefined
  bellMotionSource=undefined
}
function ringBell(source:'activation'|'unread'){
  const icon=anchor.value?.querySelector('svg')
  if(!icon||reduceMotion.matches||document.visibilityState!=='visible'||typeof icon.animate!=='function')return
  if(source==='unread'&&bellMotionSource==='activation'&&bellMotion?.playState==='running')return
  // Each activation restarts the swing, including a quick second click.
  stopBellMotion()
  bellMotionSource=source
  const amplitudes=source==='activation'?[0,-24,19,-11,5,0]:[0,-12,9,-5,2,0]
  bellMotion=icon.animate(amplitudes.map((angle,i)=>({
    transform:'rotate('+angle+'deg)',offset:[0,.17,.39,.61,.80,1][i],
    easing:'cubic-bezier(.29,.03,.36,1)',
  })),{duration:source==='activation'?420:360})
}
function onMotionPreference(){if(reduceMotion.matches)stopBellMotion()}
function activateBell(){
  ringBell('activation')
  if(open.value)dismiss(true)
  else show()
}
function startupReady(){if(pendingOpen)show(pendingOpen)}
function rememberAnnouncements(){
  // Local indicator only. Viewing announcements never modifies school-side read state.
  if(!open.value||tab.value!=='notifications'||state.value!=='ready'||!data.value||
      document.visibilityState!=='visible')return
  const dates=data.value.bulletins.map(item=>time(item.at)).filter(t=>t<=Date.now())
  seenAnnouncementAt.value=Math.max(seenAnnouncementAt.value,...dates)
}
function dismiss(returnFocus=false, notify=true) {
  pendingOpen=undefined
  if(!open.value)return
  rememberAnnouncements()
  open.value=false;otp.value='';busy.value=false;serial++
  if(notify)emit('close')
  if(returnFocus)void nextTick(()=>anchor.value?.focus({preventScroll:true}))
}
function select(next:InboxTab) {
  if(next===tab.value)return
  const direction=next==='todos'?1:-1
  rememberAnnouncements()
  if(next==='notifications')viewCutoff.value=seenAnnouncementAt.value
  tab.value=next
  void nextTick(()=>{if(tab.value===next&&open.value)playDesktopMotion(
    panel.value?.querySelector('.bell-tab-content-motion'),[
      {translate:(direction*18)+'px 0',opacity:.58},{translate:'0 0',opacity:1},
    ],310,'tab-content')})
  focusTab(next)
}
function keyTab(event:KeyboardEvent) {
  let next:InboxTab
  if(event.key==='Home')next='notifications'
  else if(event.key==='End')next='todos'
  else if(event.key==='ArrowLeft'||event.key==='ArrowRight')next=tab.value==='notifications'?'todos':'notifications'
  else return
  event.preventDefault();select(next)
}
function onEscape(event:KeyboardEvent) {
  if(event.key==='Escape'&&open.value){event.preventDefault();event.stopPropagation();dismiss(true)}
}
function contains(target:EventTarget|null){
  return target instanceof Node&&(anchor.value?.contains(target)||panel.value?.contains(target))
}
function onOutside(event:Event){if(open.value&&!contains(event.target)) dismiss(false)}
function onForeground(){
  foreground.value=document.visibilityState==='visible'&&document.hasFocus()
  if(!foreground.value)otp.value=''
}
function login(reauth=false){const where=tab.value;dismiss(false);emit('sign-in',where,reauth)}
function resetMode(){
  stopBellMotion()
  dismiss(false,false)
  serial++;data.value=undefined;state.value='idle';note.value=mfa.value=otp.value=''
  busy.value=false;exams.value=undefined;examNote.value='';examBusy.value=false;seenAnnouncementAt.value=viewCutoff.value=0
}

function code(error:unknown){return error instanceof CampusRequestError?error.code:'service_unavailable'}
function say(error:unknown){
  switch(code(error)){
    case 'offline': case 'timeout': case 'portal_origin_unavailable': return '暂时无法联系教学平台，请稍后重试。'
    case 'portal_read_unavailable': return '已登录校园，但教学平台记录读取失败，不代表没有通知或待办。'
    case 'portal_mfa_challenge_active': return '仍有一条有效验证码，请继续填写。'
    case 'portal_mfa_method_unavailable': return '当前教学平台验证方式暂不可用。'
    case 'portal_item_unavailable': case 'user_activation_required': return '这条记录的原页已失效，请刷新后本人点击。'
    case 'rate_limited': return '操作太频繁，请稍后重试。'
    default:return '教学平台暂未返回可用数据，请重试。'
  }
}
function failPortal(error:unknown){
  data.value=undefined;otp.value=''
  switch(code(error)){
    case 'portal_mfa_required':
      state.value='unavailable';mfa.value='needed';note.value='教学平台需单独验证，校园登录仍有效。';break
    case 'portal_school_login_required':
      state.value='unavailable';mfa.value='school';note.value='请重新登录后查看教学平台记录。';break
    default:
      state.value='failed';mfa.value='';note.value=say(error)
  }
}
async function action(work:(active:()=>boolean)=>Promise<void>, onError:(reason:unknown)=>void=failPortal){
  if(!open.value||!school.value||busy.value)return
  const ticket=++serial, epoch=campusEpoch.value
  const active=()=>ticket===serial&&epoch===campusEpoch.value&&open.value&&school.value
  busy.value=true
  try{await work(active)}catch(error){if(active())onError(error)}
  finally{if(active())busy.value=false}
}
async function read(active:()=>boolean,force=false){
  const overview=await campusRequest<Snapshot>(force?'portalRefresh':'portalOverview')
  if(!active())return
  if(!overview||![overview.todos,overview.notifications,overview.bulletins].every(Array.isArray))throw new Error('invalid overview')
  data.value=overview
  currentTime.value=Date.now();state.value='ready';mfa.value='';note.value=''
}
function refresh(){return action(read)}
function manualRefresh(){return action(active=>read(active,true))}
function startMfa(){
  return action(async active=>{
    const reply=await campusRequest<{required:boolean}>('portalMfaStart')
    if(!active())return
    if(!reply.required){await read(active);return}
    mfa.value='code';note.value='验证码仅用于本次教学平台验证。'
    void nextTick(()=>document.getElementById('campus-portal-mfa-code')?.focus({preventScroll:true}))
  },error=>{
    if(code(error)==='portal_mfa_challenge_active'){mfa.value='code';note.value=say(error)}
    else failPortal(error)
  })
}
function verifyMfa(){
  if(!/^\d{4,8}$/.test(otp.value)||busy.value)return
  const codeValue=otp.value;otp.value=''
  return action(async active=>{
    await campusRequest('portalMfaVerify',{code:codeValue})
    if(active())await read(active)
  },error=>{
    if(code(error)==='portal_school_login_required')failPortal(error)
    else {mfa.value='needed';note.value='验证未通过，请重新获取教学平台验证码后再试。'}
  })
}
function openItem(row:ServicePortalItem){
  if(!row.canOpen||!row.source)return
  return action(async active=>{
    const result=await campusRequest<{opened:boolean;simulated:boolean}>('openPortalItem',{id:row.id,source:row.source})
    if(active())note.value=result.opened?'已打开教学平台原页。':result.simulated?'合成演示：已核验目标，未打开浏览器。':'这条原页暂时不可用。'
  },error=>{note.value=say(error)})
}

watch([()=>props.routeKey,()=>props.requestedTab],([,requested],old)=>{
  if(old?.[0]&&old[0]!==props.routeKey) dismiss(false,false)
  if(requested)show(requested)
}, {immediate:true,flush:'post'})
watch(campusEpoch,resetMode,{flush:'sync'})
watch([open,auto,foreground,school,state,mfa],([shown,enabled,focused,allowed,ready,verify],_old,clean)=>{
  if(!shown||!enabled||!focused||!allowed||ready!=='ready'||verify)return
  const timer=window.setInterval(()=>{
    if(open.value&&auto.value&&school.value&&document.visibilityState==='visible'&&document.hasFocus()&&!mfa.value)void refresh()
  },60000)
  clean(()=>window.clearInterval(timer))
})
watch([open,foreground,school,auto,mfa],([shown,front,logged,enabled,verification],_,cleanup)=>{
 if(!shown||!front||!logged||!enabled||verification)return
 let stopped=false,timer=0
 async function listen(){try{
   const ev=await campusRequest<{kind:string}>('portalWait')
   if(stopped)return
   if(ev.kind==='expired'){await refresh();return}
   if(['portal','resync'].includes(ev.kind))await manualRefresh()
   if(!stopped)timer=window.setTimeout(listen,1000)
 }catch{if(!stopped)timer=window.setTimeout(listen,15000)}}
 void listen();cleanup(()=>{stopped=true;window.clearTimeout(timer);void campusRequest('cancelPortalWait').catch(()=>{})})
})
watch(badge,(count,previous)=>{
  if(!count||count<=(previous??0))return
  ringBell('unread')
})
onMounted(()=>{
  onForeground()
  reduceMotion.addEventListener('change',onMotionPreference)
  document.addEventListener('pointerdown',onOutside,true)
  document.addEventListener('focusin',onOutside)
  document.addEventListener('visibilitychange',onForeground)
  window.addEventListener('keydown',onEscape,true)
  window.addEventListener('resize',position,{passive:true})
  window.addEventListener('focus',onForeground)
  window.addEventListener('blur',onForeground)
  window.addEventListener('campus-startup-revealed',startupReady)
})
onBeforeUnmount(()=>{
  resetMode()
  reduceMotion.removeEventListener('change',onMotionPreference)
  document.removeEventListener('pointerdown',onOutside,true)
  document.removeEventListener('focusin',onOutside)
  document.removeEventListener('visibilitychange',onForeground)
  window.removeEventListener('keydown',onEscape,true)
  window.removeEventListener('resize',position)
  window.removeEventListener('focus',onForeground)
  window.removeEventListener('blur',onForeground)
  window.removeEventListener('campus-startup-revealed',startupReady)
})
</script>

<template>
  <button id="campus-notification-bell" ref="anchor" type="button" class="campus-bell-button"
    :aria-label="label" :aria-expanded="open" aria-haspopup="dialog"
    aria-controls="campus-notification-panel" title="校园通知与待办" @click="activateBell">
    <Icon name="bell" :size="17" />
    <span v-if="badge!==null&&badge>0" id="campus-notification-badge" class="bell-badge" aria-hidden="true">{{displayCount(badge)}}</span>
  </button>
  <Teleport to="#campus-content">
    <Transition name="bell-float">
      <section v-if="open && positioned" id="campus-notification-panel" ref="panel" class="campus-bell-panel" :style="placement"
        role="dialog" aria-labelledby="campus-notification-title" aria-modal="false">
        <header class="bell-head">
          <h2 id="campus-notification-title">校园消息</h2>
          <button id="campus-notification-close" type="button" aria-label="关闭通知面板" title="关闭通知面板" @click="dismiss(true)">
            <Icon name="close" :size="17" />
          </button>
        </header>
        <div class="bell-tabs" :data-tab="tab" role="tablist" aria-label="校园消息类别">
          <button v-for="choice in tabs" :id="'campus-notification-tab-'+choice.name" :key="choice.name"
            type="button" role="tab" aria-controls="campus-notification-tab-content" :aria-selected="choice.name===tab"
            :tabindex="choice.name===tab?0:-1" @click="select(choice.name)" @keydown="keyTab">
            {{choice.label}} <small v-if="choice.name==='notifications'?(unread+fresh)>0:pending>0"
              aria-hidden="true">{{displayCount(choice.name==='notifications'?unread+fresh:pending)}}</small>
          </button>
        </div>
        <div id="campus-notification-tab-content" class="bell-scroll" role="tabpanel" tabindex="0"
          :aria-labelledby="'campus-notification-tab-'+tab" :aria-busy="busy">
          <div class="bell-tab-content-motion">
          <div v-if="!school" class="bell-notice" role="status">
            <AppButton id="campus-notification-login" type="button" size="sm" variant="primary" @click="login()">登录校园账号</AppButton>
          </div>
          <template v-else>
            <CampusPortalList :key="tab" :section="tab" :items="rows" :loading="busy" :state="listState" :note="listNote"
              @refresh="manualRefresh" @open="openItem">
              <template #refresh-options>
                <label class="bell-refresh-pref" title="仅在此面板打开且处于前台时，每分钟刷新一次">
                  <input id="campus-portal-auto-refresh" v-model="auto" type="checkbox"
                    aria-description="仅在此面板打开且处于前台时，每分钟刷新一次" :disabled="!!mfa||state!=='ready'" />
                  前台自动刷新
                </label>
              </template>
            </CampusPortalList>
            <details v-if="tab==='todos'" class="bell-exams" @toggle="e=>{if((e.target as HTMLDetailsElement).open)showExams()}"><summary>课表中的近期考试</summary><p v-if="examBusy">正在读取…</p><p v-else-if="examNote" role="status">{{examNote}}</p><ul v-else-if="exams?.length"><li v-for="(exam,i) in exams" :key="i">{{exam.title}} <span>{{exam.when||exam.due}} {{exam.detail}}</span></li></ul><p v-else-if="exams">当前课表没有近期考试标记。</p></details>
            <div v-if="mfa" class="bell-notice">
              <AppButton v-if="mfa==='needed'" id="campus-portal-mfa-start" type="button" size="sm" :disabled="busy"
                @click="startMfa">获取教学平台验证码</AppButton>
              <form v-else-if="mfa==='code'" @submit.prevent="verifyMfa">
                <AppInput id="campus-portal-mfa-code" v-model="otp" label="教学平台验证码" type="password" inputmode="numeric"
                  autocomplete="one-time-code" :maxlength="8" :disabled="busy" />
                <AppButton id="campus-portal-mfa-verify" type="submit" variant="primary" size="sm" :disabled="busy||!/^\d{4,8}$/.test(otp)">验证</AppButton>
              </form>
              <AppButton v-else type="button" size="sm" @click="login(true)">重新登录校园账号</AppButton>
            </div>
          </template>
          </div>
        </div>
      </section>
    </Transition>
  </Teleport>
</template>

<style scoped>
.bell-exams{padding:8px 18px;color:var(--text-muted)}.bell-exams summary{cursor:pointer}.bell-exams li{margin:6px 0}.campus-bell-button{width:36px;height:34px;position:relative;display:grid;place-items:center;flex:none;padding:0;border:1px solid var(--border);
  border-radius:var(--radius-pill);background:var(--surface-2);color:var(--text-muted);cursor:pointer;-webkit-app-region:no-drag;app-region:no-drag;
  transition:background-color 140ms var(--ease),color 140ms var(--ease),border-color 140ms var(--ease),box-shadow 140ms var(--ease),transform 150ms var(--ease)}
.campus-bell-button:hover,.campus-bell-button[aria-expanded=true]{color:var(--accent-ink);background:var(--accent-soft);border-color:var(--accent-border)}
.campus-bell-button:hover{box-shadow:var(--shadow-xs)}
.campus-bell-button:active{transform:scale(.94);box-shadow:none}
.campus-bell-button>svg{display:block;transform-box:fill-box;transform-origin:50% 12%;overflow:visible}
.bell-badge{position:absolute;inset-block-start:-5px;inset-inline-end:-6px;display:grid;place-items:center;min-width:18px;height:18px;
  box-sizing:border-box;padding:0 4px;border-radius:var(--radius-pill);border:1px solid var(--surface);font-size:10px;font-weight:650;
  font-variant-numeric:tabular-nums;color:var(--text-on-accent);background:var(--accent)}
.campus-bell-panel{position:fixed;z-index:155;display:flex;flex-direction:column;min-width:0;overflow:hidden;background:var(--surface);
  border:1px solid var(--border-strong);border-radius:var(--radius-xl);box-shadow:var(--shadow-lg);box-sizing:border-box;color:var(--text);
  transform-origin:top right;-webkit-app-region:no-drag;app-region:no-drag}
.bell-head{display:flex;justify-content:space-between;align-items:center;gap:var(--space-3);padding:var(--space-3) var(--space-4) var(--space-2)}
.bell-head h2{margin:0;font-size:var(--fs-subtitle);font-weight:620}
.bell-head button{display:grid;place-items:center;width:32px;height:32px;border:0;border-radius:var(--radius-md);background:transparent;color:var(--text-muted);cursor:pointer}
.bell-head button:hover{background:var(--surface-2);color:var(--text)}
.bell-tabs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));padding:3px;margin:0 var(--space-4) var(--space-2);gap:3px;border:1px solid var(--border);
  border-radius:var(--radius-pill);background:var(--surface-2)}
.bell-tabs button{display:flex;align-items:center;justify-content:center;gap:var(--space-1);min-height:33px;padding:4px 6px;
  border:0;border-radius:var(--radius-pill);background:transparent;color:var(--text-muted);font:inherit;font-size:var(--fs-small);cursor:pointer}
.bell-tabs button[aria-selected=true]{background:var(--surface);box-shadow:var(--shadow-xs);color:var(--accent-ink);font-weight:650}
.bell-head button,.bell-tabs button{transition:background-color 140ms var(--ease),color 140ms var(--ease),box-shadow 140ms var(--ease),transform 140ms var(--ease)}
.bell-tabs button:hover:not([aria-selected=true]){background:var(--accent-soft);color:var(--accent-ink)}
.bell-head button:active,.bell-tabs button:active{transform:scale(.96)}
.bell-tabs small{font-variant-numeric:tabular-nums;color:var(--accent-ink)}
.bell-scroll{min-height:0;overflow:auto;overscroll-behavior:contain;padding:var(--space-2) var(--space-4) var(--space-4)}
.bell-scroll :deep(.sec){padding:0;border:0}
.bell-scroll :deep(.sec__head){gap:var(--space-1);margin-bottom:var(--space-2)}
.bell-scroll :deep(.sec__title){font-size:var(--fs-body)}
.bell-notice{padding:var(--space-3);background:var(--surface-2);border:1px solid var(--border);border-radius:var(--radius-lg);margin-block:var(--space-2)}
.bell-notice :is(h3,p){margin:0 0 var(--space-2);font-size:var(--fs-small)}
.bell-notice form,.bell-refresh-pref{display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap}
.bell-refresh-pref{margin:var(--space-1) 0 var(--space-3);color:var(--text-muted);font-size:var(--fs-small)}
.bell-refresh-pref input{accent-color:var(--accent)}
.campus-bell-button:focus-visible,.bell-head button:focus-visible,.bell-tabs button:focus-visible,.bell-scroll:focus-visible{
  outline:2px solid var(--accent);outline-offset:2px}
.bell-float-enter-active,.bell-float-leave-active{transition:opacity 240ms var(--ease),transform 300ms cubic-bezier(.19,.7,.30,1)}
.bell-float-enter-from,.bell-float-leave-to{opacity:0;transform:translateY(-13px) scale(.965)}
.bell-float-leave-active{pointer-events:none}
@media(prefers-reduced-motion:reduce){
  .campus-bell-button,.campus-bell-button:active,.bell-head button,.bell-tabs button,.bell-head button:active,.bell-tabs button:active,.bell-float-enter-active,.bell-float-leave-active{
    transition:none;animation:none;transform:none}
}
</style>
