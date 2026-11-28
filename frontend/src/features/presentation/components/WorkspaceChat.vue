<template>
    <aside id="ppt-creation-chat" class="creation-chat" :aria-label="$t('presentation.workspace.aria.chat')">
      <div ref="chatScroll" class="chat-history" @scroll="trackChatScroll" aria-live="polite" aria-relevant="additions text">
        <p v-if="loading" class="chat-notice" role="status">{{ $t('presentation.workspace.chat.loading') }}</p>
        <div v-else-if="!messages.length" class="chat-welcome">
          <Icon name="presentation" :size="28" /><h3>{{ task ? $t('presentation.workspace.chat.titleExisting') : $t('presentation.workspace.chat.titleNew') }}</h3>
          <p>{{ task ? $t('presentation.workspace.chat.bodyExisting') : $t('presentation.workspace.chat.bodyNew') }}</p>
          <button v-if="!task" class="example-request" @click="draftProxy = example">{{ example }}</button>
        </div>
        <article v-for="message in messages" :key="message.id" class="creation-message" :class="message.role">
          <PptMarkdown v-if="message.content && message.role === 'assistant'" class="assistant-content" :content="message.content" />
          <div v-else-if="message.content" class="message-text">{{ message.content }}</div>
          <ul v-if="message.attachments?.length" class="message-attachments"><li v-for="file in message.attachments" :key="file.material_id"><Icon name="file" :size="15" /><span>{{ file.title }}</span></li></ul>
          <div v-if="message.updated_pages?.length" class="updated-pages"><template v-for="page in message.updated_pages" :key="updatedPageKey(page)"><button v-if="updatedIndex(page) >= 0" @click="openUpdatedPage(page)">{{ updatedPageLabel(page) }}<Icon name="chevronRight" :size="13" /></button><span v-else>{{ updatedPageLabel(page) }}</span></template></div>
          <span v-if="message.id === pendingMessage?.id" class="sending-note">{{ $t('presentation.workspace.chat.sending') }}</span>
        </article>
        <button v-if="outlineText" class="outline-entry" @click="emit('openOutline')"><Icon name="file" :size="18" /><span>{{ $t('presentation.workspace.chat.outlineEntry') }}</span><Icon name="chevronRight" :size="15" /></button>
        <section v-if="!busy && task?.stage === 'await_design' && task.pending_user" class="chat-confirmation" :aria-label="$t('presentation.workspace.aria.confirm')">
          <PptMarkdown v-if="proposalNotInHistory" class="confirmation-proposal" :content="proposalText" />
          <p class="confirmation-hint">{{ confirmationHint }}</p>
          <button v-if="!isDialogue && task.pending_user.action_label && task.pending_user.action_message" class="primary-action" :disabled="busy" @click="emit('approve')">{{ confirmationLabel }}</button>
        </section>
        <p v-if="busy || task?.stage === 'generating'" class="work-progress" role="status"><Icon name="refresh" :size="15" />{{ progressText }}</p>
        <div v-if="failureText" class="work-error" role="alert"><p>{{ failureText }}</p><p class="error-help">{{ task ? $t('presentation.workspace.chat.errorHelpExisting') : $t('presentation.workspace.chat.errorHelpNew') }}</p></div>
        <div v-if="canResume" class="resume-section"><p class="resume-hint">{{ $t('presentation.workspace.chat.resumeHint') }}</p><button class="resume-action" @click="emit('resume')"><Icon name="refresh" :size="15" />{{ $t('presentation.workspace.chat.resume') }}</button></div>
      </div>

      <form class="creation-composer" @submit.prevent="emit('send')">
        <div v-if="selectedSlide" class="discussion-context"><span>{{ $t('presentation.workspace.chat.discussing', { page: selectedIndex + 1 }) }}</span><button type="button" :aria-label="$t('presentation.workspace.chat.clearSelection')" @click="emit('clearSelection')"><Icon name="close" :size="13" /></button></div>
        <ul v-if="pendingFiles.length || attached.length" class="queued-files">
          <li v-for="(file, index) in pendingFiles" :key="`file-${index}`"><Icon name="file" :size="13" /><span>{{ file.name }}</span><button type="button" :disabled="busy" :aria-label="$t('presentation.workspace.chat.removeFile', { name: file.name })" @click="emit('removePending', index)"><Icon name="close" :size="12" /></button></li>
          <li v-for="file in attached" :key="file.material_id"><Icon name="check" :size="13" /><span>{{ file.title }}</span></li>
        </ul>
        <div class="input-surface">
          <label class="sr-only" for="ppt-message">{{ $t('presentation.workspace.composer.label') }}</label>
          <textarea id="ppt-message" v-model="draftProxy" rows="3" maxlength="12000" :disabled="busy || loading" :placeholder="task ? $t('presentation.workspace.composer.placeholderExisting') : $t('presentation.workspace.composer.placeholderNew')" @keydown="onComposerKey" />
          <div class="composer-controls">
            <input ref="fileInput" type="file" class="sr-only" tabindex="-1" multiple accept=".txt,.md,.docx,.pdf,.csv,.xlsx,.png,.jpg,.jpeg,.webp" @change="pickFiles" />
            <button type="button" class="icon-button" :disabled="busy || loading" :aria-label="$t('presentation.workspace.composer.attach')" :title="$t('presentation.workspace.composer.attach')" @click="fileInput?.click()"><Icon name="plus" :size="19" /></button>
            <button v-if="task?.background_running && (task.can_pause || task.pause_requested)" type="button" class="send-button pause-button" :disabled="pauseInProgress" :aria-label="pauseInProgress ? $t('presentation.workspace.composer.pauseBusy') : $t('presentation.workspace.composer.pause')" @click="emit('pause')"><Icon name="stop" :size="19" /></button>
            <button v-else class="send-button" :disabled="busy || loading || (!!props.taskId && !task) || (!draft.trim() && !pendingFiles.length && !attached.length)" :aria-label="$t('presentation.workspace.composer.send')"><Icon name="send" :size="20" /></button>
          </div>
        </div>
        <p class="composer-help">{{ pauseInProgress ? $t('presentation.workspace.composer.helpPause') : task?.background_running ? $t('presentation.workspace.composer.helpBackground') : $t('presentation.workspace.composer.helpDefault') }}</p>
      </form>
    </aside>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import PptMarkdown from '@/features/presentation/components/PptMarkdown.vue'
