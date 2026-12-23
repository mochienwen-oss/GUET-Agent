<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { loginReturnInbox, loginReturnLocation, loginReturnPanel } from './desktop-panels'
import BrandLogo from '@/components/common/BrandLogo.vue'
import Icon from '@/components/common/Icon.vue'
import DesktopWindowChrome from '@/components/layout/DesktopWindowChrome.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import { playDesktopMotion } from './desktop-motion'
import { campusLoginReason, campusRequest, campusStatus, refreshCampusStatus, enterGuestCampus, enterSchoolCampus } from './runtime'

type Attempt = { challenge_id: string; expires_in: number }
type Challenge = Attempt & { captcha_required?: boolean; captcha_image?: string|null }
type SecondFactor = Attempt & { reauth_required: true; can_send_code?: boolean }
type LoginReply = Partial<SecondFactor> & { authenticated?: boolean }
type Field = 'username'|'password'|'captcha'|'code'|'resend'
const props=defineProps<{embedded?:boolean}>()
const route=useRoute(), router=useRouter(), {t}=useI18n()
const returnPanel = computed(() => loginReturnPanel(route.query.from))
const returnLabel = computed(() => {
  const tab=loginReturnInbox(route.query.from)
  return tab==='todos'?'返回教学待办':tab==='notifications'?'返回校园通知':
    returnPanel.value.name==='campus-chat'?'返回首页':'返回'+returnPanel.value.label
})
const username=ref(''), password=ref(''), captcha=ref(''), code=ref('')
const challenge=ref<Challenge>(), second=ref<SecondFactor>()
const busy=ref(false), showPassword=ref(false), error=ref(''), notice=ref('')
const errorField=ref<Field>(), remaining=ref(0)
const available=computed(()=>campusStatus.value.configured&&campusStatus.value.authAvailable)
const authRecipient=computed(()=>{
  const state=campusStatus.value
  if(!state.configured||!('authOrigin' in state)||typeof state.authOrigin!=='string')return ''
  try{
    const target=new URL(state.authOrigin)
    if (['localhost','127.0.0.1','[::1]','0.0.0.0'].includes(target.hostname)) return ''
    return target.protocol==='https:'&&!target.username&&!target.password?target.origin:''
  }catch{return ''}
})
const phase=computed(()=>second.value?'verify':challenge.value?'credentials':'account')
const stagePanel=ref<HTMLElement>(), submitTrace=ref<HTMLElement>(), codeTrace=ref<HTMLElement>()
const warning=ref<HTMLElement>(), revealGlyph=ref<HTMLElement>()
function confirmTap(){
  playDesktopMotion(submitTrace.value,[
    {transform:'translateX(-115%) scaleX(.28)',opacity:0},
    {offset:.20,transform:'translateX(-43%) scaleX(.82)',opacity:1},
    {offset:.70,transform:'translateX(166%) scaleX(1)',opacity:.84},
    {transform:'translateX(306%) scaleX(.23)',opacity:0},
  ],340,'auth-command')
}
function codeTap(){
  playDesktopMotion(codeTrace.value,[
    {transform:'translate(-21px,6px) rotate(-19deg) scale(.58)',opacity:0},
    {offset:.25,transform:'translate(-6px,0) rotate(-13deg) scale(1.05)',opacity:1},
    {offset:.65,transform:'translate(12px,-8px) rotate(-4deg) scale(1.08)',opacity:1},
    {transform:'translate(24px,-14px) scale(.68)',opacity:0},
  ],355,'auth-code')
}
watch(phase, (now,prior)=>{
  void nextTick(()=>{
    if(!alive||phase.value!==now)return
    const back=now==='account'||(prior==='verify'&&now==='credentials')
    playDesktopMotion(stagePanel.value,[
      {transform:'translateX('+(back?-16:19)+'px) scale(.976)',opacity:.62},
      {offset:.70,transform:'translateX('+(back?2:-2)+'px) scale(1.002)',opacity:1},
      {transform:'translateX(0) scale(1)',opacity:1},
    ],340,'auth-step')
  })
})
watch(showPassword,()=>void nextTick(()=>{
  if(!alive||busy.value)return
  playDesktopMotion(revealGlyph.value?.querySelector('svg'),[
    {transform:'scaleY(1)'},{offset:.35,transform:'scaleY(.38)'},{offset:.74,transform:'scaleY(1.13)'},{transform:'scaleY(1)'},
  ],280,'reveal-credential')
}))
const needsCaptcha=computed(()=>phase.value==='credentials'&&!!challenge.value?.captcha_required)
const captchaImage=computed(()=>{
  const value=challenge.value?.captcha_image
  return typeof value==='string'&&value.length<=524288&&/^data:image\/(?:png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$/i.test(value)?value:undefined
})
const reason=computed(()=>{
  switch(campusLoginReason.value){
    case 'expired': return '校园会话已过期，请重新登录。'
    case 'logout': return '已退出校园账号。'
    case 'relogin': return '请登录校园账号继续。'
    default: return ''
  }
})
const availability=computed(()=>{
  if(available.value)return ''
  if(!campusStatus.value.configured)return '未找到已验证的本机校园服务，暂不能登录。'
  if(campusStatus.value.state==='offline')return '暂时无法连接校园服务。'
  return '当前服务暂不支持校园账号登录。'
})
const safeError:Record<string,string>={
  network:'暂时无法连接校园服务，请稍后重试。', offline:'暂时无法连接校园服务，请稍后重试。',
  unavailable:'校园服务暂不可用。', unauthorized:'账号、密码或验证码未通过验证。',
  invalid_credentials:'账号或密码不正确。', invalid_password:'账号或密码不正确。',
  invalid_captcha:'图片验证码不正确，请核对或换一张。', captcha_required:'请输入图片验证码。',
  invalid_code:'二次验证码不正确，请重新输入。', code_required:'请输入二次验证码。',
  school_code_not_sent:'学校未确认验证码已发送，请稍后再试。',
  expired_challenge:'验证已过期，请重新开始。', challenge_expired:'验证已过期，请重新开始。',
  challenge_required:'验证已过期，请重新开始。', rate_limited:'尝试过于频繁，请稍后重试。',
  client_unavailable:'桌面服务暂不可用。', server_unconfigured:'尚未配置校园服务。',
  authentication_failed:'账号、密码或验证码未通过校验，请核对后重试。',
  challenge_input_required:'请输入校园服务要求的验证码。',
  auth_busy:'正在处理一次校园验证，请稍候。',
  timeout:'校园服务超时，请重试。',
  unsafe_redirect:'校园服务返回了非预期地址，已停止登录。',
  not_configured:'尚未配置校园服务，暂不能登录。', auth_unavailable:'校园账号登录暂不可用。',
}
let alive=true, version=0, completedSignIn=false
let codeTimer:number|undefined, expiryTimer:number|undefined

let focusAfterBusy:Field|undefined
function focusField(field:Field){
  if(busy.value){focusAfterBusy=field;return}
  void nextTick(()=>{if(alive)document.getElementById('desktop-login-'+field)?.focus()})
}
watch(busy,pending=>{
  if(pending||!focusAfterBusy)return
  const field=focusAfterBusy
  focusAfterBusy=undefined;focusField(field)
})
function resetFeedback(){error.value='';notice.value='';errorField.value=undefined}
function complain(text:string,field?:Field){
  error.value=text;errorField.value=field;if(field)focusField(field)
  void nextTick(()=>{
    if(!alive||error.value!==text)return
    playDesktopMotion(warning.value,[
      {transform:'translateX(0)'},{offset:.17,transform:'translateX(-8px)'},
      {offset:.36,transform:'translateX(7px)'},{offset:.56,transform:'translateX(-5px)'},
      {offset:.78,transform:'translateX(3px)'},{transform:'translateX(0)'},
    ],330,'auth-warning')
  })
}
function errorCode(cause:unknown){
  if(typeof cause==='object'&&cause!==null&&'code' in cause&&typeof cause.code==='string')return cause.code
  return ''
}
function clearCountdown(){if(codeTimer!==undefined)window.clearInterval(codeTimer);codeTimer=undefined;remaining.value=0}
function startCountdown(seconds:number){
  clearCountdown()
  const deadline=Date.now()+seconds*1000
  remaining.value=seconds
  codeTimer=window.setInterval(()=>{
    remaining.value=Math.max(0,Math.ceil((deadline-Date.now())/1000))
    if(!remaining.value)clearCountdown()
  },250)
}
function clearSecrets(){
  password.value='';captcha.value='';code.value='';showPassword.value=false
}
function clearAttempt(){
  const previous=second.value??challenge.value, user=username.value.trim()
  challenge.value=undefined;second.value=undefined
  clearCountdown();clearSecrets()
  if(expiryTimer!==undefined)window.clearTimeout(expiryTimer)
  expiryTimer=undefined
  return previous?{username:user,challenge_id:previous.challenge_id}:undefined
}
function abandonAttempt(){
  const previous=clearAttempt()
  if(previous)void campusRequest('cancelChallenge',previous).catch(()=>{})
}
function back(){
  if(busy.value)return
  version++;abandonAttempt();resetFeedback();focusField('username')
}
function trustedChallenge(value:unknown):value is Attempt {
  return typeof value==='object'&&value!==null&&'challenge_id' in value&&
    typeof value.challenge_id==='string'&&/^[A-Za-z0-9_-]{1,100}$/.test(value.challenge_id)&&
    'expires_in' in value&&typeof value.expires_in==='number'&&Number.isInteger(value.expires_in)&&
    value.expires_in>=1&&value.expires_in<=600
}
function armExpiry(entry:Attempt){
  if(expiryTimer!==undefined)window.clearTimeout(expiryTimer)
  const expire=()=>{
    expiryTimer=undefined
    if(!alive||(second.value??challenge.value)?.challenge_id!==entry.challenge_id)return
    if(busy.value){expiryTimer=window.setTimeout(expire,150);return}
    abandonAttempt()
    complain(safeError.challenge_expired,'username')
  }
  expiryTimer=window.setTimeout(expire,entry.expires_in*1000)
}
async function attempt(work:(ticket:number)=>Promise<void>, fallback:string, kind?:'password'|'verify'){
  if(busy.value||!alive)return
  const ticket=++version
  busy.value=true;resetFeedback()
  try{await work(ticket)}
  catch(cause){
    if(!alive||ticket!==version)return
    const key=errorCode(cause)
    if(kind==='verify'&&key==='invalid_code'){code.value='';complain(safeError.invalid_code,'code')}
    else if(['expired_challenge','challenge_expired','challenge_required','session_expired'].includes(key)){
      abandonAttempt()
      complain(safeError.challenge_expired,'username')
    }else if(kind){
      abandonAttempt()
      const detail=Object.prototype.hasOwnProperty.call(safeError,key)?safeError[key]:fallback
      complain(detail+' 请重新开始验证。','username')
    }else complain(Object.prototype.hasOwnProperty.call(safeError,key)?safeError[key]:fallback)
  }finally{if(alive&&ticket===version)busy.value=false}
}
async function checkLocalService(){
  await attempt(async ticket=>{
    await refreshCampusStatus()
    if(alive&&ticket===version&&available.value)focusField('username')
  },'暂时无法核验本机校园服务。')
}
async function begin(){
  const user=username.value.trim()
  if(!available.value||busy.value)return
  if(!user){complain('请输入校园账号。','username');return}
  const initial=phase.value==='account'
  // Refreshing the CAPTCHA is a new challenge, not a reuse of an old password.
  if(phase.value==='account')confirmTap()
  if(!initial)abandonAttempt()
  await attempt(async ticket=>{
    const reply=await campusRequest<Challenge>('challenge',{username:user})
    if(!alive||ticket!==version)return
    if(!trustedChallenge(reply))throw new Error('Invalid challenge response')
    challenge.value=reply;armExpiry(reply)
    if(reply.captcha_required&&!captchaImage.value)complain('暂时没显示验证码，请换一张。')
    focusField(password.value&&reply.captcha_required&&captchaImage.value?'captcha':'password')
  },'未能开始校园验证，请重试。')
}
async function completeLogin(ticket:number){
  clearAttempt()
  if(!(await enterSchoolCampus()))throw new Error('Session unavailable')
  if(!alive||ticket!==version)return
  completedSignIn=true
  try { await router.replace(loginReturnLocation(route.query.from)) }
  finally { completedSignIn=false }
}
async function signIn(){
  const current=challenge.value
  if(!available.value||!current||busy.value)return
  if(!password.value){complain('请输入校园密码。','password');return}
  if(needsCaptcha.value&&!captcha.value.trim()){complain('请输入图片验证码。','captcha');return}
  confirmTap()
  await attempt(async ticket=>{
    const submitted=campusRequest<LoginReply>('signIn',{
      username:username.value.trim(),password:password.value,challenge_id:current.challenge_id,
      ...(needsCaptcha.value?{captcha:captcha.value.trim()}:{}),
    })
    clearSecrets()
    const reply=await submitted
    if(!alive||ticket!==version)return
    if(reply?.reauth_required===true){
      const canSend=reply.can_send_code===true
      if(!trustedChallenge(reply)||reply.challenge_id===current.challenge_id)throw new Error('Invalid second factor')
      challenge.value=undefined
      second.value={reauth_required:true,challenge_id:reply.challenge_id,can_send_code:canSend,
        expires_in:reply.expires_in}
      armExpiry(second.value)
      focusField(second.value.can_send_code?'resend':'code');return
    }
    if(reply?.authenticated!==true)throw new Error('Session unavailable')
    await completeLogin(ticket)
  },'登录未完成，请重试。','password')
}
async function verifyCode(){
  const current=second.value
  if(!available.value||!current||busy.value)return
  const value=code.value.trim()
  if(!value||/\s/u.test(value)){complain('请输入二次验证码。','code');return}
  confirmTap()
  await attempt(async ticket=>{
    const submitted=campusRequest<LoginReply>('verifyCode',{
      username:username.value.trim(),challenge_id:current.challenge_id,code:value,
    })
    code.value=''
    const reply=await submitted
    if(!alive||ticket!==version)return
    if(reply?.authenticated!==true)throw new Error('Session unavailable')
    await completeLogin(ticket)
  },'学校二次验证未完成。','verify')
}
async function submit(){
  if(second.value)await verifyCode()
  else if(challenge.value)await signIn()
  else await begin()
}
async function requestCode(){
  const current=second.value
  if(!available.value||!current?.can_send_code||remaining.value||busy.value)return
  codeTap()
  await attempt(async ticket=>{
    await campusRequest<unknown>('requestCode',{username:username.value.trim(),challenge_id:current.challenge_id})
    if(!alive||ticket!==version)return
    notice.value='已请求发送验证码。';startCountdown(60)
    focusField('code')
  },'验证码未发送，请重试。')
}
async function returnHome(){
  if(busy.value||!alive)return
  version++;abandonAttempt();username.value='';resetFeedback()
  enterGuestCampus()
  await router.replace(loginReturnLocation(route.query.from))
}
// Back, hash navigation and the on-screen home action cannot abandon an
// already submitted sign-in. Only a completed verified login may advance.
onBeforeRouteLeave(()=>!busy.value||completedSignIn)
function focusAfterStartup(){
  if(!alive)return
  if(available.value)focusField('username')
  else void nextTick(()=>{if(alive)document.getElementById('desktop-login-guest')?.focus()})
}
onMounted(()=>{
  const content=document.getElementById('campus-content')
  if(!content||content.dataset.startupReady==='true')focusAfterStartup()
  else window.addEventListener('campus-startup-revealed',focusAfterStartup,{once:true})
})
onBeforeUnmount(()=>{
  alive=false;version++;focusAfterBusy=undefined
  window.removeEventListener('campus-startup-revealed',focusAfterStartup)
  abandonAttempt();username.value=''
})
</script>

<template>
  <div id="desktop-campus-login" class="campus-login" :class="{ 'campus-login--embedded': props.embedded }" :data-login-phase="phase">
    <header v-if="!props.embedded" class="campus-login__chrome">
      <span><Icon name="shield" :size="14" /> 桂电校园助手</span>
      <DesktopWindowChrome />
    </header>
    <component :is="props.embedded ? 'div' : 'main'" class="campus-login__body">
      <section class="campus-login__sheet" aria-labelledby="desktop-campus-login-title">
        <header class="campus-login__intro">
          <div class="campus-login__mark">
            <BrandLogo :size="33" variant="light" />
          </div>
          <h1 id="desktop-campus-login-title">{{phase==='verify'?'二次验证':'校园账号登录'}}</h1>
          <p v-if="reason" class="campus-login__lede">{{reason}}</p>
        </header>

        <p v-if="campusStatus.serviceMode==='synthetic-school'" id="desktop-login-service-mode" class="campus-login__recipient"
          :data-service-mode="campusStatus.serviceMode">模拟环境：请勿输入真实账号或密码</p>
        <p v-if="authRecipient" class="campus-login__recipient" id="desktop-login-origin">
          <Icon name="shield" :size="14" /><span>登录接收方 <b>{{authRecipient}}</b></span>
        </p>
        <p v-if="availability" id="desktop-login-unavailable" class="campus-login__status" role="status"><Icon name="info" :size="16" />{{availability}}</p>
        <AppButton v-if="!available" id="desktop-login-refresh-service" type="button" size="sm" variant="ghost" :disabled="busy" @click="checkLocalService">重新检查本机服务</AppButton>
        <form class="campus-login__form" novalidate :aria-busy="busy" @submit.prevent="submit">
          <AppInput id="desktop-login-username" v-model="username" icon="user" :label="t('auth.field.username')"
            autocomplete="off" :maxlength="64" :disabled="busy||phase!=='account'||!available" :invalid="errorField==='username'" />

          <div v-if="phase!=='verify'" ref="stagePanel" class="campus-login__stage">
            <AppInput id="desktop-login-password" v-model="password" :type="showPassword?'text':'password'" autocomplete="off"
              :label="t('auth.field.password')" :maxlength="256" :disabled="busy||!available" :invalid="errorField==='password'">
              <template #suffix>
                <button ref="revealGlyph" class="campus-login__reveal" type="button" data-desktop-motion="off" :disabled="busy" :aria-pressed="showPassword"
                  :title="showPassword?t('auth.password.hide'):t('auth.password.show')"
                  :aria-label="showPassword?t('auth.password.hide'):t('auth.password.show')" @click="showPassword=!showPassword">
                  <Icon :name="showPassword?'eyeOff':'eye'" :size="17" />
                </button>
              </template>
            </AppInput>

            <div v-if="needsCaptcha" class="campus-login__pair">
              <AppInput id="desktop-login-captcha" v-model="captcha" autocomplete="off" :label="t('auth.field.captcha')" :maxlength="12"
                :disabled="busy||!available" :invalid="errorField==='captcha'" />
              <button id="desktop-login-refresh-captcha" class="campus-login__captcha" type="button" :disabled="busy||!available"
                :aria-label="t('auth.captcha.refresh')" :title="t('auth.captcha.refresh')" @click="begin">
                <img v-if="captchaImage" :src="captchaImage" :alt="t('auth.captcha.alt')" />
                <Icon v-else name="refresh" :size="17" />
              </button>
            </div>
          </div>

          <div v-if="phase==='verify'" ref="stagePanel" class="campus-login__stage">
            <p class="campus-login__verify" id="desktop-login-verify-note">
              密码已验证。{{second?.can_send_code?'请填写学校发来的验证码。':'请填写学校验证应用中的验证码。'}}
            </p>
            <div class="campus-login__pair">
              <AppInput id="desktop-login-code" v-model="code" autocomplete="one-time-code" inputmode="numeric"
                :label="t('auth.field.code')" :maxlength="40" :disabled="busy||!available" :invalid="errorField==='code'" />
              <div v-if="second?.can_send_code" class="campus-login__code-action">
                <AppButton id="desktop-login-resend" type="button" size="sm" data-desktop-motion="off"
                  :disabled="busy||!available||remaining>0" @click="requestCode">
                  {{remaining?t('auth.code.resendIn',{s:remaining}):t('auth.code.send')}}
                </AppButton>
                <span class="campus-login__trace-clip" aria-hidden="true"><span ref="codeTrace" class="campus-login__code-trace" aria-hidden="true">
                  <svg viewBox="0 0 16 16" width="15" height="15" fill="none"><path d="m2 8 11-5-4.8 10-1.1-4.1L2 8Z" stroke="currentColor" stroke-width="1.25" stroke-linejoin="round"/></svg>
                </span></span>
              </div>
            </div>
          </div>

          <p v-if="error" id="desktop-login-error" ref="warning" class="campus-login__error" role="alert">{{error}}</p>
          <p v-if="notice" class="campus-login__status" role="status">{{notice}}</p>
          <div class="campus-login__command">
            <AppButton v-if="phase==='account'" id="desktop-login-continue" type="submit" variant="primary" size="lg" block
              data-desktop-motion="off" :loading="busy" :disabled="!available">继续</AppButton>
            <AppButton v-else id="desktop-login-submit" type="submit" variant="primary" size="lg" block
              data-desktop-motion="off" :loading="busy" :disabled="!available">{{phase==='verify'?'验证并登录':'登录'}}</AppButton>
            <span class="campus-login__trace-clip" aria-hidden="true"><span ref="submitTrace" class="campus-login__command-trace" /></span>
          </div>
        </form>

        <div class="campus-login__foot">
          <button id="desktop-login-guest" class="campus-login__text-action" type="button" :disabled="busy" @click="returnHome"><Icon name="arrowLeft" :size="15" /> {{returnLabel}}</button>
          <button v-if="phase!=='account'" id="desktop-login-back" class="campus-login__text-action" type="button" :disabled="busy" @click="back">更换账号</button>
        </div>
        <p class="campus-login__privacy"><Icon name="shield" :size="14" /> 密码和验证码仅用于本次验证，不会保存。</p>
      </section>
    </component>
  </div>
</template>

<style scoped src="./campus-login.css"></style>
