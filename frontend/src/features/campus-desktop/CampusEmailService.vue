<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import AppRow from '@/components/ui/AppRow.vue'
import AppSection from '@/components/ui/AppSection.vue'
import Icon from '@/components/common/Icon.vue'
import type { MailSource } from '@/features/notifications/api'

const sourceOptions: MailSource[] = ['notification', 'todo', 'exam']
const labels = { notification: '通知', todo: '待办', exam: '考试' }
const templates = { compact: '简洁清单', grouped: '按类别分组', deadline: '截止时间优先' }
export interface ServicePreferences {
  enabled: boolean
  mode: 'scheduled' | 'model'
  send_time: string
  scheduled_sources: Record<MailSource, boolean>
  template: keyof typeof templates
}
interface ServiceEmailState extends ServicePreferences {
  availability?: 'unavailable' | 'simulation' | 'ready'
  mail_ready: boolean
  pending_email?: string | null
  verified_email?: string | null
}
export interface ServiceEmailPreview {
  subject?: string
  body?: string
  sources?: MailSource[]
  recipient?: string
  template?: string
  source_status?: Partial<Record<MailSource,string>>
  reason?:string|null
}
export interface ServiceDelivery {
  id: string
  status: string
  sources: MailSource[]
  updated_at: string
}
const props = defineProps<{
  settings?: ServiceEmailState
  deliveries?: ServiceDelivery[]
  preview?: ServiceEmailPreview
  busy: boolean
  note?: string
  historyNote?: string
  synthetic: boolean
  canSimulate: boolean
}>()
const emit = defineEmits<{
  save: [settings: ServicePreferences]
  refresh: []
  preview: [sources: MailSource[]]
  send: [sources: MailSource[]]
  cancel: []
  'request-verification': [email:string]
  verify: [code:string]
}>()
const draft = ref<ServicePreferences>()
const verificationCode = ref('')
const confirming = ref(false)
const confirmation = ref<HTMLElement>()
const statusLabel: Record<string,string> = {
  ok:'已读取', failed:'读取失败', needs_login:'该来源需要重新登录', not_synced:'暂无已同步内容',
}
async function confirmPreview() {
  confirming.value = true
  await nextTick()
  confirmation.value?.focus()
}
function stopLeaving(element:Element) { (element as HTMLElement).inert=true }
function restoreEntering(element:Element) { (element as HTMLElement).inert=false }
async function closePreview() {
  emit('cancel')
  await nextTick()
  document.getElementById('campus-mail-preview')?.focus()
}
async function cancelConfirmation() {
  confirming.value = false
  await nextTick()
  document.getElementById('campus-mail-request-confirm')?.focus()
}
const mailbox = 'fixture@example.invalid'
const recipient=ref('')
const real=computed(()=>!props.synthetic&&props.settings?.availability==='ready'&&props.settings.mail_ready)
const checkedMailbox=computed(()=>props.synthetic?props.settings?.verified_email===mailbox:!!recipient.value.trim()&&recipient.value.trim()===props.settings?.verified_email)
const pendingMailbox=computed(()=>props.synthetic?props.settings?.pending_email===mailbox:!!recipient.value.trim()&&recipient.value.trim()===props.settings?.pending_email)
watch(()=>props.settings?.verified_email,(email)=>{if(email)recipient.value=email},{immediate:true})
function verifyMailbox() {
  if(!/^\d{6}$/.test(verificationCode.value) || !pendingMailbox.value || props.busy) return
  const entered = verificationCode.value
  verificationCode.value = ''
  emit('verify',entered)
}
const selected = ref<MailSource[]>([...sourceOptions])
const simulation = computed(() => props.synthetic && props.settings?.availability === 'simulation')
const dirty = computed(() => !!draft.value && !!props.settings && JSON.stringify(draft.value) !== JSON.stringify(toDraft(props.settings)))
function toDraft(settings: ServiceEmailState): ServicePreferences {
  return {enabled: false, mode: settings.mode, send_time: settings.send_time,
    scheduled_sources: {...settings.scheduled_sources}, template: settings.template}
}
watch(() => props.settings, value => {
  draft.value = value ? toDraft(value) : undefined
}, { immediate: true })
watch(()=>props.preview, ()=>{confirming.value=false})
watch(()=>props.settings?.pending_email,()=>{verificationCode.value=''})
watch(selected, () => { if (props.preview) emit('cancel') }, { deep: true })
const reviewed = computed(() => props.preview && !!props.preview.subject && !!props.preview.body)
const dateFormat = new Intl.DateTimeFormat('zh-CN', {dateStyle:'short',timeStyle:'short'})
function time(value: string) {
  const date = new Date(value)
  return Number.isNaN(+date) ? '时间未提供' : dateFormat.format(date)
}
</script>

