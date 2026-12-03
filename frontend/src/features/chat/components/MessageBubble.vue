<template>
  <div :class="['message', msg.role, { streaming: isStreamingMsg }]">
    <div class="body">
      <template v-if="msg.role === 'assistant'">
        <MessageThinking v-if="isStreamingMsg && !msg.content" />
        <MessageAnswer
          v-else-if="mainHtml || (sourceBody && !hasCitedSource)"
          :html="mainHtml"
          :source-body="sourceBody"
          :show-source="!hasCitedSource"
          @click="openCitation"
          @mouseover="previewCitation"
          @mouseout="leaveCitation"
          @focusin="previewCitation"
          @focusout="hidePreview"
        />
      </template>

      <div v-else class="bubble">{{ msg.content }}</div>

      <MessageSources
        v-if="msg.role === 'assistant' && (citedGroups.length || consultedGroups.length)"
        :cited="citedGroups"
        :consulted="consultedGroups"
        @open-source="emit('open-source', $event)"
      />

      <MessageFiles v-if="msg.files?.length" :files="msg.files" @error="exportError = $event" />

      <MessageCampusResult v-if="msg.role === 'assistant' && msg.campus_result" :result="msg.campus_result" />

      <div v-if="msg.content.trim()" class="actions">
        <button class="action-btn" :title="copied ? $t('chat.message.copyDone') : $t('chat.message.copyAction')" @click="copy">
          <Icon v-if="!copied" name="copy" :size="15" />
          <Icon v-else name="check" :size="15" />
        </button>
        <template v-if="msg.role === 'assistant'">
          <button
            v-if="canRegenerate && !isStreamingMsg"
            class="action-btn"
            :title="$t('chat.message.retry')"
            @click="emit('regenerate', index)"
          >
            <Icon name="refresh" :size="15" />
          </button>
        </template>
      </div>
      <div v-if="exportError" class="export-error">{{ exportError }}</div>
      <div v-if="msg.retryError" class="export-error" role="status">{{ msg.retryError }}</div>
    </div>
  </div>
  <Teleport to="body">
    <div v-if="citationPreview" :id="previewId" class="citation-preview" role="tooltip"
      :style="{ top: `${citationPreview.top}px`, left: `${citationPreview.left}px`, width: `${citationPreview.width}px` }"
      @mouseenter="cancelHide" @mouseleave="scheduleHide" @click="openPreviewSource"
      @mousedown="holdPreview" @mouseup="releasePreview" @wheel="onPreviewWheel">
      <div class="preview-heading">
        <span class="preview-icon"><Icon name="file" :size="16" /></span>
        <div class="preview-title">
          <span class="preview-label">{{ $t('chat.message.cited') }}<template v-if="citationPreview.source.citation_id"> · {{ citationPreview.source.citation_id }}</template></span>
          <strong>{{ citationPreview.source.title || citationPreview.source.source }}</strong>
        </div>
      </div>
      <div v-if="sourceMetadataItems(citationPreview.source.metadata).some(item => !item.detail)" class="preview-metadata">
        <span v-for="item in sourceMetadataItems(citationPreview.source.metadata).filter(item => !item.detail).slice(0, 2)" :key="item.key" class="preview-meta-item">
          {{ item.label }} <b>{{ item.value }}<template v-if="item.state === 'conflict'">{{ $t('chat.message.pendingCheck') }}</template></b>
        </span>
      </div>
      <div v-if="citationPreview.source.text" class="preview-excerpt">
        <span class="preview-excerpt-label">{{ $t('chat.message.excerpt') }}</span>
        <p>{{ citationPreview.source.text.slice(0, 360) }}</p>
      </div>
      <div class="preview-footer">{{ $t('chat.message.previewFooter') }} <Icon name="chevronRight" :size="14" /></div>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
