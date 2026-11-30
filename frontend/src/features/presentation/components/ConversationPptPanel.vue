<template>
  <section ref="workspaceElement" class="ppt-workspace" :class="{ 'is-compact': compact }" :style="panelStyle" :aria-label="$t('presentation.workspace.aria.root')">
    <section class="presentation-editor" :aria-label="$t('presentation.workspace.aria.editor')">
      <header class="editor-header">
        <div class="work-title"><h1 :title="title">{{ title }}</h1><span class="save-status"><Icon :name="busy ? 'refresh' : 'check'" :size="14" />{{ pauseInProgress ? $t('presentation.workspace.status.pausing') : busy ? $t('presentation.workspace.status.working') : task?.stage === 'paused' ? $t('presentation.workspace.status.paused') : task ? $t('presentation.workspace.status.saved') : $t('presentation.workspace.status.idle') }}</span><span v-if="task?.revision" class="version-label">{{ $t('presentation.workspace.status.version', { n: task.revision }) }}</span></div>
        <div class="header-actions"><button v-if="canRequestExport" class="primary-action" :disabled="busy || loading" @click="requestExport">{{ $t('presentation.workspace.action.requestExport') }}</button><button v-if="canDownload" class="primary-action download-action" :disabled="busy || downloading || !!task?.stale_slide_ids?.length" @click="download"><svg class="ic" width="17" height="17" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5" /></svg>{{ downloading ? $t('presentation.workspace.action.preparing') : task?.stage === 'draft' ? $t('presentation.workspace.action.confirmDownload') : $t('presentation.workspace.action.download') }}</button></div>
          <button class="icon-button close-panel" type="button" :aria-label="$t('chat.ppt.closePanel')" @click="emit('close')"><Icon name="close" :size="18" /></button>
      </header>
      <div v-if="loading || busy || error || task?.background_error || (task?.stage === 'await_design' && task.pending_user) || canResume" class="work-status" aria-live="polite">
        <p v-if="error || task?.background_error" class="work-error" role="alert">{{ error || task?.background_error }}</p>
        <template v-else-if="loading || busy">
          <p>{{ task?.progress?.label || $t('presentation.workspace.status.working') }}</p>
          <button v-if="task?.can_pause" type="button" class="quiet-button" :disabled="pauseInProgress" @click="pauseCreation">{{ $t('presentation.workspace.composer.pause') }}</button>
        </template>
        <template v-else-if="task?.stage === 'await_design' && task.pending_user">
          <p>{{ task.pending_user.question || task.pending_user.action_hint }}</p>
          <button v-if="task.pending_user.action_message && task.pending_user.confirmation_id" class="primary-action" type="button" @click="approve">{{ task.pending_user.action_label || $t('common.action.confirm') }}</button>
        </template>
        <button v-if="canResume" type="button" class="quiet-button" @click="resume">{{ $t('presentation.workspace.chat.resume') }}</button>
      </div>
      <div class="editor-toolbar"><div class="canvas-tabs" role="tablist" :aria-label="$t('presentation.workspace.toolbar.tabs')"><button role="tab" :aria-selected="view === 'page'" @click="view = 'page'">{{ $t('presentation.workspace.toolbar.page') }}</button><button role="tab" :aria-selected="view === 'outline'" @click="view = 'outline'">{{ $t('presentation.workspace.toolbar.outline') }}</button></div><div v-if="view === 'page' && livePages.length" class="page-version-switch" :aria-label="$t('presentation.workspace.toolbar.versionSwitch')"><button v-if="savedSlides.length" :aria-pressed="!showingLive" @click="pageVersion = 'saved'">{{ $t('presentation.workspace.toolbar.saved') }}</button><button :aria-pressed="showingLive" @click="pageVersion = 'live'">{{ $t('presentation.workspace.toolbar.live') }}</button></div><button v-if="view === 'page' && currentSlide" class="quiet-button text-edit-toggle" :aria-pressed="editingTexts" :disabled="showingLive" :title="showingLive ? $t('presentation.workspace.toolbar.editTitleLive') : $t('presentation.workspace.toolbar.editTitle')" @click="toggleTextEditor"><Icon name="edit" :size="15" />{{ editingTexts ? $t('presentation.workspace.toolbar.editCollapse') : $t('presentation.workspace.toolbar.edit') }}</button><button class="quiet-button source-toggle" :aria-expanded="showSources" @click="showSources = !showSources"><Icon name="folder" :size="16" />{{ $t('presentation.workspace.toolbar.sources') }}<span v-if="task?.materials?.length"> {{ task.materials.length }}</span></button></div>
      <div ref="editorBodyElement" class="editor-body" :class="{ 'sources-overlay': sourcesOverlay }">
        <WorkspaceRail v-if="view === 'page'" :slides="slides" :current-index="canvasIndex" :can-reorder="canReorder" :preview="slidePreview" @select="showPage" @reorder="onReorder" />
        <div v-if="view === 'page'" class="panel-separator rail-divider" role="separator" tabindex="0" :aria-label="$t('presentation.workspace.aria.dividerRail')" aria-orientation="vertical" aria-controls="ppt-page-rail" :aria-valuenow="widths.rail" :aria-valuemin="panelBounds('rail').min" :aria-valuemax="panelBounds('rail').max" @pointerdown="startResize($event, 'rail')" @keydown="resizeKey($event, 'rail')" />
        <div class="canvas-column" :class="{ 'outline-mode': view === 'outline' }">
          <template v-if="view === 'page'">
            <WorkspaceCanvas :current-slide="currentSlide" :current-index="canvasIndex" :total="slides.length" :showing-live="showingLive" :busy="busy" :preview-error="previewError" :preview="slidePreview" @step="stepPage" />
            <WorkspaceTextEditor v-if="editingTexts && currentSlide" :text-units="textUnits" :text-draft="textDraft" :text-loading="textLoading" :saving-texts="savingTexts" :text-changed="textChanged" @close="editingTexts = false" @save="saveTexts" />
            <details v-if="currentSlide && !showingLive" class="speaker-notes"><summary><Icon name="file" :size="15" />{{ $t('presentation.workspace.notes.title') }}</summary><div class="notes-body"><p v-if="currentSlide.speaker_notes">{{ currentSlide.speaker_notes }}</p><template v-else-if="currentSlide.notes?.length"><p v-for="(note, index) in currentSlide.notes" :key="index">{{ note.text }}</p></template><p v-else>{{ $t('presentation.workspace.notes.empty') }}</p></div></details>
          </template>
          <WorkspaceOutline v-else v-model:editing="outlineEditing" v-model:draft="outlineDraft" :outline-text="outlineText" :changed="outlineChanged" :busy="busy" :loading="loading" :has-live-outline="!!task?.live_outline" @edit="editOutline" @cancel="cancelOutlineEdit" @submit="submitOutline" />
        </div>
        <template v-if="showSources"><div class="panel-separator sources-divider" role="separator" tabindex="0" :aria-label="$t('presentation.workspace.aria.dividerSources')" aria-orientation="vertical" aria-controls="ppt-materials-panel" :aria-valuenow="widths.sources" :aria-valuemin="panelBounds('sources').min" :aria-valuemax="panelBounds('sources').max" @pointerdown="startResize($event, 'sources')" @keydown="resizeKey($event, 'sources')" />
        <WorkspaceMaterials :task="task" @close="showSources = false">
          <input ref="materialPicker" hidden type="file" multiple accept=".txt,.md,.docx,.pdf,.csv,.xlsx,.png,.jpg,.jpeg,.webp" @change="addMaterials" />
          <button type="button" class="quiet-button" :disabled="busy || !task" @click="materialPicker?.click()"><Icon name="plus" :size="15" />{{ $t('presentation.workspace.composer.attach') }}</button>
        </WorkspaceMaterials>
