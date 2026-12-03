<template>
  <div class="upload-flow">
    <div class="toolbar">
      <label class="btn btn-accent upload-btn">
        <Icon name="upload" :size="15" /> {{ $t('adminDocs.upload.add') }}
        <input
          type="file"
          ref="fileInput"
          accept=".txt,.md,.pdf,.docx,.html,.htm"
          multiple
          @change="onUpload"
          hidden
        />
      </label>
      <span class="hint">{{ $t('adminDocs.upload.hint') }}</span>
    </div>

    <p v-if="msg" class="msg">{{ msg }}</p>

    <!-- 多选 → 解析队列 → 逐条可编辑 → 确认入库（入库即进入审核数据） -->
    <section v-if="queue.length" class="panel queue">
      <div class="panel-head">
        <div>
          <h2>{{ $t('adminDocs.upload.queueTitle', { n: queue.length }) }}</h2>
          <p>{{ $t('adminDocs.upload.queueHint') }}</p>
        </div>
        <span class="chip chip-accent">{{ $t('adminDocs.upload.parsing', { n: parsingCount }) }}</span>
      </div>

      <div v-for="(it, idx) in queue" :key="it.key" class="qrow">
        <span class="dot" :class="dotClass(it.status)"></span>
        <span class="qn" :title="it.filename">{{ it.title || it.filename }}</span>
        <span class="qs" :class="statusClass(it.status)">{{ statusText(it) }}</span>
        <span class="qacts">
          <button
            class="btn btn-quiet btn-sm"
            :disabled="it.status !== 'ready'"
            @click="editing = idx; reviewTarget = ''"
          >
            {{ $t('common.action.edit') }}
          </button>
          <button class="btn btn-quiet btn-sm" @click="removeItem(idx)">{{ $t('common.action.remove') }}</button>
        </span>
      </div>

      <div class="queue-foot">
        <span class="qsum">{{ $t('adminDocs.upload.summary', { ready: readyCount, parsing: parsingCount }) }}</span>
        <div class="qfoot-acts">
          <button class="btn btn-line" @click="clearQueue">{{ $t('adminDocs.upload.cancelAll') }}</button>
          <button class="btn btn-accent" :disabled="!readyCount || savingAll" @click="saveAll">
            {{ savingAll ? $t('adminDocs.upload.ingesting') : $t('adminDocs.upload.ingestAll', { n: readyCount }) }}
          </button>
        </div>
      </div>
    </section>

    <!-- 处理预览／编辑弹窗 -->
    <div v-if="editing !== null && queue[editing]" class="modal-mask" @click.self="editing = null">
      <div class="modal modal-editor">
        <div class="modal-title">{{ $t('adminDocs.upload.previewTitle', { name: queue[editing].filename }) }}</div>
        <div class="editor-fields">
          <label class="editor-field floating-field">
            <input v-model="queue[editing].title" class="floating-field__control" placeholder=" " />
            <span class="floating-field__label">{{ $t('adminDocs.upload.title') }}</span>
          </label>
          <label class="editor-field floating-field">
            <input v-model="queue[editing].category" class="floating-field__control" list="upload-cat-list" placeholder=" " />
            <span class="floating-field__label">{{ $t('admin.document.category') }}</span>
          </label>
          <datalist id="upload-cat-list">
            <option v-for="c in categories" :key="c" :value="c" />
          </datalist>
        </div>
        <label class="editor-preview floating-field floating-field--multiline">
          <textarea v-model="queue[editing].markdown" class="editor-textarea floating-field__control" spellcheck="false" placeholder=" " />
          <span class="floating-field__label">{{ $t('adminDocs.upload.result') }}</span>
        </label>
        <p v-if="reviewTargets(queue[editing].markdown).length" class="hint" role="status">
          {{ $t('adminDocs.upload.ocrHint') }}
        </p>
        <p v-if="queue[editing].message" class="hint" role="status">{{ queue[editing].message }}</p>
        <div class="modal-actions">
          <select v-if="reviewTargets(queue[editing].markdown).length" v-model="reviewTarget" class="review-picker" :aria-label="$t('adminDocs.upload.ocrAria')">
            <option value="">{{ $t('adminDocs.upload.ocrPick') }}</option>
            <option v-for="target in reviewTargets(queue[editing].markdown)" :key="target.key" :value="target.key">{{ target.label }}</option>
          </select>
          <button
            v-if="reviewTargets(queue[editing].markdown).length"
            class="modal-btn cancel"
            :disabled="!reviewTarget"
            @click="markReviewed(editing)"
          >
            {{ $t('adminDocs.upload.markReviewed') }}
          </button>
          <button class="modal-btn cancel" @click="previewPending(editing)">{{ $t('adminDocs.upload.previewChunks') }}</button>
          <button class="modal-btn cancel" @click="editing = null">{{ $t('common.action.cancel') }}</button>
          <button
            class="modal-btn ok"
            :disabled="queue[editing].status === 'saving'"
            @click="saveItem(editing)"
          >
            {{ queue[editing].status === 'saving' ? $t('adminDocs.upload.ingesting') : $t('adminDocs.upload.confirmIngest') }}
          </button>
        </div>
      </div>
    </div>

    <!-- 队列分块预览弹窗 -->
    <div v-if="previewing" class="modal-mask" @click.self="closePreview">
      <div class="modal modal-chunks">
        <div class="modal-title">{{ $t('adminDocs.chunks.previewTitle', { title: previewing.title }) }}</div>
        <div class="modal-hint">{{ $t('adminDocs.chunks.hint', { n: chunks.length }) }}</div>
        <div class="chunks-list">
          <div v-for="(c, i) in chunks" :key="i" class="chunk">
            <span class="chunk-idx num">#{{ c.chunk_idx }}</span>
            <span class="chunk-text">{{ c.heading_path?.length ? c.heading_path.join(' / ') + '\n\n' : '' }}{{ c.text }}</span>
          </div>
          <div v-if="chunksLoading" class="chunks-loading">{{ $t('common.action.loading') }}</div>
          <div v-else-if="chunks.length === 0" class="chunks-loading">{{ $t('adminDocs.chunks.empty') }}</div>
        </div>
        <div class="modal-actions">
          <button class="modal-btn cancel" @click="closePreview">{{ $t('common.action.close') }}</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script lang="ts">
