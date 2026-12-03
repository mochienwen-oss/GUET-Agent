<template>
  <div class="chat-workbench" @keydown.esc="closePpt">
  <div class="chat">
    <div ref="messagesContainer" class="chat__scroll" @scroll="trackMessagesScroll">
      <!-- 空状态：移动优先单手欢迎区 + 错位轻入场提示卡 -->
      <div v-if="chat.messages.length === 0" class="welcome">
        <div class="welcome__in">
          <header class="welcome__head">
            <div class="welcome__mark">
              <BrandLogo :size="36" />
            </div>
            <h1 class="welcome__title">{{ $t('chat.welcome.title') }}</h1>
            <p class="welcome__sub">{{ $t('chat.welcome.subtitle') }}</p>
          </header>

          <section class="chips" :aria-label="$t('chat.suggestion.label')">
            <button
              v-for="(item, idx) in prompts"
              :key="item.key"
              type="button"
              class="chip-card"
              :style="{ '--i': idx }"
              @click="usePrompt(item.text)"
            >
              <div class="chip-card__top">
                <span class="chip-card__tag">{{ item.tag }}</span>
                <Icon name="arrowUpRight" :size="14" class="chip-card__ic" />
              </div>
              <span class="chip-card__q">{{ item.text }}</span>
            </button>
          </section>
        </div>
      </div>

      <!-- 对话流 -->
      <div v-else class="thread">
        <MessageBubble
          v-for="(msg, i) in chat.messages"
          :key="i"
          :msg="msg"
          :index="i"
          :streaming="chat.streaming"
          :streaming-index="chat.streaming ? chat.messages.length - 1 : -1"
          :last-assistant-index="lastAssistantIndex"
          @regenerate="regenerate"
          @open-source="openSource(msg, $event)"
        />

        <div v-if="campus.active" class="campus-step" :class="campus.status">
          <div class="step__body">
            <p class="step__text">{{ campus.statusHint }}</p>
            <p class="step__status">
              <AppSpinner v-if="campus.awaiting" :size="12" />
              <span v-else class="step__dot" />
              <span>{{ campus.statusText }}</span>
              <span v-if="campus.detail" class="step__detail">· {{ campus.detail }}</span>
              <span v-if="campus.service" class="step__service">{{ campus.serviceName }}</span>
            </p>
          </div>
        </div>

        <button v-if="chat.pptTaskId" type="button" class="task" ref="pptButton"
          :aria-expanded="pptOpen" @click="openPpt">
          <Icon name="presentation" :size="18" />
          <span>
            <strong>{{ $t('chat.ppt.taskFallback') }}</strong>
            <small>{{ $t('chat.ppt.enterThread') }}</small>
          </span>
          <Icon name="chevronRight" :size="16" />
        </button>
        <MessageBubble v-if="pptReply" :msg="{ role: 'assistant', content: pptReply }"
          :index="-1" :streaming="false" :streaming-index="-2" :last-assistant-index="-2" />
      </div>
    </div>

    <!-- 单一常驻底置拇指区书写框：首条发送前后不卸载，无跳动 -->
    <div class="dock">
      <div class="dock__in">
        <ChatComposer
          ref="composerRef"
          v-model="input"
          :placeholder="chat.messages.length === 0 ? $t('chat.composer.placeholder') : $t('chat.composer.placeholderThread')"
          :busy="busy"
          :disabled="chat.streaming"
          :active-skill="chat.activeSkill"
          @select-skill="selectSkill"
          :uploading="uploading"
          :files="pendingFiles"
          :upload-error="uploadError"
          :cap-hint="capHint"
          @send="sendWithFiles"
          @stop="stopStreaming()"
          @pick="filePicker?.click()"
          @pick-table="pickTable"
          @remove-file="(index) => pendingFiles.splice(index, 1)"
        />
        <p class="dock__hint">{{ $t('chat.footer.verify') }}</p>
      </div>
    </div>

    <ChatSourceReader
      v-if="sourceSelection"
      :key="`${chat.currentId}-${sourceSelection.messageId}-${sourceSelection.source.citation_id || sourceSelection.source.source}`"
      :conversation-id="chat.currentId"
      :message-id="sourceSelection.messageId"
      :source="sourceSelection.source"
      :sources="sourceSelection.sources"
      @close="sourceSelection = null"
    />

    <input ref="filePicker" class="hidden-input" type="file" accept=".xlsx,.csv" multiple @change="onPickFiles" />
  </div>
  <Transition name="ppt-panel">
    <aside v-show="pptOpen && chat.pptTaskId" class="chat-ppt" :aria-label="$t('chat.ppt.taskFallback')">
      <ConversationPptPanel v-if="chat.pptTaskId" :key="chat.pptTaskId" :task-id="chat.pptTaskId"
        :running-turn="chat.streaming" @reply="updatePptReply" @close="closePpt" />
    </aside>
  </Transition>
  </div>