</template>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import WorkspaceCanvas from '@/features/presentation/components/WorkspaceCanvas.vue'
import WorkspaceMaterials from '@/features/presentation/components/WorkspaceMaterials.vue'
import WorkspaceOutline from '@/features/presentation/components/WorkspaceOutline.vue'
import WorkspaceRail from '@/features/presentation/components/WorkspaceRail.vue'
import WorkspaceTextEditor from '@/features/presentation/components/WorkspaceTextEditor.vue'
import { usePptPreview } from '@/features/presentation/composables/usePptPreview'
import { usePptPanels } from '@/features/presentation/composables/usePptPanels'
import { confirmPresentation, continuePresentation, pausePresentation, getPresentation, getPresentationBlob,
  getPresentationDownload, getPageTexts, reorderPresentationPages, savePageTexts, selectPresentationSlide,
  sendPresentationMessage, uploadPresentationMaterials } from '@/features/presentation/api'
import type { PptPageText, PptSlide, PptTask, PptTaskStatus } from '@/features/presentation/types'

const props = defineProps<{ taskId: string; runningTurn: boolean }>()
const emit = defineEmits<{ close: []; reply: [string] }>()
const { t } = useI18n()
const task = ref<PptTask | null>(null), savedSlides = computed(() => task.value?.slides || [])
const livePages = computed(() => task.value?.live_pages || []), pageVersion = ref<'saved' | 'live'>('saved')
const showingLive = computed(() => !!livePages.value.length && (pageVersion.value === 'live' || !savedSlides.value.length))
const slides = computed<PptSlide[]>(() => showingLive.value ? livePages.value.map(page => ({ slide_id: page.slide_id, title: page.title, kind: 'live' })) : savedSlides.value)
const materialPicker = ref<HTMLInputElement>()
const submitting = ref(false), loading = ref(false), downloading = ref(false), error = ref('')
const requestingPause = ref(false)
const pauseInProgress = computed(() => requestingPause.value || !!(task.value?.background_running && task.value.pause_requested))
const busy = computed(() => submitting.value || !!task.value?.background_running || task.value?.stage === 'generating')
const canResume = computed(() => !busy.value && !!task.value?.can_continue)
const editingTexts = ref(false), textUnits = ref<PptPageText[]>([]), textDraft = ref<Record<string, string>>({})
const textLoading = ref(false), savingTexts = ref(false)
const canReorder = computed(() => !busy.value && !showingLive.value && slides.value.length > 1 && slides.value.every(slide => !!slide.slide_id))
const textChanged = computed(() => textUnits.value.some(unit => (textDraft.value[unit.id] ?? '').trim() !== unit.text.trim()))
const selectedId = ref<string | null>(null), canvasId = ref<string | null>(null)
const canvasOrdinal = ref(0)
const view = ref<'page' | 'outline'>('page'), showSources = ref(false), outlineDraft = ref('')
const outlineEditing = ref(false), outlineBase = ref('')
const outlineText = computed(() => task.value?.live_outline || task.value?.outline || '')
const outlineChanged = computed(() => outlineEditing.value && outlineText.value !== outlineBase.value)
const workspaceElement = ref<HTMLElement | null>(null), editorBodyElement = ref<HTMLElement | null>(null)
const { widths, compact, sourcesOverlay, style: panelStyle, bounds: panelBounds, start: startResize, keydown: resizeKey } = usePptPanels(workspaceElement, editorBodyElement, () => view.value === 'page', () => showSources.value)
const title = computed(() => task.value?.title || task.value?.brief?.goal || t('presentation.workspace.untitled'))
const canvasIndex = computed(() => { const index = slides.value.findIndex(slide => slide.slide_id === canvasId.value); return index >= 0 ? index : Math.max(0, Math.min(canvasOrdinal.value, slides.value.length - 1)) })
const currentSlide = computed(() => slides.value[canvasIndex.value])
const canDownload = computed(() => !!(savedSlides.value.length || task.value?.pages) && ['draft', 'ready'].includes(task.value?.stage || ''))
const canRequestExport = computed(() => !!task.value && !savedSlides.value.length && livePages.value.length > 0 && ['dialogue', 'paused', 'failed'].includes(task.value.stage || ''))
const { previewImages, livePreviewImages, previewError } = usePptPreview(() => task.value)
function slidePreview(id?: string) { return id ? (showingLive.value ? livePreviewImages.value : previewImages.value)[id] : undefined }
let mounted = true, viewRun = 0, selectionRun = 0, stateEpoch = 0, pollBusy = false
let pollTimer: ReturnType<typeof setInterval> | undefined