export type { QStatus, QItem } from '@/features/admin/review/store/uploadQueue'
</script>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import api from '@/api/client'
import Icon from '@/components/common/Icon.vue'
import { reviewTargets, verifyReviewTarget } from '@/features/admin/review/ragReview'
import { useUploadQueue, type QItem } from '@/features/admin/review/store/uploadQueue'
import { useI18n } from 'vue-i18n'

const emit = defineEmits<{ (e: 'changed'): void; (e: 'ready', item: QItem): void }>()
const { t } = useI18n()

// ★ 队列与解析循环在应用级 store 里：切页签/离开后台都不丢
const q = useUploadQueue()
const { items: queue, msg, savingAll, parsingCount, readyCount } = storeToRefs(q)

const fileInput = ref<HTMLInputElement>()
const reviewTarget = ref('')

const editing = ref<number | null>(null)
const previewing = ref<{ title: string } | null>(null)
const chunks = ref<Array<{ chunk_idx: number; heading_path?: string[]; text: string }>>([])
const chunksLoading = ref(false)

/** 分类建议来自知识库现有分类（仅提示，不强制） */
const knownCategories = ref<string[]>([])
const categories = computed(() => knownCategories.value)

function dotClass(s: string) {
  return s === 'error' ? 'dot-bad' : s === 'ready' ? 'dot-ok' : 'dot-warn'
}
function statusClass(s: string) {
  return s === 'error' ? 'bad' : s === 'parsing' || s === 'saving' ? 'run' : 'wait'
}
function statusText(it: QItem) {
  if (it.status === 'parsing') return t('adminDocs.upload.statusParsing')
  if (it.status === 'saving') return t('adminDocs.upload.statusSubmitting')
  if (it.status === 'error') return it.message || t('common.state.failed')
  return t('adminDocs.upload.statusPending')
}

/** 打开面板时拉一次现有分类做建议（父组件 mounted 已有 overview，这里轻量自取） */
async function refreshCategories() {
  try {
    const res = await api.get('/admin/documents')
    knownCategories.value = [...new Set((res.data as Array<{ category?: string }>).map((d) => d.category || '').filter(Boolean))] as string[]
  } catch {
    /* 分类建议失败不阻塞上传 */
  }
}
refreshCategories()

