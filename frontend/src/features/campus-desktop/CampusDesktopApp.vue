<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterView } from 'vue-router'
import BrandLogo from '@/components/common/BrandLogo.vue'
import ComposerLightHandoff, { type ComposerLightGeometry } from './ComposerLightHandoff.vue'
import ComposerRefractionHandoff from './ComposerRefractionHandoff.vue'

type ChromeStartupState={visible:boolean;startupPending:boolean}
type ChromeStartup={
  getState():Promise<ChromeStartupState>
  onState(listener:(state:ChromeStartupState)=>void):()=>void
  claimStartup():Promise<boolean>
}
type Phase='pending'|'playing'|'transition'|'static'|'revealed'
type Result='motion'|'reduced'|'skipped'
const native=(window as Window & {guetWindowChrome?:ChromeStartup}).guetWindowChrome
const motion=window.matchMedia('(prefers-reduced-motion: reduce)')
const phase=ref<Phase>('pending')
const result=ref<Result>()
const ready=computed(()=>phase.value==='revealed')
const content=ref<HTMLElement>()
const routePainted=ref(false)
const composerLight=ref<ComposerLightGeometry>()
const refracting=computed(()=>phase.value==='transition'&&!!composerLight.value)
const contrast=window.matchMedia('(forced-colors: active)')
const dock=ref<{anchor:'home'|'rail'|'none';x:number;y:number;scale:number}>({anchor:'none',x:0,y:0,scale:.84})
function measureDock(){
  const root=content.value
  if(!root)return
  const screen=root.getBoundingClientRect()
  const choices=[['home','.campus-chat-welcome .logo'],['rail','.campus-chat-brand .logo']] as const
  for(const [anchor,selector] of choices){
    const target=root.querySelector<HTMLElement>(selector)?.getBoundingClientRect()
    if(!target||target.width<=0||target.height<=0||target.top<screen.top||target.bottom>screen.bottom||
        target.left<screen.left||target.right>screen.right)continue
    dock.value={anchor,x:target.left+target.width/2-(screen.left+screen.width/2),
      y:target.top+target.height/2-(screen.top+screen.height/2),scale:Math.min(1,target.width/54)}
    return
  }
  dock.value={anchor:'none',x:0,y:0,scale:.84}
}
function measureComposerLight():ComposerLightGeometry|undefined{
  if(motion.matches||contrast.matches)return
  const root=content.value
  const home=root?.querySelector<HTMLElement>('#campus-chat-shell[data-route=campus-chat]')
  const main=home?.querySelector<HTMLElement>('.campus-chat-main')?.getBoundingClientRect()
  const box=home?.querySelector<HTMLElement>('.campus-chat-composer')
  const send=box?.querySelector<HTMLElement>('#campus-chat-send')
  if(!root||!main||!box||!send||!box.getClientRects().length||!send.getClientRects().length)return
  const outer=root.getBoundingClientRect(), r=box.getBoundingClientRect(), b=send.getBoundingClientRect()
  if(outer.width<320||r.width<160||r.height<32||b.width<=0||
     r.left<outer.left+3||r.top<outer.top+4||r.right>outer.right-3||r.bottom>outer.bottom-3)return
  // A compact/scrolling route can leave a large box inside the window but
  // clipped by an intermediate viewport. Don't trace invisible borders.
  for(let node=box.parentElement;node&&node!==root;node=node.parentElement){
    const style=getComputedStyle(node)
    if(style.overflowX==='visible'&&style.overflowY==='visible')continue
    const clip=node.getBoundingClientRect()
    const l=clip.left+node.clientLeft,t=clip.top+node.clientTop
    if(style.overflowX!=='visible'&&(r.left<l-1||r.right>l+node.clientWidth+1))return
    if(style.overflowY!=='visible'&&(r.top<t-1||r.bottom>t+node.clientHeight+1))return
  }
  const cx=b.left+b.width/2-outer.left, cy=b.top+b.height/2-outer.top
  const left=r.left-outer.left, top=r.top-outer.top+.5, bottom=r.bottom-outer.top-.5
  if(cx<=left+45||cx>=r.right-outer.left||cy<=top||cy>=bottom)return
  const radius=Math.min((bottom-top)/3,Number.parseFloat(getComputedStyle(box).borderTopLeftRadius)||14)
  const branchY=(top+bottom)/2
  const originX=Math.max(4,main.left-outer.left+5,left-58)
  const originY=Math.max(5,top-Math.min(70,(bottom-top)+17))
  const mainTurnX=Math.min(left-3,originX+13), cornerY=Math.max(originY+12,branchY-12)
  const joinX=Math.max(left+radius+16,cx-24)
  return {width:outer.width,height:outer.height,x:cx,y:cy,
    composer:{left,top,width:r.width,height:bottom-top,radius},
    trunk:`M ${originX} ${originY} Q ${mainTurnX} ${originY} ${mainTurnX} ${originY+14} V ${cornerY} Q ${mainTurnX} ${branchY} ${left} ${branchY}`,
    upper:`M ${left} ${branchY} V ${top+radius} Q ${left} ${top} ${left+radius} ${top} H ${joinX} C ${cx-8} ${top} ${cx-13} ${cy-4} ${cx} ${cy}`,
    lower:`M ${left} ${branchY} V ${bottom-radius} Q ${left} ${bottom} ${left+radius} ${bottom} H ${joinX} C ${cx-8} ${bottom} ${cx-13} ${cy+4} ${cx} ${cy}`,
  }
}
let openingWidth=0,openingHeight=0
function resizeDock(){
  if((phase.value==='playing'||phase.value==='transition')&&
      (window.innerWidth!==openingWidth||window.innerHeight!==openingHeight))reveal('skipped')
}
function onOpeningScroll(event:Event){
  if(phase.value!=='transition'||!composerLight.value)return
  const box=content.value?.querySelector('.campus-chat-composer')
  if(box&&event.target instanceof Node&&event.target.contains(box))reveal('skipped')
}
function skipForOrientation(){
  if(phase.value==='playing'||phase.value==='transition')reveal('skipped')
}
function skipIntro(){if(phase.value==='playing'||phase.value==='transition')reveal('skipped')}
function onStartupKey(event:KeyboardEvent){
  if(event.key==='Escape'&&(phase.value==='playing'||phase.value==='transition')){
    event.preventDefault();event.stopPropagation();skipIntro()
  }
}
const showRouteFallback=computed(()=>!routePainted.value&&(phase.value==='transition'||ready.value))
let routeObserver:MutationObserver|undefined
let routeDeadline:number|undefined, routeContinuation:(()=>void)|undefined
function updateRoutePaint(){
  const panels=content.value?.querySelectorAll<HTMLElement>('#campus-chat-shell, #desktop-campus-login')
  if(!panels||!Array.from(panels).some(panel=>panel.getClientRects().length>0))return
  routePainted.value=true
  if(phase.value==='playing'&&!composerLight.value)composerLight.value=measureComposerLight()
  routeObserver?.disconnect();routeObserver=undefined
  finishWaitingForRoute()
}
function finishWaitingForRoute(){
  if(routeDeadline!==undefined)window.clearTimeout(routeDeadline)
  routeDeadline=undefined
  const proceed=routeContinuation
  routeContinuation=undefined
  if(alive)proceed?.()
}
function handoffWithRoute(proceed:()=>void){
  updateRoutePaint()
  if(routePainted.value){proceed();return}
  // Local DOM readiness only. Never wait on a model or campus response here.
  routeContinuation=proceed
  routeDeadline=window.setTimeout(finishWaitingForRoute,145)
}
function retryLocalRoute(){window.location.reload()}