<template>
  <p class="mail-availability">{{simulation?'模拟发信，不会投递邮件':real?'邮件发送前须核对预览并确认':'仅可预览 · 邮件投递未启用'}}</p>
  <AppSection id="campus-services-email-notifications" title="草稿偏好">
    <template v-if="draft">
      <AppRow label="草稿模式">
        <div class="options" role="radiogroup" aria-label="发送模式">
          <label class="choice"><input v-model="draft.mode" type="radio" value="scheduled" name="campus-mail-mode" :disabled="busy"> 按时间</label>
          <label class="choice"><input v-model="draft.mode" type="radio" value="model" name="campus-mail-mode" disabled> 模型（未启用）</label>
        </div>
      </AppRow>
      <AppRow label="时间">
        <AppInput id="campus-mail-time" v-model="draft.send_time" label="预览时间 · 北京时间" type="time" :disabled="busy" />
      </AppRow>
      <AppRow label="默认内容">
        <div class="options" role="group" aria-label="通知订阅类别">
          <label v-for="source in sourceOptions" :key="source" class="choice">
            <input v-model="draft.scheduled_sources[source]" type="checkbox" :disabled="busy"> {{ labels[source] }}
          </label>
        </div>
      </AppRow>
      <AppRow label="邮件模板">
        <div class="options" role="radiogroup" aria-label="邮件模板">
          <label v-for="(label, key) in templates" :key="key" class="choice">
            <input v-model="draft.template" type="radio" :value="key" name="campus-mail-template" :disabled="busy"> {{ label }}
          </label>
        </div>
      </AppRow>
      <AppRow label="收件邮箱">
        <template v-if="simulation || real">
          <div class="verify-box">
            <AppInput v-if="simulation" id="campus-mail-recipient" :model-value="mailbox" label="合成演示收件邮箱" type="email" disabled />
            <AppInput v-else id="campus-mail-recipient" v-model="recipient" label="收件邮箱" type="email" autocomplete="email" :disabled="busy" />
            <span v-if="checkedMailbox" id="campus-mail-verified" class="muted">{{simulation?'模拟邮箱已验证':'邮箱已验证'}}</span>
            <AppButton v-else id="campus-mail-request-verification" size="sm" variant="secondary"
              :disabled="busy || (!simulation && !/^[^@ ]+@[^@ ]+\.[^@ ]+$/.test(recipient))" @click="emit('request-verification',simulation?mailbox:recipient.trim())">{{ pendingMailbox ? '重新获取验证码' : '获取验证码' }}</AppButton>
            <form v-if="pendingMailbox && !checkedMailbox" @submit.prevent="verifyMailbox">
              <AppInput id="campus-mail-verification-code" v-model="verificationCode" :label="simulation?'合成验证码':'邮箱验证码'" type="password"
                inputmode="numeric" autocomplete="off" :maxlength="6" :disabled="busy" />
              <AppButton id="campus-mail-verify" type="submit" size="sm" variant="primary"
                :disabled="busy || !/^\d{6}$/.test(verificationCode)">验证</AppButton>
            </form>
          </div>
        </template>
        <span v-else class="muted">尚未配置</span>
      </AppRow>
      <AppButton id="campus-mail-save" size="sm" variant="secondary" :disabled="busy || !dirty || !draft.send_time"
        @click="emit('save', draft)">保存草稿偏好</AppButton>
    </template>
    <p v-else class="muted">尚未读取邮件设置。</p>
    <p v-if="note" class="status" role="status">{{ note }}</p>
  </AppSection>

  <AppSection id="campus-services-email-delivery" title="邮件预览">
    <AppRow label="预览内容">
      <div class="options" role="group" aria-label="邮件内容类别">
        <label v-for="source in sourceOptions" :key="source" class="choice">
          <input v-model="selected" type="checkbox" :value="source" :disabled="busy"> {{ labels[source] }}
        </label>
      </div>
      <AppButton id="campus-mail-preview" size="sm" variant="secondary" :disabled="busy || !selected.length || !settings"
        @click="emit('preview', [...selected])">生成草稿预览</AppButton>
    </AppRow>
    <Transition name="desktop-letter" @before-enter="restoreEntering" @before-leave="stopLeaving" @leave-cancelled="restoreEntering">
    <div v-if="reviewed" class="review-wrap">
      <section id="campus-mail-review" class="review" aria-labelledby="campus-mail-preview-subject">
        <header class="preview-header">
          <h3 id="campus-mail-preview-subject">{{ preview?.subject }}</h3>
          <p v-if="preview?.recipient" class="muted">收件人 {{ preview.recipient }}</p>
        </header>
        <p id="campus-mail-preview-body">{{ preview?.body }}</p>
        <details class="preview-sources">
          <summary data-desktop-motion="off"><Icon name="chevronRight" :size="14" aria-hidden="true" />内容来源</summary>
          <div class="preview-sources-body"><ul>
            <li v-for="source in preview?.sources" :key="source">{{ labels[source] }} ·
              {{ statusLabel[preview?.source_status?.[source] || ''] || '状态未提供' }}</li>
          </ul>
          <p v-if="preview?.template">模板：{{ templates[preview.template as keyof typeof templates] || '未提供' }}</p></div>
        </details>
        <div class="options">
          <AppButton id="campus-mail-cancel" size="sm" variant="secondary" :disabled="busy" @click="closePreview">关闭预览</AppButton>
          <AppButton v-if="(simulation||real) && canSimulate && !confirming" id="campus-mail-request-confirm" size="sm" variant="primary"
            :disabled="busy" @click="confirmPreview">{{ simulation?'继续模拟发送':'核对并发送' }}</AppButton>
          <span v-if="simulation&&!checkedMailbox" class="muted">验证模拟邮箱后可生成发送记录</span>
          <span v-else-if="preview?.reason==='email_no_content'" class="muted">所选来源暂无内容</span>
        </div>
        <Transition name="desktop-mail-confirm" @before-enter="restoreEntering" @before-leave="stopLeaving" @leave-cancelled="restoreEntering">
        <section v-if="confirming && (simulation||real) && canSimulate" id="campus-mail-confirm-panel" ref="confirmation" class="confirm" tabindex="-1" aria-label="发送确认">
          <p>{{simulation?'仅添加这份预览的模拟记录，不会投递。':'确认将上方邮件投递至 '+preview?.recipient+'？'}}</p>
          <div class="options">
            <AppButton id="campus-mail-confirm-back" size="sm" variant="secondary" :disabled="busy"
              @click="cancelConfirmation">返回审核</AppButton>
            <AppButton :id="simulation?'campus-mail-simulate':'campus-mail-confirm-send'" size="sm" variant="primary" :disabled="busy"
              @click="emit('send', [...selected])">{{simulation?'确认模拟发送':'确认发送'}}</AppButton>
          </div>
        </section>
        </Transition>
      </section>
    </div>
    </Transition>
    <AppRow label="发送记录">
      <AppButton id="campus-mail-refresh" size="sm" variant="secondary" icon="refresh" :disabled="busy"
        @click="emit('refresh')">刷新记录</AppButton>
      <p v-if="historyNote" role="status" class="muted">{{ historyNote }}</p>
      <ul v-else-if="deliveries?.length" class="records">
        <li v-for="record in deliveries" :key="record.id">
          <strong>{{ record.status === 'simulated' ? '模拟记录 · 未发送' : record.status==='sent'?'邮件服务已接收':record.status==='failed'?'发送失败':'发送状态未确认' }}</strong>
          <small>{{ time(record.updated_at) }} · {{ record.sources.map(s => labels[s]).join('、') }}</small>
        </li>
      </ul>
      <p v-else class="muted">暂无记录</p>
    </AppRow>
  </AppSection>