import type { PptChatAttachment, PptChatMessage, PptSlide, PptTask, PptUpdatedPage } from '@/features/presentation/types'

/** 对话栏：只负责渲染历史、确认卡片与输入框；发送、上传、轮询等请求全部留在父组件。 */
const props = defineProps<{
  task: (PptTask & { taskId: string }) | null
  taskId: string
  loading: boolean
  busy: boolean
  pauseInProgress: boolean
  canResume: boolean
  error: string
  operationLabel: string
  outlineText: string
  pendingMessage: PptChatMessage | null
  attached: PptChatAttachment[]
  pendingFiles: File[]
  draft: string
  selectedSlide: PptSlide | null
  selectedIndex: number
}>()
const emit = defineEmits<{
  (e: 'update:draft', value: string): void
  (e: 'send'): void
  (e: 'approve'): void
  (e: 'resume'): void
  (e: 'pause'): void
  (e: 'openOutline'): void
  (e: 'openPage', slideId: string): void
  (e: 'clearSelection'): void
  (e: 'pickFiles', files: File[]): void
  (e: 'removePending', index: number): void
}>()
const { t } = useI18n()
const chatScroll = ref<HTMLElement | null>(null), fileInput = ref<HTMLInputElement | null>(null)
const followChat = ref(true)
const draftProxy = computed({ get: () => props.draft, set: value => emit('update:draft', value) })

const savedSlides = computed(() => props.task?.slides || [])
const example = computed(() => t('presentation.workspace.chat.example'))
const isDialogue = computed(() => props.task?.pending_user?.stage === 'dialogue')
const proposalText = computed(() => props.task?.pending_user?.proposal || props.task?.pending_user?.question || '')
const confirmationLabel = computed(() => props.task?.pending_user?.action_label || '')
const confirmationHint = computed(() => props.task?.pending_user?.action_hint || (isDialogue.value ? t('presentation.workspace.chat.confirmHintDialogue') : props.task?.pending_user?.action_message ? t('presentation.workspace.chat.confirmHintAdjust') : t('presentation.workspace.chat.confirmHintDefault')))
const progressText = computed(() => props.pauseInProgress ? t('presentation.workspace.progress.pausing') : props.operationLabel || props.task?.progress?.label || t('presentation.workspace.progress.default'))
const failureText = computed(() => props.error || (!props.task?.background_running
  ? props.task?.background_error || (['paused', 'failed'].includes(props.task?.stage || '') && !props.task?.pause_requested ? props.task?.issues?.slice(-1)[0]?.detail || '' : '') : ''))
