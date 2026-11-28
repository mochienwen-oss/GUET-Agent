<template>
  <section ref="workspaceElement" class="ppt-workspace" :class="[`mobile-${mobilePane}`, { 'is-compact': compact }]" :style="panelStyle" :aria-label="$t('presentation.workspace.aria.root')">
    <div class="mobile-switch" :aria-label="$t('presentation.workspace.aria.switch')">
      <button :aria-pressed="mobilePane === 'chat'" @click="mobilePane = 'chat'">{{ $t('presentation.workspace.pane.chat') }}</button>
      <button :aria-pressed="mobilePane === 'pages'" @click="mobilePane = 'pages'">{{ $t('presentation.workspace.pane.pages') }}<span v-if="slides.length"> · {{ slides.length }}</span></button>
    </div>

    <WorkspaceChat v-model:draft="draft" :task="task" :task-id="props.taskId" :loading="loading" :busy="busy" :pause-in-progress="pauseInProgress" :can-resume="canResume" :error="error" :operation-label="operationLabel" :outline-text="outlineText" :pending-message="pendingMessage" :attached="attached" :pending-files="pendingFiles" :selected-slide="selectedSlide" :selected-index="selectedIndex" @send="send()" @approve="approve" @resume="resume" @pause="pauseCreation" @open-outline="openOutline" @open-page="openUpdatedPage" @clear-selection="choosePage(null)" @pick-files="addFiles" @remove-pending="removePendingFile" />

    <div class="panel-separator chat-divider" role="separator" tabindex="0" :aria-label="$t('presentation.workspace.aria.dividerChat')" aria-orientation="vertical" aria-controls="ppt-creation-chat" :aria-valuenow="widths.chat" :aria-valuemin="panelBounds('chat').min" :aria-valuemax="panelBounds('chat').max" @pointerdown="startResize($event, 'chat')" @keydown="resizeKey($event, 'chat')" />

    <section class="presentation-editor" :aria-label="$t('presentation.workspace.aria.editor')">
      <header class="editor-header">
        <div class="work-title"><h1 :title="title">{{ title }}</h1><span class="save-status"><Icon :name="busy ? 'refresh' : 'check'" :size="14" />{{ pauseInProgress ? $t('presentation.workspace.status.pausing') : busy ? $t('presentation.workspace.status.working') : task?.stage === 'paused' ? $t('presentation.workspace.status.paused') : task ? $t('presentation.workspace.status.saved') : $t('presentation.workspace.status.idle') }}</span><span v-if="task?.revision" class="version-label">{{ $t('presentation.workspace.status.version', { n: task.revision }) }}</span></div>
        <div class="header-actions"><button v-if="canRequestExport" class="primary-action" :disabled="busy || loading" @click="requestExport">{{ $t('presentation.workspace.action.requestExport') }}</button><button v-if="canDownload" class="primary-action download-action" :disabled="busy || downloading || !!task?.stale_slide_ids?.length" @click="download"><svg class="ic" width="17" height="17" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5" /></svg>{{ downloading ? $t('presentation.workspace.action.preparing') : task?.stage === 'draft' ? $t('presentation.workspace.action.confirmDownload') : $t('presentation.workspace.action.download') }}</button></div>
      </header>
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
        <WorkspaceMaterials :task="task" @close="showSources = false" />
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
import WorkspaceChat from '@/features/presentation/components/WorkspaceChat.vue'
import WorkspaceMaterials from '@/features/presentation/components/WorkspaceMaterials.vue'
import WorkspaceOutline from '@/features/presentation/components/WorkspaceOutline.vue'
import WorkspaceRail from '@/features/presentation/components/WorkspaceRail.vue'
import WorkspaceTextEditor from '@/features/presentation/components/WorkspaceTextEditor.vue'
import { usePresentationStore } from '@/features/presentation/store'
import { usePptPreview } from '@/features/presentation/composables/usePptPreview'
import { usePptPanels } from '@/features/presentation/composables/usePptPanels'
import { confirmPresentation, continuePresentation, pausePresentation, createPresentationChat, getPresentation, getPresentationBlob,
  getPresentationDownload, getPageTexts, reorderPresentationPages, savePageTexts, selectPresentationSlide,
  sendPresentationMessage, uploadPresentationMaterials } from '@/features/presentation/api'