function onUpload(e: Event) {
  const input = e.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  if (!files.length) return
  q.addFiles(files)
}

function removeItem(idx: number) {
  const it = queue.value[idx]
  if (!it) return
  q.removeItem(it.key)
  if (editing.value !== null) {
    if (editing.value === idx) editing.value = null
    else if (editing.value > idx) editing.value -= 1
  }
}

function clearQueue() {
  q.clearQueue()
  editing.value = null
}

async function saveOne(idx: number): Promise<boolean> {
  const it = queue.value[idx]
  if (!it) return false
  if (!it.title.trim() || !it.markdown.trim()) {
    it.status = 'error'
    it.message = t('adminDocs.upload.required')
    return false
  }
  // 严格模式：解析结果交宿主进入「块级审核（预备区）」，人工核过的块才会入库
  emit('ready', it)
  return true
}

function markReviewed(idx: number) {
  const it = queue.value[idx]
  if (!it) return
  it.markdown = verifyReviewTarget(it.markdown, reviewTarget.value)
  reviewTarget.value = ''
  it.message = t('adminDocs.upload.verified')
}

async function previewPending(idx: number) {
  const it = queue.value[idx]
  if (!it) return
  chunks.value = []
  previewing.value = { title: it.title }
  chunksLoading.value = true
  try {
    const res = await api.post('/admin/documents/preview', {
      title: it.title, content: it.markdown, category: it.category, source_type: it.source_type,
    })
    chunks.value = res.data.chunks
  } catch (err: any) {
    previewing.value = null
    it.message = err.message || t('adminDocs.upload.previewError')
  } finally {
    chunksLoading.value = false
  }
}

function closePreview() {
  previewing.value = null
}

async function saveItem(idx: number) {
  const ok = await saveOne(idx)
  if (!ok) return
  const it = queue.value[idx]
  const title = it?.title || ''
  if (it) q.removeItem(it.key)
  if (editing.value === idx) editing.value = null
  msg.value = t('adminDocs.upload.submittedOne', { title })
  emit('changed')
}

async function saveAll() {
  savingAll.value = true
  msg.value = ''
  let ok = 0
  const failed: string[] = []
  // 倒序走：成功即从队列里摘掉，不会影响还没处理的那些下标
  for (let i = queue.value.length - 1; i >= 0; i--) {
    if (queue.value[i].status !== 'ready') continue
    const title = queue.value[i].title
    if (await saveOne(i)) {
      q.removeItem(queue.value[i].key)
      ok += 1
    } else {
      failed.push(title)
    }
  }
  msg.value = failed.length
    ? t('adminDocs.upload.submittedSome', { ok, failed: failed.length, names: failed.join(t('adminDocs.upload.nameSeparator')) })
    : t('adminDocs.upload.submittedAll', { ok })
  savingAll.value = false
  emit('changed')
}
</script>

<style scoped>
.upload-flow { display: flex; flex-direction: column; gap: 12px; margin-bottom: 16px; }
.toolbar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.msg { font-size: 13px; color: var(--text-muted); }
.hint { font-size: 12px; color: var(--text-faint); line-height: 1.6; }

.btn { height: 36px; padding: 0 14px; border-radius: 8px; font-size: 13px; display: inline-flex; align-items: center; gap: 7px; font-family: var(--font); cursor: pointer; border: none; }
.btn-accent { background: var(--brand-navy); color: var(--text-on-accent); }
.btn-accent:hover:not(:disabled) { background: var(--brand-navy-hover); }
.btn-accent:disabled { opacity: 0.5; }
.btn-line { border: 1px solid var(--border-strong); color: var(--text); background: var(--surface); }
.btn-line:hover:not(:disabled) { background: var(--surface-2); }
.btn-line:disabled { opacity: 0.5; }
.btn-quiet { background: transparent; color: var(--text-muted); padding: 0 8px; height: 28px; }
.btn-quiet:hover:not(:disabled) { color: var(--text); background: var(--surface-2); }
.btn-sm { font-size: 12px; }