const messages = computed(() => {
  const stored = props.task?.chat_messages || []
  const pending = props.pendingMessage
  if (!pending || stored.some(message => message.role === 'user' && message.content === pending.content && message.created_at && message.created_at >= (pending.created_at || ''))) return stored
  return [...stored, pending]
})
const proposalNotInHistory = computed(() => {
  const proposal = proposalText.value
  return proposal && !(props.task?.chat_messages || []).some(message => message.role === 'assistant' && message.content === proposal)
})
function trackChatScroll() {
  const element = chatScroll.value
  if (element) followChat.value = element.scrollHeight - element.scrollTop - element.clientHeight < 80
}
async function scrollBottom(force = false) {
  if (force) followChat.value = true
  if (!followChat.value) return
  await nextTick()
  if (followChat.value && chatScroll.value) chatScroll.value.scrollTop = chatScroll.value.scrollHeight
}
watch(() => [props.task?.chat_messages?.length, props.task?.pending_user?.confirmation_id, props.pendingMessage?.id], () => { void scrollBottom() })
function updatedPageKey(value: PptUpdatedPage | string | number) { return typeof value === 'object' ? value.slide_id || (value.page_number ? String(value.page_number) : value.title || 'updated') : String(value) }
function updatedIndex(value: PptUpdatedPage | string | number) {
  if (typeof value === 'object' && value.removed) return -1
  const index = typeof value === 'object'
    ? value.slide_id ? savedSlides.value.findIndex(slide => slide.slide_id === value.slide_id) : (value.page_number || 0) - 1
    : typeof value === 'number' ? value - 1 : savedSlides.value.findIndex(slide => slide.slide_id === value)
  return index >= 0 && index < savedSlides.value.length ? index : -1
}
function updatedPageLabel(value: PptUpdatedPage | string | number) {
  if (typeof value === 'object' && value.removed) return value.page_number ? t('presentation.workspace.updated.removedAt', { n: value.page_number }) : t('presentation.workspace.updated.removed')
  const index = updatedIndex(value)
  return index >= 0 ? t('presentation.workspace.updated.updatedAt', { n: index + 1 }) : t('presentation.workspace.updated.updated')
}

function openUpdatedPage(value: PptUpdatedPage | string | number) {
  const slide = savedSlides.value[updatedIndex(value)]
  if (slide?.slide_id) emit('openPage', slide.slide_id)
}
function pickFiles(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  if (files.length) emit('pickFiles', files)
  input.value = ''
}
function resetFileInput() { if (fileInput.value) fileInput.value.value = '' }
function onComposerKey(event: KeyboardEvent) { if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); if (!props.busy) emit('send') } }
defineExpose({ scrollBottom, resetFileInput })
</script>