// MessageBubble —— 研究案卷式左对齐问答流：用户提问呈纸面题头块，助手回答直接排印于纸面，去掉机器人头像与双边气泡对比。
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import type { Message, RetrievedDoc } from '@/features/chat/types'
import { renderCitedAnswer } from '@/features/chat/chatReferences'
import { renderMarkdownLite } from '@/utils/markdown'
import { sourceMetadataItems } from '@/features/chat/sourceMetadata'
import Icon from '@/components/common/Icon.vue'
import MessageAnswer from './MessageAnswer.vue'
import MessageCampusResult from './MessageCampusResult.vue'
import MessageFiles from '@/features/artifacts/components/MessageFiles.vue'
import MessageSources from './MessageSources.vue'
import MessageThinking from './MessageThinking.vue'

const props = defineProps<{
  msg: Message
  index: number
  streaming: boolean
  streamingIndex: number
  lastAssistantIndex: number
}>()

const emit = defineEmits<{
  (e: 'regenerate', index: number): void
  (e: 'open-source', source: RetrievedDoc): void
}>()

const copied = ref(false)

const previewId = `citation-preview-${props.index}`
const citationPreview = ref<{ source: RetrievedDoc; top: number; left: number; width: number } | null>(null)
let previewMarker: HTMLElement | null = null
const groups = computed(() => {
  const grouped = new Map<string, { key: string; source: RetrievedDoc; cited: boolean }>()
  for (const source of props.msg.retrieved_docs || []) {
    const key = source.doc_id || source.source
    const group = grouped.get(key)
    if (!group) grouped.set(key, { key, source, cited: !!source.cited })
    else if (source.cited && !group.cited) { group.source = source; group.cited = true }
  }
  return Array.from(grouped.values())
})
const citedGroups = computed(() => groups.value.filter(group => group.cited))
const consultedGroups = computed(() => groups.value.filter(group => !group.cited))

function citationTarget(event: Event) {
  return (event.target as HTMLElement)?.closest<HTMLElement>('button[data-citation-id]') || null
}
function previewCitation(event: Event) {
  const target = citationTarget(event)
  const source = props.msg.retrieved_docs?.find(item => item.citation_id === target?.dataset.citationId)
  if (!target || !source) { scheduleHide(); return }
  const rect = target.getBoundingClientRect(), width = Math.min(400, window.innerWidth - 24)
  const left = Math.max(12, Math.min(rect.left, window.innerWidth - width - 12))
  const top = rect.bottom + 288 < window.innerHeight ? rect.bottom + 8 : Math.max(12, rect.top - 288)
  cancelHide()
  previewMarker = target
  target.setAttribute('aria-describedby', previewId)
  citationPreview.value = { source, top, left, width }
}
function hidePreview() {
  cancelHide()
  previewMarker?.removeAttribute('aria-describedby')
  previewMarker = null
  citationPreview.value = null
}
let hideTimer: ReturnType<typeof setTimeout> | null = null
function scheduleHide() {
  if (holding) return
  cancelHide()
  hideTimer = setTimeout(() => { hideTimer = null; hidePreview() }, 200)
}
function cancelHide() {
  if (hideTimer) { clearTimeout(hideTimer); hideTimer = null }
}
let holding = false
function holdPreview() { holding = true; cancelHide() }
function releasePreview() { holding = false }
function onPreviewWheel(event: WheelEvent) {
  cancelHide()
  const el = event.currentTarget as HTMLElement
  if (el.scrollHeight <= el.clientHeight + 1) event.preventDefault()
}
function onWindowScroll(event: Event) {
  const card = document.getElementById(previewId)
  const target = event.target
  if (card && target instanceof Node && card.contains(target)) return
  hidePreview()
}
function leaveCitation(event: MouseEvent) {
  const target = citationTarget(event)
  const next = event.relatedTarget as Node | null
  if (target?.contains(next)) return
  const card = document.getElementById(previewId)
  if (card && next && card.contains(next)) return
  scheduleHide()
}
function openPreviewSource() {
  const source = citationPreview.value?.source
  if (!source) return
  hidePreview()
  emit('open-source', source)
}
function openCitation(event: MouseEvent) {
  const target = citationTarget(event)
  const source = props.msg.retrieved_docs?.find(item => item.citation_id === target?.dataset.citationId)
  if (source) { event.preventDefault(); hidePreview(); emit('open-source', source) }
}
onMounted(() => { window.addEventListener('scroll', onWindowScroll, true); window.addEventListener('resize', hidePreview); window.addEventListener('mouseup', releasePreview) })
onBeforeUnmount(() => { cancelHide(); window.removeEventListener('scroll', onWindowScroll, true); window.removeEventListener('resize', hidePreview); window.removeEventListener('mouseup', releasePreview) })