.panel { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; }
.panel-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.panel-head h2 { font-size: 14px; font-weight: 600; }
.panel-head p { font-size: 12px; color: var(--text-faint); margin-top: 2px; }
.chip-accent { font-size: 11px; color: var(--accent-ink); background: var(--accent-soft); border: 1px solid var(--accent-border); border-radius: 5px; padding: 1px 8px; }

.dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.dot-ok { background: var(--success); }
.dot-warn { background: var(--data-fill); }
.dot-bad { background: var(--seal); }
.queue .panel-head { margin-bottom: 12px; }
.qrow { display: flex; align-items: center; gap: 10px; padding: 8px 0; border-bottom: 1px dashed var(--border); font-size: 13px; }
.qn { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text); }
.qs { font-size: 12px; color: var(--text-faint); white-space: nowrap; }
.qs.wait { color: var(--text-faint); }
.qs.run { color: var(--data); }
.qs.bad { color: var(--seal); }
.qacts { display: flex; gap: 6px; }
.queue-foot { display: flex; align-items: center; justify-content: space-between; padding-top: 10px; }
.qsum { font-size: 12px; color: var(--text-faint); }
.qfoot-acts { display: flex; gap: 8px; }

.modal-mask { position: fixed; inset: 0; background: rgba(15, 28, 48, 0.45); display: grid; place-items: center; z-index: var(--z-modal); }
.modal { background: var(--surface); border-radius: 14px; padding: 20px 22px; width: min(440px, calc(100vw - 48px)); box-shadow: var(--shadow-lg); }
.modal-editor { width: min(860px, calc(100vw - 64px)); }
.modal-chunks { width: min(720px, calc(100vw - 64px)); }
.modal-title { font-size: 15px; font-weight: 600; }
.modal-desc { font-size: 13px; color: var(--text-muted); margin-top: 6px; }
.modal-hint { font-size: 12px; color: var(--text-faint); margin-top: 4px; }
.editor-fields { display: flex; gap: 12px; margin-top: 14px; }
.editor-field { flex: 1; --floating-font: 13px; --floating-inset: 11px; }
.editor-field input { width: 100%; height: 32px; border: 1px solid var(--border-strong); border-radius: 6px; padding: 0 10px; font-size: 13px; font-family: var(--font); color: var(--text); }
.editor-preview { margin-top: 16px; --floating-textarea-top: 21px; --floating-bg: var(--surface-2); --floating-inset: 13px; --floating-font: 13px; }
.editor-textarea { display: block; width: 100%; height: 320px; border: 1px solid var(--border-strong); border-radius: 8px; padding: 10px 12px; font-size: 12.5px; line-height: 1.7; font-family: var(--font); color: var(--text); resize: vertical; background: var(--surface-2); }
.modal-actions { display: flex; justify-content: flex-end; align-items: center; gap: 8px; margin-top: 16px; flex-wrap: wrap; }
.modal-btn { height: 32px; padding: 0 14px; border-radius: 8px; font-size: 13px; font-family: var(--font); cursor: pointer; border: 1px solid var(--border-strong); background: var(--surface); color: var(--text); }
.modal-btn.ok { background: var(--brand-navy); border-color: var(--brand-navy); color: var(--text-on-accent); }
.modal-btn.ok:hover:not(:disabled) { background: var(--brand-navy-hover); }
.modal-btn.danger { color: var(--seal); border-color: var(--seal); }
.review-picker { height: 32px; border: 1px solid var(--border-strong); border-radius: 8px; font-size: 12px; font-family: var(--font); max-width: 260px; }

.chunks-list { max-height: 420px; overflow-y: auto; margin-top: 12px; display: flex; flex-direction: column; gap: 8px; }
.chunk { display: flex; gap: 8px; padding: 8px 10px; background: var(--surface-2); border: 1px solid var(--border); border-radius: 8px; font-size: 12.5px; line-height: 1.7; color: var(--text); white-space: pre-wrap; }
.chunk-idx { color: var(--text-faint); font-variant-numeric: tabular-nums; flex-shrink: 0; }
.chunks-loading { font-size: 12px; color: var(--text-faint); text-align: center; padding: 16px; }
</style>