let state:ChromeStartupState|undefined
let alive=true, inProgress=false, claiming=false, visibilityLostWhileClaiming=false, emitted=false, revision=0, generation=0
let frame:number|undefined, watchdog:number|undefined, ending:number|undefined, bridgeFallback:number|undefined
let unsubscribe:(()=>void)|undefined

function clearScheduled(){
  if(frame!==undefined)window.cancelAnimationFrame(frame)
  if(watchdog!==undefined)window.clearTimeout(watchdog)
  if(ending!==undefined)window.clearTimeout(ending)
  if(bridgeFallback!==undefined)window.clearTimeout(bridgeFallback)
  if(routeDeadline!==undefined)window.clearTimeout(routeDeadline)
  routeDeadline=undefined;routeContinuation=undefined
  frame=watchdog=ending=bridgeFallback=undefined
}
function cancelQueued(){
  if(frame!==undefined)window.cancelAnimationFrame(frame)
  frame=undefined
  // A native claim already in flight owns this attempt until its reply arrives.
  if(!claiming){generation++;inProgress=false}
}
function reveal(outcome:Result){
  if(!alive||ready.value)return
  generation++;clearScheduled();inProgress=false
  result.value=outcome
  composerLight.value=undefined
  phase.value='revealed'
  void nextTick(()=>{
    if(!alive||emitted)return
    emitted=true
    window.dispatchEvent(new Event('campus-startup-revealed'))
  })
}
function visibleNow(){
  return !!state?.visible&&document.visibilityState==='visible'
}
function play(){
  if(!visibleNow()){reveal('skipped');return}
  if(watchdog!==undefined)window.clearTimeout(watchdog)
  watchdog=undefined
  const reduced=motion.matches
  openingWidth=window.innerWidth;openingHeight=window.innerHeight
  result.value=reduced?'reduced':'motion'
  phase.value=reduced?'static':'playing'
  if(!reduced&&routePainted.value)composerLight.value=measureComposerLight()
  // The real animation end normally lands near 1.85s. Leave a few frames of
  // watchdog slack if the local view only paints at the end of its 145ms grace.
  ending=window.setTimeout(()=>reveal(reduced?'reduced':'motion'),reduced?142:2070)
}
function animationFinished(event:AnimationEvent){
  if(phase.value==='playing'&&event.animationName.startsWith('campus-startup-build')){
    if(motion.matches){reveal('reduced');return}
    handoffWithRoute(()=>{
      if(!alive||ready.value||phase.value!=='playing')return
      if(!visibleNow()){reveal('skipped');return}
      measureDock()
      composerLight.value=measureComposerLight()
      phase.value='transition'
    })
  }else if(phase.value==='transition'&&event.animationName.startsWith('campus-startup-scene'))reveal('motion')
}
async function acquire(ticket:number){
  if(!alive||ticket!==generation||!visibleNow()||!native)return
  const seen=revision
  try{
    const current=await native.getState()
    if(!alive||ticket!==generation||ready.value)return
    if(seen===revision)state=current
  }catch{
    if(alive&&ticket===generation)reveal('skipped')
    return
  }
  if(state?.startupPending===false){reveal('skipped');return}
  if(!visibleNow()){cancelQueued();return}
  if(state?.startupPending!==true){reveal('skipped');return}

  claiming=true;visibilityLostWhileClaiming=false
  try{
    const acquired=await native.claimStartup()
    if(!alive||ticket!==generation||ready.value)return
    claiming=false;inProgress=false
    if(acquired){if(visibilityLostWhileClaiming)reveal('skipped');else play();return}
    // Another renderer or an already completed claim must never replay.
    const seenAfter=revision
    const current=await native.getState()
    if(!alive||ticket!==generation||ready.value)return
    if(seenAfter===revision)state=current
    if(!visibleNow()&&state?.startupPending===true){updateGate();return}
    reveal('skipped')
  }catch{
    if(alive&&ticket===generation){
      claiming=false;inProgress=false
      reveal('skipped')
    }
  }
}
function updateGate(){
  if(!alive||ready.value)return
  if(phase.value!=='pending'){
    if(!visibleNow())reveal(result.value??'skipped')
    return
  }
  if(!visibleNow()){
    cancelQueued()
    if(claiming)visibilityLostWhileClaiming=true
    else {
      if(watchdog!==undefined)window.clearTimeout(watchdog)
      watchdog=undefined
    }
    return
  }
  if(claiming)return
  if(state?.startupPending!==true){reveal('skipped');return}
  if(inProgress)return
  inProgress=true
  const ticket=++generation
  // Bound the time that a visible window can be left inert on native IPC failure.
  watchdog=window.setTimeout(()=>reveal('skipped'),2200)
  frame=window.requestAnimationFrame(()=>{
    frame=undefined
    if(!alive||ticket!==generation||!visibleNow())return
    frame=window.requestAnimationFrame(()=>{
      frame=undefined
      if(!alive||ticket!==generation||!visibleNow())return
      void acquire(ticket)
    })
  })
}
function accept(next:ChromeStartupState){
  if(!alive)return
  revision++;state=next;updateGate()
}
function updateMotion(){
  if(motion.matches&&(phase.value==='playing'||phase.value==='transition'))reveal('reduced')
}
function updateContrast(){
  // Do not leave a removed mask above an inert page if OS contrast changes mid-wipe.
  if(contrast.matches&&refracting.value)reveal('skipped')
}
// The browser event is only a reveal fallback, never permission to animate.
function observeBrowserVisibility(){
  if(document.visibilityState==='visible'&&!ready.value&&phase.value==='pending'&&bridgeFallback===undefined){
    bridgeFallback=window.setTimeout(()=>{
      bridgeFallback=undefined
      if(document.visibilityState==='visible'&&phase.value==='pending')reveal('skipped')
    },3000)
  }else if(document.visibilityState!=='visible'&&bridgeFallback!==undefined){
    window.clearTimeout(bridgeFallback);bridgeFallback=undefined
  }
  updateGate()
}
onMounted(()=>{
  if(content.value){
    routeObserver=new MutationObserver(updateRoutePaint)
    routeObserver.observe(content.value,{childList:true,subtree:true,attributes:true,attributeFilter:['style','hidden']})
    updateRoutePaint()
  }
  document.addEventListener('visibilitychange',observeBrowserVisibility)
  observeBrowserVisibility()
  motion.addEventListener('change',updateMotion)
  contrast.addEventListener('change',updateContrast)
  window.addEventListener('resize',resizeDock)
  window.addEventListener('orientationchange',skipForOrientation)
  window.visualViewport?.addEventListener('resize',resizeDock)
  document.addEventListener('keydown',onStartupKey)
  document.addEventListener('scroll',onOpeningScroll,true)
  if(!native||typeof native.claimStartup!=='function'){reveal('skipped');return}
  unsubscribe=native.onState(accept)
  const seen=revision
  // Subscribe before reading the snapshot, so a late snapshot cannot outrank an event.
  void native.getState().then(next=>{
    if(alive&&seen===revision)accept(next)
  }).catch(()=>{if(alive&&seen===revision)reveal('skipped')})
})
onBeforeUnmount(()=>{
  alive=false;generation++;clearScheduled()
  routeObserver?.disconnect();routeObserver=undefined
  document.removeEventListener('visibilitychange',observeBrowserVisibility)
  motion.removeEventListener('change',updateMotion)
  contrast.removeEventListener('change',updateContrast)
  window.removeEventListener('resize',resizeDock)
  window.removeEventListener('orientationchange',skipForOrientation)
  window.visualViewport?.removeEventListener('resize',resizeDock)
  document.removeEventListener('keydown',onStartupKey)
  document.removeEventListener('scroll',onOpeningScroll,true)
  unsubscribe?.()
})
</script>