function apply(status: PptTaskStatus) {
  if (!mounted) return
  if (task.value?.taskId === status.task_id && (task.value.revision || 0) > status.revision) return
  stateEpoch++
  task.value = { ...status, taskId: status.task_id }
  const history = status.chat_messages || []
  const latest = history[history.length - 1]
  emit('reply', latest?.role === 'assistant' && !status.background_running ? latest.content : '')
  if (status.stage === 'await_design' && (status.live_outline || status.outline)) view.value = 'outline'
  const ids = new Set((status.slides || []).map(slide => slide.slide_id))
  if (selectedId.value && !ids.has(selectedId.value)) selectedId.value = null
  for (const page of status.live_pages || []) ids.add(page.slide_id)
  if (!status.live_pages?.length) pageVersion.value = 'saved'
  if (canvasId.value && !ids.has(canvasId.value)) canvasId.value = null

}
watch(outlineText, outline => {
  if (outlineEditing.value && outlineDraft.value !== outlineBase.value) return
  outlineBase.value = outline; outlineDraft.value = outline
})
watch(() => props.taskId, async id => {
  const run = ++viewRun
  requestingPause.value = false
  error.value = ''; view.value = 'page'; showSources.value = false
  task.value = null
  if (!id) { loading.value = false; return }
  loading.value = true
  try {
    const status = await getPresentation(id)
    if (run !== viewRun || !mounted) return
    apply(status); selectedId.value = status.selected_slide_id || null; canvasId.value = selectedId.value
  } catch (failure: any) { if (run === viewRun) error.value = failure.message || t('presentation.workspace.error.load') }
  finally { if (run === viewRun) loading.value = false }
}, { immediate: true })

