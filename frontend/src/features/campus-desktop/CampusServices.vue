<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import AppButton from '@/components/ui/AppButton.vue'
import CampusEmailService, { type ServiceDelivery, type ServiceEmailPreview, type ServicePreferences } from './CampusEmailService.vue'
import { campusEpoch, CampusRequestError, campusRequest, campusScope, campusStatus } from './runtime'
import type { MailSource } from '@/features/notifications/api'

const emit = defineEmits<{ 'sign-in': [] }>()
type MailSettings = ServicePreferences & {availability:'unavailable'|'simulation'|'ready';mail_ready:boolean;verified_email?:string|null;pending_email?:string|null}
type PreviewReply = {
  previewId:string|null; sources:MailSource[]; simulation:boolean; delivery_available:boolean; reason?:string|null
  recipient?:string|null; subject:string; body:string; template:string
  source_status?:Partial<Record<MailSource,string>>
}
const school = computed(() => campusScope.value === 'school' && campusStatus.value.authenticated)
const synthetic = computed(() => campusStatus.value.serviceMode === 'synthetic-school')
const busy = ref(false)
const note = ref('')
const historyNote = ref('')
const settings = ref<MailSettings>()
const deliveries = ref<ServiceDelivery[]>()
const preview = ref<ServiceEmailPreview>()
const reviewed = ref<MailSource[]>()
const canSimulate = ref(false)
const reviewId = ref('')
const fixtureMailbox = 'fixture@example.invalid'
let sequence = 0