<template>
  <div class="campus-desktop-app">
    <div id="campus-content" ref="content" class="campus-desktop-content" :data-startup-ready="String(ready)"
      :data-startup-result="result" :data-composer-handoff="refracting?'live':undefined" :data-startup-phase="phase" :data-startup-anchor="dock.anchor" :inert="!ready" :aria-hidden="!ready?'true':undefined">
      <RouterView />
      <section v-if="showRouteFallback" id="campus-startup-route-fallback" class="campus-startup-route-fallback" role="status">
        <BrandLogo :size="32" />
        <h1>桌面页面尚未就绪</h1>
        <p>页面还没有加载完成，可以稍候或重新打开本机界面。</p>
        <button type="button" @click="retryLocalRoute">重新加载界面</button>
      </section>
    </div>

    <div v-if="!ready" id="campus-startup" class="campus-startup" :data-startup-phase="phase" :data-anchor="dock.anchor" :data-composer-handoff="refracting?'live':undefined"
      :style="{'--intro-dx':dock.x+'px','--intro-dy':dock.y+'px','--intro-scale':dock.scale}"
      @animationend.self="animationFinished">
      <div v-if="!refracting" class="intro-field" aria-hidden="true">
        <div class="intro-page intro-page--left" />
        <div class="intro-page intro-page--right" />
      </div>
      <ComposerRefractionHandoff v-else-if="composerLight" :geometry="composerLight" />
      <div class="intro-scene" aria-hidden="true">
        <svg class="intro-map" viewBox="0 0 560 356" fill="none">
          <defs>
            <pattern id="campus-intro-blueprint" width="16" height="16" patternUnits="userSpaceOnUse">
              <path d="M16 0H0v16" fill="none" stroke="#c2d1e2" stroke-width="1" />
            </pattern>
          </defs>
          <path class="intro-map__paper" d="M44 74 72 46h412l32 32v199l-34 33H74l-30-30Z"/>
          <path class="intro-map__grid" d="M45 75 73 47h410l32 32v197l-33 33H75l-30-30Z"/>
          <path class="intro-map__axes" d="M35 110v-32l30-30m432 252 28-27v-28M84 285h101l18-18h253m-363-164h82l28-28h269M116 193v23h59l22 23h200"/>
          <path class="intro-map__fine" d="m79 249 45-40h71l64-60h177l38-38M466 239h-64l-37 32h-59l-27-27h-49M154 116h69l34 32h116l39-34h44M90 169h58"/>
          <g class="intro-map__ribbon intro-map__ribbon--west">
            <path d="M50 179h91l52-50h80l23 18h-92l-52 49H50Z" fill="#1d436f"/>
            <path d="M50 179h91l52-50h80l6 5h-84l-51 51H50Z" fill="#496f9a"/>
            <path d="M50 199h99l57-52h32l-7 7h-22l-57 52H50Z" fill="#9db8d2"/>
          </g>
          <g class="intro-map__ribbon intro-map__ribbon--east">
            <path d="M510 174h-77l-52 50h-92l-23-18h104l51-50h89Z" fill="#285586"/>
            <path d="M510 174h-77l-52 50h-92l-6-5h96l52-51h79Z" fill="#597eaa"/>
            <path d="M510 153h-88l-57 53h-32l7-7h23l56-53H510Z" fill="#afc7dd"/>
          </g>
          <path class="intro-map__edge" d="M57 90V78l22-20h34m328 240h33l30-27v-20"/>
          <g class="intro-map__signal">
            <circle cx="104" cy="232" r="3"/><circle cx="412" cy="114" r="3"/>
            <path d="m186 86 5 5-5 5-5-5zm192 176 4 4-4 4-4-4z"/>
          </g>
        </svg>
        <div id="campus-startup-logo" class="campus-startup__mark">
          <div class="intro-seal" />
          <div class="intro-mark-light"><BrandLogo :size="54" variant="light" /></div>
          <div class="intro-mark-ink"><BrandLogo :size="54" /></div>
        </div>
        <div class="intro-word"><small>SAI</small><span /><strong>桂电校园助手</strong></div>
      </div>
      <ComposerLightHandoff v-if="composerLight" :active="phase==='transition'" :geometry="composerLight" />
      <button v-if="phase==='playing'||phase==='transition'" type="button" class="intro-skip"
        aria-label="跳过开场" @click="skipIntro">跳过</button>
    </div>
  </div>
</template>

<style scoped src="./campus-startup-intro.css"></style>