const isStreamingMsg = computed(() => props.streaming && props.index === props.streamingIndex)

const SOURCE_PREFIX = '资料来源：'
const splitSource = computed(() => {
  const text = props.msg.content || ''
  const m = new RegExp(`\\n{2,}${SOURCE_PREFIX}([\\s\\S]*)$`).exec(text)
  if (m) return { main: text.slice(0, m.index), src: m[1].trim() }
  if (text.startsWith(SOURCE_PREFIX)) return { main: '', src: text.slice(SOURCE_PREFIX.length).trim() }
  return { main: text, src: '' }
})
const sourceBody = computed(() => splitSource.value.src)
const hasCitedSource = computed(() => !!props.msg.retrieved_docs?.some(source => source.citation_id))
const mainHtml = computed(() => {
  const t = splitSource.value.main
  if (!t) return ''
  if (isStreamingMsg.value) return renderMarkdownLite(t)
  return renderCitedAnswer(t, props.msg.retrieved_docs || [])
})
const canRegenerate = computed(
  () => props.msg.role === 'assistant' && !props.streaming && props.index === props.lastAssistantIndex
)

const exportError = ref('')

async function copy() {
  const text = props.msg.content
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.style.position = 'fixed'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    ta.remove()
  }
  copied.value = true
  setTimeout(() => (copied.value = false), 1500)
}
</script>

<style scoped>
.message {
  display: flex;
  flex-direction: column;
  animation: rise var(--slow) var(--ease);
}
@keyframes rise {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}
.message.user {
  margin-bottom: var(--space-4);
}
.message.assistant {
  margin-bottom: var(--space-8);
  padding-bottom: var(--space-6);
  border-bottom: 1px solid var(--border);
}
.body {
  width: 100%;
  min-width: 0;
}
.message.user .body {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
}

.bubble {
  max-width: min(86%, 520px);
  padding: 10px 15px;
  border-radius: 18px 18px 4px 18px;
  background: var(--accent);
  color: var(--text-on-accent);
  font-size: var(--fs-lead);
  font-weight: 400;
  line-height: 1.55;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: normal;
  box-shadow: var(--shadow-xs);
  -webkit-user-select: text;
  user-select: text;
  cursor: text;
}
.bubble::selection {
  background: var(--surface);
  color: var(--accent);
}
.message.assistant :deep(.md) {
  max-width: var(--measure);
  color: var(--text);
  line-height: var(--lh-read);
  overflow-wrap: anywhere;
}
@media (max-width: 600px) {
  .message.assistant { margin-bottom: var(--space-6); padding-bottom: var(--space-4); }
  .message.assistant :deep(.md) { font-size: var(--fs-lead); }
}

.actions {
  display: flex;
  gap: 2px;
  margin-top: var(--space-2);
  opacity: 0;
  transition: opacity var(--fast) var(--ease);
}
.message.user .actions {
  justify-content: flex-end;
}
.message:hover .actions,
.message:focus-within .actions,
.message.streaming .actions {
  opacity: 1;
}
@media (hover: none) {
  .actions {
    opacity: 1;
  }
}
.action-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-faint);
}
.action-btn:hover {
  background: var(--surface-2);
  color: var(--text);
}
.export-error {
  margin-top: var(--space-2);
  font-size: var(--fs-footnote);
  color: var(--danger);
}
.action-btn:disabled {
  opacity: 0.5;
  cursor: default;
}
</style>