</template>

<style scoped src="@/features/notifications/components/email-choice.css"></style>
<style scoped>
.options { display: flex; flex-wrap: wrap; gap: var(--space-2); }
.muted, .status { color: var(--text-muted); font-size: var(--fs-small); margin: 0; }
.status { margin-top: var(--space-3); }
.mail-availability { font-size: var(--fs-small); color: var(--text-muted); margin: 0 0 var(--space-3); }
.review-wrap { margin: var(--space-3) 0; }
.review { display: grid; gap: var(--space-4); padding: var(--space-4); border: 1px solid var(--border);
  border-radius: var(--radius-md); background: var(--surface); overflow-wrap: anywhere; }
.verify-box { display:grid; gap:var(--space-2); justify-items:start; }
.verify-box form { display:flex; gap:var(--space-2); align-items:center; flex-wrap:wrap; }
.preview-header { display:grid; gap:var(--space-1); border-bottom:1px solid var(--border); padding-bottom:var(--space-3); }
.preview-header h3 { margin:0; font-size:var(--fs-subtitle); font-weight:620; }
.preview-sources { color:var(--text-muted); font-size:var(--fs-small); }
.preview-sources summary { cursor:pointer; }
.preview-sources summary:focus-visible { outline:2px solid var(--accent); outline-offset:3px; }
.preview-sources ul { margin:var(--space-1) 0; }
.confirm { border-top:1px solid var(--border); padding-top:var(--space-3); display:grid; gap:var(--space-3); }
.review p { margin: 0; white-space: pre-wrap; }
.records { flex-basis: 100%; list-style: none; padding: 0; margin: 0; }
.records li { padding: var(--space-3) 0; border-top: 1px solid var(--border); display: grid; gap: var(--space-1); }
.records small { color: var(--text-muted); }