import type { PptChatAttachment, PptChatMessage, PptMessageRequest, PptPageText, PptSlide, PptTaskStatus } from '@/features/presentation/types'

const props = defineProps<{ taskId: string }>()
const emit = defineEmits<{ (e: 'created', id: string): void }>()
const { t } = useI18n()
const ppt = usePresentationStore()
const task = computed(() => ppt.task), savedSlides = computed(() => task.value?.slides || [])
const livePages = computed(() => task.value?.live_pages || []), pageVersion = ref<'saved' | 'live'>('saved')
const showingLive = computed(() => !!livePages.value.length && (pageVersion.value === 'live' || !savedSlides.value.length))
const slides = computed<PptSlide[]>(() => showingLive.value ? livePages.value.map(page => ({ slide_id: page.slide_id, title: page.title, kind: 'live' })) : savedSlides.value)
const draft = ref(''), pendingFiles = ref<File[]>([]), attached = ref<PptChatAttachment[]>([])
const submitting = ref(false), loading = ref(false), downloading = ref(false), error = ref(''), operationLabel = ref('')
const requestingPause = ref(false)
const pauseInProgress = computed(() => requestingPause.value || !!(task.value?.background_running && task.value.pause_requested))
const busy = computed(() => submitting.value || !!task.value?.background_running || task.value?.stage === 'generating')
const canResume = computed(() => !busy.value && !!task.value?.can_continue)
const editingTexts = ref(false), textUnits = ref<PptPageText[]>([]), textDraft = ref<Record<string, string>>({})
const textLoading = ref(false), savingTexts = ref(false)
const canReorder = computed(() => !busy.value && !showingLive.value && slides.value.length > 1 && slides.value.every(slide => !!slide.slide_id))
const textChanged = computed(() => textUnits.value.some(unit => (textDraft.value[unit.id] ?? '').trim() !== unit.text.trim()))
const pendingMessage = ref<PptChatMessage | null>(null), selectedId = ref<string | null>(null), canvasId = ref<string | null>(null)
const canvasOrdinal = ref(0)
const mobilePane = ref<'chat' | 'pages'>('chat'), view = ref<'page' | 'outline'>('page'), showSources = ref(false), outlineDraft = ref('')
const outlineEditing = ref(false), outlineBase = ref('')
const outlineText = computed(() => task.value?.live_outline || task.value?.outline || '')
const outlineChanged = computed(() => outlineEditing.value && outlineText.value !== outlineBase.value)
const workspaceElement = ref<HTMLElement | null>(null), editorBodyElement = ref<HTMLElement | null>(null)
const { widths, compact, sourcesOverlay, style: panelStyle, bounds: panelBounds, start: startResize, keydown: resizeKey } = usePptPanels(workspaceElement, editorBodyElement, () => view.value === 'page', () => showSources.value)
const title = computed(() => task.value?.title || task.value?.brief?.goal || t('presentation.workspace.untitled'))
const selectedIndex = computed(() => savedSlides.value.findIndex(slide => slide.slide_id === selectedId.value))
const selectedSlide = computed(() => selectedIndex.value >= 0 ? savedSlides.value[selectedIndex.value] : null)
const canvasIndex = computed(() => { const index = slides.value.findIndex(slide => slide.slide_id === canvasId.value); return index >= 0 ? index : Math.max(0, Math.min(canvasOrdinal.value, slides.value.length - 1)) })
const currentSlide = computed(() => slides.value[canvasIndex.value])
const canDownload = computed(() => !!(savedSlides.value.length || task.value?.pages) && ['draft', 'ready'].includes(task.value?.stage || ''))
const canRequestExport = computed(() => !!task.value && !savedSlides.value.length && livePages.value.length > 0 && ['dialogue', 'paused', 'failed'].includes(task.value.stage || ''))
const { previewImages, livePreviewImages, previewError } = usePptPreview(() => task.value)
function slidePreview(id?: string) { return id ? (showingLive.value ? livePreviewImages.value : previewImages.value)[id] : undefined }
let mounted = true, viewRun = 0, selectionRun = 0, stateEpoch = 0, pollBusy = false, createdTaskId = ''
let pollTimer: ReturnType<typeof setInterval> | undefined

