<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import AppButton from '@/components/ui/AppButton.vue'
import CampusEmailService, { type ServiceDelivery, type ServiceEmailPreview, type ServicePreferences } from './CampusEmailService.vue'
import { campusEpoch, CampusRequestError, campusRequest, campusScope, campusStatus } from './runtime'
import type { MailSource } from '@/features/notifications/api'

const emit = defineEmits<{ 'sign-in': [] }>()
type MailSettings = ServicePreferences & {availability:'unavailable'|'simulation';mail_ready:boolean;verified_email?:string|null;pending_email?:string|null}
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
    case 'email_verification_required': return '请先验证合成演示收件邮箱。'
    case 'email_verification_invalid': return '合成验证码无效或已过期。'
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
      deliveries.value = (Array.isArray(result) ? result : []).filter(item=>item.status==='simulated')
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
function requestMailVerification() {
  if (!synthetic.value || settings.value?.availability !== 'simulation') return
  return run(async active => {
    const reply = await campusRequest<{pending_email?:string;simulation?:boolean}>('requestEmailVerification')
    if(!active()) return
    if(reply.simulation !== true || reply.pending_email !== fixtureMailbox || !settings.value) throw new Error('invalid simulation')
    settings.value = {...settings.value, pending_email:fixtureMailbox}
    note.value = '已准备合成验证码，不会向任何邮箱发送。'
  })
}
function verifyMail(entered:string) {
  if(!synthetic.value || settings.value?.pending_email !== fixtureMailbox || !/^\d{6}$/.test(entered)) return
  return run(async active => {
    const result = await campusRequest<MailSettings>('verifyEmail',{code:entered})
    if(!active()) return
    if(result.verified_email !== fixtureMailbox) throw new Error('invalid recipient simulation')
    settings.value = result
    closePreview()
    note.value = '已验证合成演示邮箱，不代表真实邮箱可用。'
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
      note.value = '本次会话的草稿偏好已保存。'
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
    canSimulate.value = synthetic.value && result.simulation === true && result.delivery_available === true &&
      result.recipient === fixtureMailbox && settings.value?.verified_email === fixtureMailbox && !!reviewId.value
    preview.value = {subject:result.subject, body:result.body,
      sources:[...result.sources], template:result.template,
      recipient:synthetic.value && result.recipient===fixtureMailbox ? fixtureMailbox : undefined,
      source_status:result.source_status,reason:result.reason}
    note.value = ''
  })
}
function simulateEmail(sources:MailSource[]) {
  const accepted = reviewed.value
  if(!synthetic.value || !canSimulate.value || !accepted ||
    !reviewId.value || JSON.stringify(accepted) !== JSON.stringify(sources)) return
  return run(async active=>{
    const result = await campusRequest<{status:string}>('simulateEmail',{sources:[...accepted],previewId:reviewId.value})
    if(!active()) return
    if(result.status!=='simulated') throw new Error('invalid simulated result')
    closePreview()
    note.value = '已添加模拟发送记录，未发送邮件。'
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