</template>

<script setup lang="ts">
// ChatPage —— 移动优先常驻底置输入工作区：空状态与对话流共用同一个底部书写框。
import { computed, defineAsyncComponent, nextTick, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useChatStore } from '@/features/chat/store'
import { useCampusStore } from '@/features/campus/store'
import MessageBubble from '@/features/chat/components/MessageBubble.vue'
import ChatComposer from '@/features/chat/components/ChatComposer.vue'
import ChatSourceReader from '@/features/chat/components/ChatSourceReader.vue'
import AppSpinner from '@/components/ui/AppSpinner.vue'
import Icon from '@/components/common/Icon.vue'
import BrandLogo from '@/components/common/BrandLogo.vue'
import { createConversation } from '@/features/chat/api'
import { uploadChatFile } from '@/features/artifacts/api'
import type { ChatFileRef } from '@/features/artifacts/types'
import type { ChatSkill, Message, RetrievedDoc } from '@/features/chat/types'
import { useChatStream } from '@/features/chat/composables/useChatStream'

const ConversationPptPanel = defineAsyncComponent(() => import('@/features/presentation/components/ConversationPptPanel.vue'))
const { t } = useI18n(), chat = useChatStore(), campus = useCampusStore()
const pptOpen = ref(false), pptButton = ref<HTMLButtonElement>()
const pptReply = ref('')
function updatePptReply(text: string) {
  pptReply.value = text
  if (text) void scrollToBottom()
}
const manuallySelected = ref<ChatSkill | null>(null)
function openPpt() { pptOpen.value = true }
function closePpt() {
  if (!pptOpen.value) return
  pptOpen.value = false
  void nextTick(() => pptButton.value?.focus())
}
function selectSkill(skill: ChatSkill | null) {
  chat.activeSkill = skill
  manuallySelected.value = skill
  if (skill === 'ppt' && chat.pptTaskId) openPpt()
  if (!skill || skill !== 'ppt') closePpt()
  void nextTick(() => composerRef.value?.focus())
}
const input = ref(''), composerRef = ref<InstanceType<typeof ChatComposer>>()
const sourceSelection = ref<{ messageId?: number; source: RetrievedDoc; sources: RetrievedDoc[] } | null>(null)

const prompts = computed(() => [
  { key: 'one', tag: t('chat.suggestion.tagOne'), text: t('chat.suggestion.one') },
  { key: 'two', tag: t('chat.suggestion.tagTwo'), text: t('chat.suggestion.two') },
  { key: 'three', tag: t('chat.suggestion.tagThree'), text: t('chat.suggestion.three') },
])
function usePrompt(text: string) { input.value = text; void nextTick(() => composerRef.value?.focus()) }
function openSource(message: Message, source: RetrievedDoc) {
  sourceSelection.value = { messageId: message.id, source, sources: message.retrieved_docs || [source] }
}

const messagesContainer = ref<HTMLElement>(), followLatest = ref(true)
const { send, stopStreaming, regenerate } = useChatStream(input, scrollToBottom)
const busy = computed(() => chat.streaming)

const filePicker = ref<HTMLInputElement>(), pendingFiles = ref<File[]>([])
const uploading = ref(false), uploadError = ref(''), capHint = ref('')