<style scoped>
.creation-chat { min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.icon-button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 40px; min-height: 40px; border-radius: 6px; color: var(--text-muted); }
.quiet-button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 40px; min-height: 40px; border-radius: 6px; color: var(--text-muted); }
.icon-button:hover { background: var(--surface-2); color: var(--text); } .quiet-button:hover { background: var(--surface-2); color: var(--text); }
.chat-history { flex: 1; min-height: 0; overflow-y: auto; padding: 28px 20px 20px; overscroll-behavior: contain; }
.chat-welcome { padding-top: 24px; } .chat-welcome > svg { color: var(--accent); margin-bottom: 18px; }
.chat-welcome h3 { font-size: 19px; font-weight: 500; line-height: 1.5; }
.chat-welcome p { margin-top: 10px; color: var(--text-muted); font-size: 14px; line-height: 1.8; }
.example-request { text-align: left; margin-top: 24px; padding: 16px 0; border-top: 1px solid var(--border); border-bottom: 1px solid var(--border); color: var(--accent-ink); font-size: 14px; line-height: 1.8; }
.example-request:hover { color: var(--accent); }
.creation-message { margin-bottom: 26px; font-size: 14px; line-height: 1.8; overflow-wrap: anywhere; } .message-text { white-space: pre-wrap; }
.creation-message.user .message-text { margin-left: 24px; padding: 12px 14px; border-radius: 10px 10px 2px 10px; background: var(--accent-soft); }
.creation-message.assistant .message-text { padding: 0 2px; } .message-attachments { list-style: none; padding: 0; }
.queued-files { list-style: none; padding: 0; } .message-attachments { display: grid; gap: 8px; margin-top: 10px; }
.message-attachments li { display: flex; gap: 8px; align-items: center; padding: 9px 11px; border: 1px solid var(--border); border-radius: 6px; font-size: 12px; }
.message-attachments span { min-width: 0; overflow-wrap: anywhere; }
.sending-note { display: block; color: var(--text-faint); font-size: 12px; text-align: right; margin-top: 5px; }
.updated-pages { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }
.updated-pages button { display: flex; align-items: center; min-height: 36px; gap: 6px; color: var(--accent-ink); font-size: 12px; border-bottom: 1px solid var(--accent-border); }
.updated-pages > span { display: flex; align-items: center; min-height: 36px; gap: 6px; color: var(--accent-ink); font-size: 12px; border-bottom: 1px solid var(--accent-border); }
.outline-entry { width: 100%; display: flex; align-items: center; gap: 10px; min-height: 52px; padding: 10px 12px; border: 1px solid var(--border); border-radius: 6px; text-align: left; font-size: 13px; margin: 0 0 24px; }
.outline-entry span { flex: 1; } .outline-entry:hover { border-color: var(--accent-border); color: var(--accent-ink); }
.chat-confirmation { padding-top: 18px; margin-bottom: 20px; border-top: 1px solid var(--border); }
.confirmation-proposal { font-size: 14px; line-height: 1.8; }
.confirmation-hint { color: var(--text-muted); font-size: 13px; line-height: 1.7; margin: 12px 0; }
.primary-action { display: inline-flex; justify-content: center; align-items: center; gap: 8px; min-height: 42px; padding: 9px 16px; background: var(--accent); color: var(--surface); border-radius: 6px; font-size: 13px; font-weight: 500; }
.primary-action:hover { background: var(--accent-hover); }
.work-progress { display: flex; align-items: flex-start; gap: 8px; color: var(--text-muted); font-size: 13px; line-height: 1.7; padding: 12px 0; }
.work-progress svg { flex-shrink: 0; margin-top: 3px; } .work-error { font-size: 13px; line-height: 1.7; color: var(--danger); padding: 12px 0; }
.error-help { color: var(--text-muted); margin-top: 6px; }
.resume-action { display: flex; align-items: center; gap: 8px; color: var(--accent-ink); min-height: 44px; font-size: 13px; }
.chat-notice { color: var(--text-muted); font-size: 13px; }
.creation-composer { flex-shrink: 0; padding: 12px 16px 14px; background: var(--surface); }
.input-surface { border: 1px solid var(--border-strong); border-radius: 10px; overflow: hidden; }
.input-surface:focus-within { border-color: var(--accent); }
.input-surface textarea { display: block; width: 100%; height: 84px; padding: 13px 14px 6px; background: transparent; border: 0; outline: 0; resize: none; font: inherit; font-size: 14px; line-height: 1.7; color: var(--text); }
.input-surface textarea::placeholder { color: var(--text-faint); }
.composer-controls { display: flex; justify-content: space-between; align-items: center; padding: 2px 8px 8px; }
.send-button { display: grid; place-items: center; width: 38px; height: 38px; border-radius: 6px; background: var(--accent); color: var(--surface); }
.send-button:hover { background: var(--accent-hover); }
.composer-help { color: var(--text-faint); font-size: 11px; line-height: 1.7; margin-top: 7px; }
.discussion-context { display: inline-flex; align-items: center; gap: 8px; background: var(--surface-2); color: var(--text-muted); padding: 3px 8px; border-radius: 4px; font-size: 12px; margin-bottom: 8px; }
.discussion-context button { min-width: 28px; min-height: 28px; display: grid; place-items: center; }
.queued-files { display: grid; gap: 6px; margin-bottom: 8px; }
.queued-files li { display: flex; align-items: center; gap: 7px; font-size: 12px; color: var(--text-muted); }
.queued-files li span { flex: 1; min-width: 0; overflow-wrap: anywhere; } .queued-files button { min-width: 28px; min-height: 28px; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }
button { transition: background 140ms, color 140ms, border-color 140ms; } button:disabled { opacity: .45; cursor: not-allowed; }
button:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; } textarea { caret-color: var(--accent); }
@media (min-width: 1600px) {
  ::selection { color: var(--text); background: var(--accent-soft); } .chat-history { padding-inline: 24px; }
}
@media (max-width: 900px) {
  .creation-chat { flex: 1; min-height: 0; } .creation-chat { border-right: 0; } .mobile-pages .creation-chat { display: none; }
  .chat-history { padding: 24px 20px; } .chat-welcome { max-width: 540px; margin: auto; } .creation-message { max-width: 600px; margin-inline: auto; }
  .creation-composer { padding: 12px 20px; }
}
@media (max-width: 550px) {
  .composer-help { font-size: 10px; }
}
.resume-hint { color: var(--text-muted); font-size: 12px; line-height: 1.8; margin-top: 12px; } .assistant-content { padding: 0 2px; }
@media (max-width: 900px) {
  .is-compact .creation-chat { flex: 1; min-height: 0; } .icon-button { min-width: 44px; min-height: 44px; }
  .quiet-button { min-width: 44px; min-height: 44px; } .send-button { min-width: 44px; min-height: 44px; }
  .discussion-context button { min-width: 44px; min-height: 44px; } .queued-files button { min-width: 44px; min-height: 44px; }
  .updated-pages button { min-height: 44px; }
}
/* 制作中时发送按钮切换为暂停 */
.send-button.pause-button { background: var(--warn); } .send-button.pause-button:hover { filter: brightness(.94); }
</style>