function apply(status: PptTaskStatus) {
  if (!mounted) return
  if (task.value?.taskId === status.task_id && (task.value.revision || 0) > status.revision) return
  stateEpoch++
  ppt.accept(status)
  const ids = new Set((status.slides || []).map(slide => slide.slide_id))
  if (selectedId.value && !ids.has(selectedId.value)) selectedId.value = null
  for (const page of status.live_pages || []) ids.add(page.slide_id)
  if (!status.live_pages?.length) pageVersion.value = 'saved'
  if (canvasId.value && !ids.has(canvasId.value)) canvasId.value = null
  const lastUser = [...(status.chat_messages || [])].reverse().find(message => message.role === 'user')
  if (pendingMessage.value && lastUser?.content === pendingMessage.value.content) pendingMessage.value = null
}
watch(outlineText, outline => {
  if (outlineEditing.value && outlineDraft.value !== outlineBase.value) return
  outlineBase.value = outline; outlineDraft.value = outline
})
watch(() => props.taskId, async id => {
  if (id && id === createdTaskId && task.value?.taskId === id) return
  const run = ++viewRun
  requestingPause.value = false
  error.value = ''; draft.value = ''; pendingFiles.value = []; attached.value = []; pendingMessage.value = null
  mobilePane.value = 'chat'; view.value = 'page'; showSources.value = false
  ppt.clearTask()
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
  ppt.busy = busy.value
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
        if (!status.background_running) void ppt.loadList()
      }
    }
    catch (failure: any) { if (run === viewRun) error.value = failure.message || t('presentation.workspace.error.progress') }
    finally { pollBusy = false }
  }, 3000)
})
onBeforeUnmount(() => { mounted = false; viewRun++; if (pollTimer) clearInterval(pollTimer); ppt.busy = false })