function pickTable() {
  if (chat.streaming || uploading.value) return
  capHint.value = t('chat.attach.capHint')
  filePicker.value?.click()
}
function onPickFiles(event: Event) {
  const target = event.target as HTMLInputElement
  const picked = Array.from(target.files || [])
  target.value = ''; uploadError.value = ''
  for (const file of picked) {
    if (!/\.(xlsx|csv)$/i.test(file.name)) { uploadError.value = t('chat.attach.tableOnly'); continue }
    if (file.size > 20 * 1024 * 1024) { uploadError.value = t('chat.attach.tooLarge', { name: file.name, size: t('chat.attach.sizeLimit') }); continue }
    if (pendingFiles.value.length >= 3) { uploadError.value = t('chat.attach.tooMany', { n: 3 }); break }
    pendingFiles.value.push(file)
  }
}
async function sendWithFiles() {
  if (chat.streaming || uploading.value) return
  capHint.value = ''
  const skill = manuallySelected.value ?? undefined
  if (!input.value.trim()) return
  manuallySelected.value = null
  if (skill !== 'ppt') chat.activeSkill = skill ?? null
  if (!pendingFiles.value.length) { await send(undefined, undefined, skill); return }
  const question = input.value.trim()
  if (!question) { uploadError.value = t('chat.attach.needQuestion'); return }
  uploading.value = true; uploadError.value = ''
  try {
    let conversationId = chat.currentId
    if (conversationId === null) {
      const conversation = await createConversation(question)
      conversationId = Number(conversation.id)
      chat.currentId = conversationId
    }
    const refs: ChatFileRef[] = []
    for (const file of pendingFiles.value) refs.push(await uploadChatFile(conversationId, file))
    pendingFiles.value = []
    await send(question, refs, skill)
  } catch (error: unknown) {
    uploadError.value = error instanceof Error && error.message ? error.message : t('chat.attach.failed')
  } finally { uploading.value = false }
}

const lastAssistantIndex = computed(() => {
  const index = chat.messages.length - 1
  const answer = chat.messages[index]
  const prompt = chat.messages[index - 1]
  return answer?.role === 'assistant' && prompt?.role === 'user' &&
    (answer.id ?? prompt.id) !== undefined && prompt.skill !== 'ppt' ? index : -1
})
function trackMessagesScroll() {
  const element = messagesContainer.value
  if (element) followLatest.value = element.scrollHeight - element.scrollTop - element.clientHeight < 80
}
async function scrollToBottom(force = false) {
  if (force) followLatest.value = true
  if (!followLatest.value) return
  await nextTick()
  if (followLatest.value && messagesContainer.value) messagesContainer.value.scrollTop = messagesContainer.value.scrollHeight
}
watch(() => chat.currentId, () => {
  sourceSelection.value = null
  manuallySelected.value = null
  pptOpen.value = false
  void scrollToBottom(true)
})
watch(() => chat.pptTaskId, taskId => {
  pptReply.value = ''
  if (taskId && chat.streaming) openPpt()
})
watch(() => [chat.activeSkill, chat.streaming] as const, ([skill, running]) => {
  if (skill === 'ppt' && running && chat.pptTaskId) openPpt()
})
</script>

<style scoped>
.chat-workbench { position: relative; display: flex; flex: 1; min-height: 0; min-width: 0; overflow: hidden; }
.chat-ppt { flex: 0 0 min(57%, 880px); min-width: 440px; max-width: calc(100% - 310px); min-height: 0; border-inline-start: 1px solid var(--border); }
.ppt-panel-enter-active, .ppt-panel-leave-active { transition: opacity var(--base) var(--ease), transform var(--base) var(--ease); }
.ppt-panel-enter-from, .ppt-panel-leave-to { opacity: 0; transform: translateX(20px); }
@media (max-width: 1100px) {
  .chat-ppt { position: absolute; z-index: 4; inset: 0; min-width: 0; max-width: none; border: 0; }
}
@media (prefers-reduced-motion: reduce) {
  .ppt-panel-enter-active, .ppt-panel-leave-active { transition: none; }
}
.chat { display: flex; flex: 1; flex-direction: column; min-width: 0; min-height: 0; background: var(--surface); }
.chat__scroll { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: var(--space-5) var(--space-5) var(--space-3); }
.thread { max-width: var(--msg-col); margin: 0 auto; }