watch(() => [busy.value, task.value?.stage, task.value?.taskId], () => {
  if (pollTimer) clearInterval(pollTimer)
  pollTimer = undefined
  if (!task.value || (!busy.value && task.value.stage !== 'generating')) return
  pollTimer = setInterval(async () => {
    const id = task.value?.taskId, run = viewRun, epoch = stateEpoch
    if (!id || pollBusy) return
    pollBusy = true
    try {
      const status = await getPresentation(id)
      if (mounted && run === viewRun && epoch === stateEpoch && task.value?.taskId === id) {
        apply(status)
      }
    }
    catch (failure: any) { if (run === viewRun) error.value = failure.message || t('presentation.workspace.error.progress') }
    finally { pollBusy = false }
  }, 3000)
})
onBeforeUnmount(() => { mounted = false; viewRun++; if (pollTimer) clearInterval(pollTimer) })

async function finish(status: PptTaskStatus, run: number) {
  if (!mounted || run !== viewRun) return
  apply(status)

}
async function operate(operation: (run: number) => Promise<void>) {
  if (busy.value || loading.value) return
  const run = viewRun
  submitting.value = true; error.value = ''
  try { await operation(run) }
  catch (failure: any) {
    if (run === viewRun && mounted) {
      error.value = failure.message || t('presentation.workspace.error.operation')
      if (task.value) try { const status = await getPresentation(task.value.taskId); if (run === viewRun) apply(status) } catch {}
    }
  } finally { if (run === viewRun && mounted) submitting.value = false }
}
async function approve() {
  const current = task.value
  const pending = current?.pending_user
  if (!current || !pending?.confirmation_id || !pending.action_message) return
  await operate(async run => {
    await finish(await sendPresentationMessage(current.taskId, {
      message: pending.action_message!,
      expected_revision: current.revision || 0,
      confirmation_id: pending.confirmation_id!,
      approved: true,
      selected_slide_id: null,
      attachments: [],
    }), run)
  })
}
async function addMaterials(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  const id = task.value?.taskId
  if (!id || !files.length) return
  await operate(async run => { await finish(await uploadPresentationMaterials(id, files), run) })
}
async function requestExport() {
  if (!task.value || !canRequestExport.value) return
  await operate(async run => {
    const current = task.value!
    const status = await sendPresentationMessage(current.taskId, {
      message: t('presentation.workspace.action.exportMessage'),
      expected_revision: current.revision || 0, selected_slide_id: null, attachments: [],
    })
    await finish(status, run)
  })
}
async function resume() {
  if (!task.value || !canResume.value) return
  const current = task.value
  await operate(async run => { await finish(await continuePresentation(current.taskId, current.revision || 0), run) })
}
async function pauseCreation() {
  const current = task.value, run = viewRun
  if (!current?.can_pause || pauseInProgress.value) return
  stateEpoch++
  requestingPause.value = true; error.value = ''
  try { await finish(await pausePresentation(current.taskId, current.revision || 0), run) }
  catch (failure: any) { if (run === viewRun && mounted) error.value = failure.message || t('presentation.workspace.error.pause') }
  finally { if (run === viewRun && mounted) requestingPause.value = false }
}
async function refresh() {
  if (!mounted || loading.value) return
  const id = task.value?.taskId || props.taskId, run = viewRun, epoch = stateEpoch, initial = !task.value
  if (!id) return
  try { const status = await getPresentation(id); if (run === viewRun && epoch === stateEpoch) { apply(status); error.value = ''; if (initial) { selectedId.value = status.selected_slide_id || null; canvasId.value = selectedId.value } } }
  catch (failure: any) { if (run === viewRun) error.value = failure.message || t('presentation.workspace.error.refresh') }
}
async function choosePage(id: string | null) {
  selectedId.value = id; if (id) canvasId.value = id
  if (!task.value) return
  const run = ++selectionRun, taskId = task.value.taskId, pageRun = viewRun, epoch = stateEpoch
  try {
    const status = await selectPresentationSlide(taskId, id)
    if (run === selectionRun && pageRun === viewRun && epoch === stateEpoch && mounted) { if (status.revision === task.value?.revision) apply(status) }
  } catch (failure: any) { if (run === selectionRun && pageRun === viewRun) error.value = failure.message || t('presentation.workspace.error.selection') }
}
function showPage(index: number) { const slide = slides.value[index]; if (slide) { canvasOrdinal.value = index; canvasId.value = slide.slide_id || null; if (!showingLive.value) void choosePage(slide.slide_id || null) } }
function stepPage(direction: number) { showPage(canvasIndex.value + direction) }
function editOutline() { outlineBase.value = outlineText.value; outlineDraft.value = outlineText.value; outlineEditing.value = true }
function cancelOutlineEdit() { outlineEditing.value = false; outlineBase.value = outlineText.value; outlineDraft.value = outlineText.value }
async function submitOutline() {
  const current = task.value
  if (!current || !outlineDraft.value.trim()) return
  await operate(async run => {
    await finish(await sendPresentationMessage(current.taskId, {
      message: t('presentation.workspace.outline.applyPrefix') + outlineDraft.value,
      expected_revision: current.revision || 0, selected_slide_id: null, attachments: [],
    }), run)
    cancelOutlineEdit()
  })
}
watch(() => props.runningTurn, running => { if (!running) void refresh() })
async function toggleTextEditor() {
  if (editingTexts.value) { editingTexts.value = false; return }
  const slide = currentSlide.value, current = task.value
  if (!slide?.slide_id || !current || busy.value) return
  textLoading.value = true; error.value = ''
  try {
    const data = await getPageTexts(current.taskId, slide.slide_id)
    textUnits.value = data.texts
    textDraft.value = Object.fromEntries(data.texts.map(unit => [unit.id, unit.text]))
    editingTexts.value = true
  } catch (failure: any) {
    error.value = failure.message || t('presentation.workspace.error.textLoad')
  } finally { textLoading.value = false }
}
async function saveTexts() {
  const slide = currentSlide.value, current = task.value
  if (!slide?.slide_id || !current || savingTexts.value) return
  const edits = textUnits.value
    .filter(unit => (textDraft.value[unit.id] ?? '').trim() !== unit.text.trim())
    .map(unit => ({ id: unit.id, text: (textDraft.value[unit.id] || '').trim(), original: unit.text }))
  if (!edits.length) { editingTexts.value = false; return }
  savingTexts.value = true; error.value = ''
  try {
    apply(await savePageTexts(current.taskId, slide.slide_id, current.revision || 0, edits))
    editingTexts.value = false
    await refresh()
  } catch (failure: any) {
    error.value = failure.message || t('presentation.workspace.error.textSave')
  } finally { savingTexts.value = false }
}
async function onReorder(from: number, index: number) {
  const current = task.value
  if (from === index || !current) return
  const ids = slides.value.map(slide => slide.slide_id).filter(Boolean) as string[]
  if (ids.length !== slides.value.length) return
  const [moved] = ids.splice(from, 1)
  ids.splice(index, 0, moved)
  try {
    apply(await reorderPresentationPages(current.taskId, current.revision || 0, ids))
    await refresh()
  } catch (failure: any) {
    error.value = failure.message || t('presentation.workspace.error.reorder')
  }
}
async function download() {
  if (!task.value || downloading.value || busy.value) return
  downloading.value = true; error.value = ''
  try {
    const ready = task.value.stage === 'draft' ? await confirmPresentation(task.value.taskId, task.value.revision || 0) : await getPresentationDownload(task.value.taskId)
    const blob = await getPresentationBlob(ready.download_url), url = URL.createObjectURL(blob)
    const link = document.createElement('a'); link.href = url; link.download = ready.filename; link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    await refresh()
  } catch (failure: any) { error.value = failure.message || t('presentation.workspace.error.download') }
  finally { downloading.value = false }
}
</script>
<style scoped>