async function finish(status: PptTaskStatus, run: number) {
  if (!mounted || run !== viewRun) return
  apply(status)
  if (!status.background_running) pendingMessage.value = null
  void ppt.loadList()
}
async function operate(operation: (run: number) => Promise<void>) {
  if (busy.value || loading.value) return
  const run = viewRun
  submitting.value = true; ppt.busy = true; error.value = ''
  try { await operation(run) }
  catch (failure: any) {
    if (run === viewRun && mounted) {
      error.value = failure.message || t('presentation.workspace.error.operation')
      pendingMessage.value = null
      if (task.value) try { const status = await getPresentation(task.value.taskId); if (run === viewRun) apply(status) } catch {}
    }
  } finally { if (run === viewRun && mounted) { submitting.value = false; operationLabel.value = '' } }
}
async function send(approval = false) {
  if (!mounted || busy.value || loading.value || (props.taskId && !task.value)) return
  if (!approval && !draft.value.trim() && !pendingFiles.value.length && !attached.value.length) return
  const content = approval ? task.value?.pending_user?.action_message || '' : draft.value.trim() || t('presentation.workspace.chat.autoOutlineRequest')
  if (!content) return
  const messageSelection = selectedId.value
  pendingMessage.value = { id: `pending-${Date.now()}`, role: 'user', content, created_at: new Date().toISOString(), attachments: approval ? [] : [...attached.value, ...pendingFiles.value.map((file, i) => ({ material_id: `pending-${i}`, title: file.name }))] }
  await operate(async run => {
    if (!task.value) {
      operationLabel.value = t('presentation.workspace.progress.creating')
      const created = await createPresentationChat()
      if (run !== viewRun || !mounted) return
      createdTaskId = created.task_id; apply(created); emit('created', created.task_id)
    }
    const id = task.value!.taskId
    if (!approval && pendingFiles.value.length) {
      operationLabel.value = t('presentation.workspace.progress.uploading')
      const before = new Set((task.value?.materials || []).map(material => material.material_id))
      const uploaded = await uploadPresentationMaterials(id, pendingFiles.value)
      if (run !== viewRun || !mounted) return
      attached.value.push(...uploaded.materials.filter(material => !before.has(material.material_id)).map(material => ({ material_id: material.material_id, title: material.title })))
      pendingFiles.value = []
    }
    const body: PptMessageRequest = { message: content, expected_revision: task.value?.revision || 0, selected_slide_id: messageSelection, attachments: approval ? [] : [...attached.value] }
    if (task.value?.stage === 'await_design' && task.value.pending_user?.confirmation_id) { body.confirmation_id = task.value.pending_user.confirmation_id; if (approval) body.approved = true }
    operationLabel.value = ''
    const status = await sendPresentationMessage(id, body)
    if (run !== viewRun || !mounted) return
    if (!approval) { draft.value = ''; attached.value = [] }
    await finish(status, run)
  })
}
async function approve() {
  if (task.value?.pending_user?.confirmation_id) await send(true)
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
function openOutline() { view.value = 'outline'; mobilePane.value = 'pages' }
function editOutline() { outlineBase.value = outlineText.value; outlineDraft.value = outlineText.value; outlineEditing.value = true }
function cancelOutlineEdit() { outlineEditing.value = false; outlineBase.value = outlineText.value; outlineDraft.value = outlineText.value }
async function submitOutline() {
  if (!outlineDraft.value.trim()) return
  draft.value = t('presentation.workspace.outline.applyPrefix') + outlineDraft.value
  await choosePage(null); mobilePane.value = 'chat'; await send()
  if (!draft.value) cancelOutlineEdit()
}
function addFiles(files: File[]) { pendingFiles.value.push(...files) }
function removePendingFile(index: number) { pendingFiles.value.splice(index, 1) }
function openUpdatedPage(slideId: string) { pageVersion.value = 'saved'; void choosePage(slideId); view.value = 'page'; mobilePane.value = 'pages' }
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

.ppt-workspace { flex: 1; min-width: 0; min-height: 0; display: grid; grid-template-columns: var(--chat-width, 350px) 8px minmax(0, 1fr); background: var(--surface); }
.icon-button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 40px; min-height: 40px; border-radius: 6px; color: var(--text-muted); }
.quiet-button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 40px; min-height: 40px; border-radius: 6px; color: var(--text-muted); }
.icon-button:hover { background: var(--surface-2); color: var(--text); } .quiet-button:hover { background: var(--surface-2); color: var(--text); }
.primary-action { display: inline-flex; justify-content: center; align-items: center; gap: 8px; min-height: 42px; padding: 9px 16px; background: var(--accent); color: var(--surface); border-radius: 6px; font-size: 13px; font-weight: 500; }
.primary-action:hover { background: var(--accent-hover); }
.presentation-editor { min-width: 0; min-height: 0; display: flex; flex-direction: column; }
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
.mobile-switch { display: none; } button { transition: background 140ms, color 140ms, border-color 140ms; }
button:disabled { opacity: .45; cursor: not-allowed; } button:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; } textarea { caret-color: var(--accent); }
@media (max-width: 1200px) {
  ::selection { color: var(--text); background: var(--accent-soft); } .editor-header { padding-inline: 16px; }
  .work-title h1 { font-size: 17px; max-width: 30ch; } .save-status { display: none; } .canvas-column { padding: 18px 16px; }
  .download-action { padding-inline: 12px; } .work-title { gap: 6px; }
}
@media (max-width: 900px) {
  .ppt-workspace { display: flex; flex-direction: column; } .mobile-switch { display: flex; border-bottom: 1px solid var(--border); flex-shrink: 0; }
  .mobile-switch button { flex: 1; min-height: 44px; color: var(--text-muted); border-bottom: 2px solid transparent; font-size: 13px; }
  .mobile-switch button[aria-pressed=true] { color: var(--accent-ink); border-bottom-color: var(--accent); }
  .presentation-editor { flex: 1; min-height: 0; } .mobile-chat .presentation-editor { display: none; } .editor-header { min-height: 72px; }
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
.is-compact .panel-separator { display: none; } .is-compact .mobile-switch { display: flex; border-bottom: 1px solid var(--border); flex-shrink: 0; }
.is-compact .mobile-switch button { flex: 1; min-height: 44px; color: var(--text-muted); border-bottom: 2px solid transparent; font-size: 13px; }
.is-compact .mobile-switch button[aria-pressed=true] { color: var(--accent-ink); border-bottom-color: var(--accent); }
.is-compact .presentation-editor { flex: 1; min-height: 0; } .is-compact.mobile-chat .presentation-editor { display: none; }
.is-compact.mobile-pages .creation-chat { display: none; } .is-compact .editor-toolbar { flex-wrap: wrap; }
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