function reset() {
  sequence++
  busy.value = false
  note.value = historyNote.value = ''
  settings.value = deliveries.value = undefined
  closePreview()
}
function closePreview() {
  preview.value = reviewed.value = undefined
  canSimulate.value = false
  reviewId.value = ''
}
function code(error: unknown) {
  return error instanceof CampusRequestError ? error.code : 'client_unavailable'
}
function explain(error: unknown) {
  switch (code(error)) {
    case 'offline': return '本地校园服务暂不可连接，请稍后重试。'
    case 'rate_limited': return '操作太频繁，请稍后重试。'
    case 'email_verification_required': return '请先验证收件邮箱。'
    case 'email_verification_invalid': return '验证码无效或已过期。'
    case 'email_preview_required': return '预览已失效，请重新生成草稿后确认。'
    case 'mail_not_configured': return '实际邮件服务未配置，没有发送任何邮件。'
    case 'invalid_input': return '请检查输入内容后重试。'
    default: return '暂时无法完成操作，请稍后重试。'
  }
}
async function run(job: (active:()=>boolean)=>Promise<void>, failed?: (error:unknown)=>void) {
  if (!school.value || busy.value) return
  const ticket = sequence, epoch = campusEpoch.value
  const active = () => ticket === sequence && campusEpoch.value === epoch && school.value
  busy.value = true
  try { await job(active) }
  catch(error) { if(active()) (failed || ((cause) => { note.value = explain(cause) }))(error) }
  finally { if(active()) busy.value = false }
}
async function history(active:()=>boolean) {
  try {
    const result = await campusRequest<ServiceDelivery[]>('emailDeliveries')
    if(active()) {
      deliveries.value = (Array.isArray(result) ? result : []).filter(item=>(synthetic.value ? item.status==='simulated' : ['sent','unknown','failed'].includes(item.status)))
      historyNote.value = ''
    }
  } catch(error) {
    if(active()) historyNote.value = explain(error)
  }
}
function initEmail() {
  return run(async active => {
    const prefs = await campusRequest<MailSettings>('emailSettings')
    if(!active()) return
    settings.value = prefs
    await history(active)
  })
}
function requestMailVerification(email:string) {
  const sim=synthetic.value
  if(sim ? settings.value?.availability!=='simulation' : settings.value?.availability!=='ready') return
  return run(async active=>{
    const reply=await campusRequest<{pending_email:string;simulation:boolean}>('requestEmailVerification',sim?{}:{email})
    if(!active()||!settings.value)return
    if(reply.simulation!==sim||!reply.pending_email|| (sim&&reply.pending_email!==fixtureMailbox))throw new Error('invalid verification')
    settings.value={...settings.value,pending_email:reply.pending_email}
    note.value=sim?'已准备合成验证码，不会向任何邮箱发送。':'验证码已发送，请检查刚才填写的邮箱。'
  })
}
function verifyMail(entered:string) {
  if(!settings.value?.pending_email||!/^\d{6}$/.test(entered))return
  const pending=settings.value.pending_email
  return run(async active=>{
    const result=await campusRequest<MailSettings>('verifyEmail',{code:entered})
    if(!active())return
    if(result.verified_email!==pending)throw new Error('invalid verified recipient')
    settings.value=result;closePreview()
    note.value=synthetic.value?'已验证合成演示邮箱，不代表真实邮箱可用。':'邮箱已验证。'
  })
}
function saveEmail(draft: ServicePreferences) {
  return run(async active => {
    // Copy only the contract fields; Vue proxies cannot cross Electron IPC.
    const result = await campusRequest<MailSettings>('saveEmailSettings', {
      enabled: false,
      mode: 'scheduled',
      send_time: draft.send_time,
      template: draft.template,
      scheduled_sources: {
        notification: draft.scheduled_sources.notification === true,
        todo: draft.scheduled_sources.todo === true,
        exam: draft.scheduled_sources.exam === true,
      },
    })
    if(active()) {
      settings.value = result
      note.value = '草稿偏好已保存。'
      closePreview()
    }
  })
}
function previewEmail(sources:MailSource[]) {
  return run(async active => {
    closePreview()
    const result = await campusRequest<PreviewReply>('previewEmail',{sources:[...sources]})
    if(!active()) return
    if (!Array.isArray(result.sources) || result.sources.length !== sources.length ||
        sources.some(s=>!result.sources.includes(s))) throw new Error('invalid preview')
    if(typeof result.subject !== 'string' || typeof result.body !== 'string' ||
        typeof result.template !== 'string' || !result.subject || !result.body) throw new Error('invalid preview')
    reviewed.value = [...result.sources]
    reviewId.value = result.previewId ?? ''
    canSimulate.value = result.simulation===synthetic.value && result.delivery_available && !!reviewId.value &&
      !!result.recipient && result.recipient===settings.value?.verified_email &&
      (synthetic.value ? result.recipient===fixtureMailbox : settings.value?.availability==='ready')
    preview.value = {subject:result.subject, body:result.body,
      sources:[...result.sources], template:result.template,
      recipient:result.recipient===settings.value?.verified_email ? (result.recipient||undefined) : undefined,
      source_status:result.source_status,reason:result.reason}
    note.value = ''
  })
}
function simulateEmail(sources:MailSource[]) {
  const accepted = reviewed.value
  if(!canSimulate.value || !accepted ||
    !reviewId.value || JSON.stringify(accepted) !== JSON.stringify(sources)) return
  return run(async active=>{
    const result = await campusRequest<{status:string}>(synthetic.value?'simulateEmail':'sendReviewedEmail',{sources:[...accepted],previewId:reviewId.value})
    if(!active()) return
    if(synthetic.value ? result.status!=='simulated' : !['sent','failed','unknown'].includes(result.status))throw new Error('invalid receipt')
    closePreview()
    note.value = synthetic.value?'已添加模拟发送记录，未发送邮件。':result.status==='sent'?'邮件服务已接收该邮件。':result.status==='failed'?'邮件服务报告发送失败。':'未收到可靠的投递回执，请勿重复发送。'
    await history(active)
  }, error => {
    // The server may have consumed the single-use preview even if the response
    // was lost. Do not offer an automatic retry against stale approval.
    closePreview()
    note.value = explain(error)
  })
}
watch([campusEpoch, school], () => {
  reset()
  if (school.value) void initEmail()
}, {immediate:true})
onBeforeUnmount(reset)
</script>

<template>
  <article id="campus-services" class="services" data-service="email" aria-label="邮件通知与发送">
    <div v-if="!school" class="access">
      <p role="status">登录后查看邮件设置</p>
      <AppButton id="campus-services-sign-in" variant="primary" @click="emit('sign-in')">登录校园账号</AppButton>
    </div>
    <CampusEmailService v-else :settings="settings" :deliveries="deliveries" :preview="preview" :busy="busy"
      :synthetic="synthetic" :can-simulate="canSimulate" :note="note" :history-note="historyNote" @save="saveEmail"
      @request-verification="requestMailVerification" @verify="verifyMail"
      @refresh="run(history)" @preview="previewEmail" @cancel="closePreview" @send="simulateEmail" />
  </article>
</template>

<style scoped>
.services { width: min(100%, 850px); margin: 0 auto; padding: var(--space-6); color: var(--text); }
.access { display: grid; justify-items: start; gap: var(--space-3); }
.access p { margin: 0; color: var(--text-muted); font-size: var(--fs-body); }
</style>