/* A ready draft moves like paper; nothing is moved while waiting for a server. */
.desktop-letter-enter-active{animation:desktop-letter-in 390ms cubic-bezier(.23,.65,.25,1) both}
.desktop-letter-leave-active{animation:desktop-letter-out 270ms cubic-bezier(.37,0,.53,1) both;pointer-events:none}
@keyframes desktop-letter-in{
  0%{opacity:.28;transform:translateY(27px) scale(.959);clip-path:inset(0 2% 18% 2% round 12px)}
  70%{opacity:1;transform:translateY(-3px) scale(1.004);clip-path:inset(0)}
  100%{opacity:1;transform:none;clip-path:inset(0)}
}
@keyframes desktop-letter-out{
  0%{opacity:1;transform:none;clip-path:inset(0)}
  100%{opacity:0;transform:translateY(21px) scale(.97);clip-path:inset(0 1% 22% 1% round 12px)}
}
.desktop-mail-confirm-enter-active{animation:desktop-review-in 330ms cubic-bezier(.22,.62,.28,1) both}
.desktop-mail-confirm-leave-active{animation:desktop-review-out 260ms ease-in both;pointer-events:none}
@keyframes desktop-review-in{
  from{opacity:.47;transform:translateX(-17px);clip-path:inset(0 15% 0 0)}
  to{opacity:1;transform:none;clip-path:inset(0)}
}
@keyframes desktop-review-out{
  from{opacity:1;transform:none}
  to{opacity:0;transform:translateX(-13px)}
}
.preview-sources summary{display:flex;align-items:center;gap:5px;width:fit-content;list-style:none}
.preview-sources summary::-webkit-details-marker{display:none}
.preview-sources summary > svg{transition:transform 300ms cubic-bezier(.22,.65,.22,1);transform-origin:center}
.preview-sources[open] summary > svg{transform:rotate(90deg)}
.preview-sources[open] .preview-sources-body{animation:desktop-review-in 310ms cubic-bezier(.22,.62,.28,1) both}
@media(prefers-reduced-motion:reduce),(forced-colors:active){
  .desktop-letter-enter-active,.desktop-letter-leave-active,.desktop-mail-confirm-enter-active,
  .desktop-mail-confirm-leave-active,.preview-sources[open] .preview-sources-body{animation:none}
  .preview-sources summary>svg{transition:none}
}
</style>
