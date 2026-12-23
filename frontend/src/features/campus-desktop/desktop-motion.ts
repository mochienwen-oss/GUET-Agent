import { watch } from 'vue'
import { reduceInteractionMotion } from './desktop-settings'

const reduced=matchMedia('(prefers-reduced-motion: reduce)')
const contrast=matchMedia('(forced-colors: active)')
const byTarget=new WeakMap<Element,Map<string,Animation>>()
const active=new Set<Animation>()
export function playDesktopMotion(target:Element|null|undefined, frames:Keyframe[], duration=320, channel='action'){
  if(!target?.isConnected||reduceInteractionMotion.value||reduced.matches||contrast.matches||document.hidden||typeof target.animate!=='function')return
  let channels=byTarget.get(target)
  if(!channels){channels=new Map();byTarget.set(target,channels)}
  channels.get(channel)?.cancel()
  const motion=target.animate(frames,{duration,easing:'cubic-bezier(.2,.65,.32,1)'})
  motion.id='desktop-'+channel
  channels.set(channel,motion);active.add(motion)
  const release=()=>{active.delete(motion);if(channels.get(channel)===motion)channels.delete(channel)}
  motion.addEventListener('finish',release,{once:true});motion.addEventListener('cancel',release,{once:true})
  return motion
}
export function bindDesktopActionMotion(){
  function cancelIfNeeded(){if(reduceInteractionMotion.value||reduced.matches||contrast.matches||document.hidden)for(const effect of active)effect.cancel()}
  watch(reduceInteractionMotion,cancelIfNeeded,{flush:'sync'})
  reduced.addEventListener('change',cancelIfNeeded);contrast.addEventListener('change',cancelIfNeeded)
  document.addEventListener('visibilitychange',cancelIfNeeded)
  document.addEventListener('click',event=>{
    if(!event.isTrusted||!(event.target instanceof Element))return
    const target=event.target.closest('button,a[href],summary,[role=button],input:is([type=checkbox],[type=radio])')
    if(!target||target.matches(':disabled,[aria-disabled=true],[aria-busy=true],.is-loading,#campus-notification-bell,.window-button,.campus-chat-scrim')||
      target.closest('[inert],[data-desktop-motion=off],#campus-startup'))return
    if(target.matches('input:is([type=checkbox],[type=radio])')){
      playDesktopMotion(target,[{scale:'1'},{scale:'.75',offset:.23},{scale:'1.3',offset:.62},{scale:'1'}],300,'toggle')
      return
    }
    if(target.matches('.campus-chat-history-toggle,[role=tab],.campus-chat-nav-item')){
      playDesktopMotion(target.querySelector('svg')||target,[{translate:'0 0',scale:'1'},{translate:'4px -2px',scale:'1.23',offset:.35},{translate:'0 0',scale:'1'}],300,'glyph')
      return
    }
    const primary=target.matches('button[type=submit],#campus-chat-account,.btn--primary')
    playDesktopMotion(target,[
      {scale:'1',translate:'0 0'},{scale:primary?'.90':'.94',translate:'0 2px',offset:.24},
      {scale:primary?'1.035':'1.015',translate:'0 -1px',offset:.66},{scale:'1',translate:'0 0'},
    ],primary?340:280,primary?'confirm':'tap')
    if(primary)playDesktopMotion(target.querySelector('svg'),[
      {transform:'translate(0,0)'},{transform:'translate(4px,-4px) scale(1.14)',offset:.39},{transform:'translate(0,0)'},
    ],320,'confirm-glyph')
  },true)
}