.welcome { display: flex; flex-direction: column; justify-content: center; min-height: 100%; padding: var(--space-4) var(--space-2); }
.welcome__in { width: 100%; max-width: var(--msg-col); margin: 0 auto; }
.welcome__head { animation: ui-rise var(--base) var(--ease); }
.welcome__mark { display: inline-flex; margin-bottom: var(--space-3); }
.welcome__title { margin: 0; font-size: var(--fs-heading); font-weight: 700; letter-spacing: -0.025em; line-height: var(--lh-tight); color: var(--text); }
.welcome__sub { margin: var(--space-2) 0 0; max-width: 58ch; font-size: var(--fs-body); line-height: var(--lh-body); color: var(--text-muted); }

.chips { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space-2); margin-top: var(--space-6); }
.chip-card { display: flex; flex-direction: column; justify-content: space-between; gap: var(--space-2); padding: var(--space-3); border: 1px solid var(--border); border-radius: var(--radius-lg); background: var(--surface-2); text-align: left; animation: ui-rise var(--slow) var(--ease) both; animation-delay: calc(var(--i, 0) * 45ms); }
.chip-card:hover { border-color: var(--accent-border); background: var(--surface); box-shadow: var(--shadow-xs); }
.chip-card:active { transform: scale(0.98); }
.chip-card__top { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); }
.chip-card__tag { font-size: var(--fs-caption); font-weight: 600; color: var(--accent-ink); }
.chip-card__ic { color: var(--text-faint); transition: transform var(--fast) var(--ease), color var(--fast) var(--ease); }
.chip-card:hover .chip-card__ic { color: var(--accent-ink); transform: translate(1px, -1px); }
.chip-card__q { font-size: var(--fs-small); line-height: 1.45; color: var(--text); }

.task { display: flex; align-items: center; gap: var(--space-3); margin: var(--space-4) 0; padding: var(--space-3) var(--space-4); border: 1px solid var(--border); border-radius: var(--radius-lg); background: var(--surface-2); color: var(--text); text-decoration: none; }
.task span { flex: 1; min-width: 0; }
.task strong { font-size: var(--fs-body); font-weight: 600; }
.task small { display: block; font-size: var(--fs-footnote); color: var(--text-muted); }
.task:hover { border-color: var(--accent-border); color: var(--accent-ink); }

.campus-step { margin: -8px 0 var(--space-5); padding: var(--space-2) 0 var(--space-2) var(--space-3); border-left: 1px solid var(--border-strong); }
.step__body { min-width: 0; }
.step__text { margin: 0 0 var(--space-1); font-size: var(--fs-body); line-height: var(--lh-body); color: var(--text); }
.step__status { display: flex; align-items: center; gap: 6px; margin: 0; font-size: var(--fs-footnote); color: var(--text-muted); }
.step__dot { width: 6px; height: 6px; border-radius: 50%; background: var(--accent); }
.campus-step.failed .step__dot { background: var(--danger); }
.step__service { margin-left: 4px; padding: 1px 6px; border: 1px solid var(--border); border-radius: var(--radius-chip); }
.step__detail { max-width: 320px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.dock { flex-shrink: 0; padding: var(--space-2) var(--space-5) var(--space-4); background: var(--surface); border-top: 1px solid var(--border); }
.dock__in { max-width: var(--msg-col); margin: 0 auto; }
.dock__hint { margin: 6px 0 0; text-align: center; font-size: 11px; color: var(--text-faint); }
.hidden-input { display: none; }

@media (max-width: 820px) {
  .chat__scroll { padding: var(--space-4) var(--space-3) var(--space-2); }
  .welcome { justify-content: flex-end; padding: var(--space-2) 0 var(--space-3); }
  .welcome__title { font-size: var(--fs-title); }
  .chips { grid-template-columns: 1fr; gap: 8px; margin-top: var(--space-4); }
  .chip-card { padding: 11px 13px; }
  .dock { padding: var(--space-2) var(--space-3) var(--space-2); }
  .dock__hint { display: none; }
}
</style>