.ppt-workspace { height: 100%; min-width: 0; min-height: 0; display: flex; flex-direction: column; background: var(--surface); }
.work-status { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 16px; color: var(--text-muted); border-bottom: 1px solid var(--border); font-size: 13px; }
.work-error { color: var(--danger); }
.close-panel { flex-shrink: 0; }
.work-title { flex: 1; }
.icon-button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 40px; min-height: 40px; border-radius: 6px; color: var(--text-muted); }
.quiet-button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 40px; min-height: 40px; border-radius: 6px; color: var(--text-muted); }
.icon-button:hover { background: var(--surface-2); color: var(--text); } .quiet-button:hover { background: var(--surface-2); color: var(--text); }
.primary-action { display: inline-flex; justify-content: center; align-items: center; gap: 8px; min-height: 42px; padding: 9px 16px; background: var(--accent); color: var(--surface); border-radius: 6px; font-size: 13px; font-weight: 500; }
.primary-action:hover { background: var(--accent-hover); }
.presentation-editor { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.editor-header { min-height: 86px; display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 18px 24px; border-bottom: 1px solid var(--border); }
.work-title { min-width: 0; display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.work-title h1 { font-size: 19px; line-height: 1.5; font-weight: 600; max-width: 50ch; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.save-status { color: var(--text-faint); font-size: 12px; white-space: nowrap; }
.version-label { color: var(--text-faint); font-size: 12px; white-space: nowrap; }
.save-status { display: inline-flex; align-items: center; gap: 5px; } .header-actions { display: flex; gap: 8px; flex-shrink: 0; }
.editor-toolbar { min-height: 52px; display: flex; align-items: center; justify-content: space-between; padding-right: 18px; border-bottom: 1px solid var(--border); }
.canvas-tabs { display: flex; height: 52px; }
.canvas-tabs button { min-width: 86px; padding: 12px 22px; font-size: 14px; color: var(--text-muted); border-bottom: 2px solid transparent; }
.canvas-tabs button[aria-selected=true] { color: var(--accent-ink); border-bottom-color: var(--accent); font-weight: 600; }
.editor-body { flex: 1; min-height: 0; display: flex; position: relative; }
.canvas-column { flex: 1; min-width: 0; min-height: 0; overflow-y: auto; padding: 28px 24px 20px; background: var(--bg); display: flex; flex-direction: column; }
.speaker-notes { flex-shrink: 0; margin-top: 8px; background: var(--surface); border: 1px solid var(--border); border-radius: 6px; }
.speaker-notes summary { display: flex; align-items: center; gap: 8px; cursor: pointer; padding: 14px; color: var(--text-muted); font-size: 13px; }
.notes-body { padding: 0 16px 16px; font-size: 14px; line-height: 1.8; white-space: pre-wrap; } .notes-body p + p { margin-top: 8px; }
button { transition: background 140ms, color 140ms, border-color 140ms; }
button:disabled { opacity: .45; cursor: not-allowed; } button:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; } textarea { caret-color: var(--accent); }
@media (max-width: 1200px) {
  ::selection { color: var(--text); background: var(--accent-soft); } .editor-header { padding-inline: 16px; }
  .work-title h1 { font-size: 17px; max-width: 30ch; } .save-status { display: none; } .canvas-column { padding: 18px 16px; }
  .download-action { padding-inline: 12px; } .work-title { gap: 6px; }
}
@media (max-width: 900px) {

  .mobile-switch button { flex: 1; min-height: 44px; color: var(--text-muted); border-bottom: 2px solid transparent; font-size: 13px; }
  .mobile-switch button[aria-pressed=true] { color: var(--accent-ink); border-bottom-color: var(--accent); }
  .presentation-editor { flex: 1; min-height: 0; } .editor-header { min-height: 72px; }
  .work-title h1 { max-width: 38ch; } .download-action { font-size: 12px; }
}
@media (max-width: 550px) {
  .editor-header { gap: 8px; padding: 12px; } .work-title h1 { font-size: 15px; max-width: 19ch; } .version-label { font-size: 10px; }
  .header-actions { gap: 2px; } .download-action { min-height: 36px; padding: 7px 9px; font-size: 11px; } .download-action svg { display: none; }
  .canvas-column { padding: 16px 10px 12px; } .canvas-tabs button { min-width: 72px; }
}
.panel-separator { position: relative; flex: 0 0 8px; width: 8px; cursor: col-resize; touch-action: none; outline-offset: -2px; }
.panel-separator::before { content: ''; position: absolute; inset: 0 auto 0 3px; width: 1px; background: var(--border); }
.panel-separator::after { content: ''; position: absolute; left: 2px; top: calc(50% - 18px); height: 36px; width: 3px; border-radius: 2px; background: var(--border-strong); }
.panel-separator:hover { background: var(--accent-soft); } .panel-separator:focus-visible { background: var(--accent-soft); }
.panel-separator:focus-visible { outline: 2px solid var(--accent); } .panel-separator:hover::after { background: var(--accent); }
.panel-separator:focus-visible::after { background: var(--accent); }
.sources-overlay .sources-divider { position: absolute; inset: 0 min(var(--sources-width, 300px), calc(100% - 32px)) 0 auto; z-index: 4; }
.page-version-switch { display: flex; flex-wrap: wrap; gap: 4px; padding: 5px 0; margin-left: 8px; }
.page-version-switch button { min-height: 32px; padding: 5px 9px; border-radius: 4px; color: var(--text-muted); font-size: 11px; }
.page-version-switch button:hover { background: var(--surface-2); }
.page-version-switch button[aria-pressed=true] { color: var(--accent-ink); background: var(--accent-soft); }
.source-toggle { margin-left: auto; flex-shrink: 0; } .ppt-workspace.is-compact { display: flex; flex-direction: column; }
.is-compact .panel-separator { display: none; }
.is-compact .presentation-editor { flex: 1; min-height: 0; }
.is-compact .page-version-switch { order: 3; width: 100%; padding: 6px 12px; margin: 0; border-top: 1px solid var(--border); }
@media (max-width: 900px) {
  .is-compact .page-version-switch button { min-height: 40px; } .icon-button { min-width: 44px; min-height: 44px; }
  .quiet-button { min-width: 44px; min-height: 44px; } .download-action { min-height: 44px; }
}
.text-edit-toggle { margin-left: auto; flex-shrink: 0; } .source-toggle { margin-left: 8px; }
/* 大纲视图与画布同底色，避免白卡片嵌在浅紫底上的突兀边界 */
.canvas-column.outline-mode { padding: 0; background: var(--surface); }
.canvas-column.outline-mode .outline-pane { flex: 1; min-height: 0; padding: 24px; overflow-y: auto; background: transparent; border: 0; border-radius: 0; }
</style>
