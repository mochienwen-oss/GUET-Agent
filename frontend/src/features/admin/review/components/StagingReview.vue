<template>
  <div class="staging" ref="root">
    <div class="shead">
      <div>
        <h2>{{ $t('adminStaging.review.title', { title: doc.title }) }}</h2>
        <p>{{ $t('adminStaging.review.hint') }}</p>
      </div>
      <div class="sum">
        <span class="chip ok">{{ $t('adminStaging.review.chipVerified', { n: doc.verified }) }}</span>
        <span class="chip warn">{{ $t('adminStaging.review.chipPending', { n: doc.pending }) }}</span>
        <span class="chip bad">{{ $t('adminStaging.review.chipRejected', { n: doc.rejected }) }}</span>
        <button class="btn-line" :disabled="!visiblePending.length || scanning" @click="verifyAll">
          {{ scanning ? $t('adminStaging.review.busy') : (contentType ? $t('adminStaging.review.verifyAllScoped') : $t('adminStaging.review.verifyAll')) }}
        </button>
      </div>
    </div>

    <p v-if="scanning" class="empty">{{ $t('adminStaging.review.scanning') }}</p>
    <p v-else-if="!blocks.length" class="empty">{{ $t('adminStaging.review.emptyNoBlocks') }}</p>
    <p v-else-if="!visibleBlocks.length" class="empty">{{ $t('adminStaging.review.emptyNoTypeBlocks') }}</p>

    <div
      v-for="b in visibleBlocks"
      :key="b.chunk_sha256"
      class="blk"
      :data-sha="b.chunk_sha256"
      :class="{ decided: !!b.decided, focused: focusedSha === b.chunk_sha256 }"
      @click="focus(b)"
    >
      <div class="bhead">
        <span class="bidx num">#{{ b.chunk_index + 1 }}</span>
        <span class="btype" :class="b.content_type">{{ typeLabel(b.content_type) }}</span>
        <span v-if="b.heading" class="bhead-path">{{ b.heading }}</span>
        <span v-if="b.row_number" class="bhead-path">{{ $t('adminStaging.review.sourceRow', { n: b.row_number }) }}</span>
        <span v-if="b.edited" class="chip edited">{{ $t('adminStaging.review.chipEdited') }}</span>
        <span class="bchars num">{{ $t('adminStaging.review.meta', { chars: b.char_count, page: b.page }) }}</span>
        <span v-if="b.decided === 'verify'" class="chip ok">{{ $t('adminStaging.review.stateVerified') }}</span>
        <span v-else-if="b.decided === 'reject'" class="chip bad">{{ $t('adminStaging.review.stateRejected') }}</span>
        <span v-else class="chip warn">{{ $t('adminStaging.review.statePending') }}</span>
      </div>

      <p class="bparent">{{ $t('adminStaging.review.parentLabel') }}{{ b.block_type === 'table' ? ($t('adminStaging.review.parentTable') + ((b.group_path || []).length ? ' / ' + (b.group_path || []).join(' / ') : '')) : $t('adminStaging.review.parentSection') }}</p>

      <div v-if="b.review_flags.length" class="flags">
        <span v-for="(f, i) in b.review_flags" :key="i" class="flag">⚠ {{ f }}</span>
      </div>
      <div v-if="b.signals.length" class="sigs">
        <span v-for="sig in b.signals" :key="sig.kind" class="sig" :title="sig.human_reason">
          {{ signalLabel(sig.kind) }}
        </span>
      </div>

      <p class="btext">{{ showOriginal === b.chunk_sha256 ? b.original_text : b.text }}</p>

      <!-- 人工编辑：修正解析/OCR 错误，保存后随 verify 入库 -->
      <div v-if="editingSha === b.chunk_sha256" class="bedit" @click.stop>
        <label class="bedit-field floating-field floating-field--multiline">
          <textarea v-model="editDraft" class="bedit-area floating-field__control" rows="6" spellcheck="false" placeholder=" " />
          <span class="floating-field__label">{{ $t('adminStaging.review.textLabel') }}</span>
        </label>
        <div class="bedit-acts">
          <button class="btn-primary" :disabled="!editDraft.trim() || savingEdit" @click="saveEdit(b)">
            {{ savingEdit ? $t('common.action.saving') : $t('adminStaging.review.saveEdit') }}
          </button>
          <button class="btn-line" @click="editingSha = null">{{ $t('common.action.cancel') }}</button>
          <span class="bedit-hint">{{ $t('adminStaging.review.editHint') }}</span>
        </div>
      </div>

      <div class="bacts" v-if="editingSha !== b.chunk_sha256">
        <template v-if="!b.decided">
          <button class="btn-primary" @click.stop="decide(b, 'verify')">✓ {{ $t('adminStaging.review.approve') }}</button>
          <button v-if="b.block_type !== 'table'" class="btn-line" @click.stop="startEdit(b)">✎ {{ $t('common.action.edit') }}</button>
          <button class="btn-danger" @click.stop="decide(b, 'reject')">✕ {{ $t('adminStaging.review.reject') }}</button>
        </template>
        <button v-if="b.edited" class="btn-line" @click.stop="revertEdit(b)">{{ $t('adminStaging.review.revert') }}</button>
        <button v-if="b.edited" class="btn-line" @click.stop="showOriginal = showOriginal === b.chunk_sha256 ? '' : b.chunk_sha256">
          {{ showOriginal === b.chunk_sha256 ? $t('adminStaging.review.showEdited') : $t('adminStaging.review.showOriginal') }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '@/api/client'
import {
  editStagingBlock, revertStagingBlock,
  type ContentType, type StagingDocMeta,
} from '@/features/admin/review/api'

export interface Block {
  chunk_index: number
  chunk_sha256: string
  text: string
  original_text: string
  edited: boolean
  heading: string
  char_count: number
  block_type: string
  content_type: ContentType
  parent_id?: string
  section_parent_id?: string
  table_id?: string
  row_id?: string
  row_number?: number | null
  group_path?: string[]
  entity_type?: string
  source_span: [number, number]
  page: number
  review_flags: string[]
  signals: Array<{ kind: string; human_reason: string }>
  decided: 'verify' | 'reject' | null
}

const props = defineProps<{ doc: StagingDocMeta; contentType: '' | ContentType }>()
const emit = defineEmits<{ (e: 'decided'): void; (e: 'focus', block: Block): void; (e: 'scroll', fraction: number): void }>()

const { t } = useI18n()

/** 内容类型标签：语言包列全三种，未知值走兜底键。 */
function typeLabel(ct: string): string {
  return ['table', 'text', 'image'].includes(ct) ? t(`adminStaging.type.${ct}`) : t('adminStaging.type.other')
}

/** 审核信号标签：与 api.ts 的 CORPUS_KIND_LABELS 对齐，未知 kind 原样显示。 */
const SIGNAL_KINDS = [
  'ocr_unverified', 'fragment_block', 'mid_sentence_cut', 'table_orphan',
  'article_gap', 'page_residue', 'near_duplicate', 'char_anomaly',
]
function signalLabel(kind: string): string {
  return SIGNAL_KINDS.includes(kind) ? t(`adminStaging.signal.${kind}`) : kind
}

const blocks = ref<Block[]>([])
const scanning = ref(false)
const focusedSha = ref('')
const editingSha = ref<string | null>(null)
const editDraft = ref('')
const savingEdit = ref(false)
const showOriginal = ref('')

const visibleBlocks = computed(() =>
  props.contentType ? blocks.value.filter((b) => b.content_type === props.contentType) : blocks.value)
const visiblePending = computed(() => visibleBlocks.value.filter((b) => !b.decided))

async function scan() {
  scanning.value = true
  try {
    const res = await api.post('/admin/review/staging/scan', {
      markdown: props.doc.markdown, category: props.doc.category,
      staging_key: props.doc.key,
    })
    blocks.value = res.data.blocks
    props.doc.pending = res.data.pending
    props.doc.verified = res.data.verified
    props.doc.rejected = res.data.rejected
    if (blocks.value.length) focus(blocks.value[0])
  } finally {
    scanning.value = false
  }
}
onMounted(scan)

// 滚动跟随：往下翻队列时，原文对照自动跟到最上方可见块（编辑中不打断）
const root = ref<HTMLElement>()
let scrollEl: HTMLElement | null = null
let scrollTimer = 0
function onQueueScroll() {
  if (scrollEl) {
    const max = scrollEl.scrollHeight - scrollEl.clientHeight
    emit('scroll', max > 0 ? scrollEl.scrollTop / max : 0)
  }
  if (scrollTimer || editingSha.value) return
  scrollTimer = window.setTimeout(() => {
    scrollTimer = 0
    if (!scrollEl || editingSha.value) return
    const top = scrollEl.getBoundingClientRect().top + 90
    let hit: string | null = null
    for (const el of scrollEl.querySelectorAll<HTMLElement>('.blk[data-sha]')) {
      if (el.getBoundingClientRect().top <= top) hit = el.dataset.sha ?? null
      else break
    }
    if (hit && hit !== focusedSha.value) {
      const b = blocks.value.find((x) => x.chunk_sha256 === hit)
      if (b) focus(b)
    }
  }, 150)
}
onMounted(() => {
  scrollEl = (root.value?.closest('.staging-wrap') as HTMLElement) ?? null
  scrollEl?.addEventListener('scroll', onQueueScroll, { passive: true })
})
onBeforeUnmount(() => {
  scrollEl?.removeEventListener('scroll', onQueueScroll)
  if (scrollTimer) clearTimeout(scrollTimer)
})

function focus(b: Block) {
  focusedSha.value = b.chunk_sha256
  emit('focus', b)
}

function startEdit(b: Block) {
  editingSha.value = b.chunk_sha256
  editDraft.value = b.text
  focus(b)
}

async function saveEdit(b: Block) {
  savingEdit.value = true
  try {
    await editStagingBlock(props.doc.key, b.chunk_sha256, editDraft.value)
    if (!b.edited) b.original_text = b.text
    b.text = editDraft.value
    b.edited = true
    b.char_count = editDraft.value.length
    editingSha.value = null
    showOriginal.value = ''
  } catch (e) {
    window.alert(e instanceof Error ? e.message : t('adminStaging.error.saveEdit'))
  } finally {
    savingEdit.value = false
  }
}

async function revertEdit(b: Block) {
  try {
    await revertStagingBlock(props.doc.key, b.chunk_sha256)
    b.text = b.original_text
    b.edited = false
    b.original_text = ''
    b.char_count = b.text.length
    showOriginal.value = ''
  } catch (e) {
    window.alert(e instanceof Error ? e.message : t('adminStaging.error.revert'))
  }
}

async function decide(b: Block, action: 'verify' | 'reject') {
  await api.post('/admin/review/decide', {
    scope: 'corpus', action, document_id: 0,
    items: [{ scope: 'corpus', kind: 'staging', document_id: 0,
              chunk_sha256: b.chunk_sha256, chunk_index: b.chunk_index,
              title: props.doc.title, asset_id: props.doc.asset_id }],
  })
  b.decided = action
  props.doc[action === 'verify' ? 'verified' : 'rejected']++
  props.doc.pending--
  emit('decided')
}

async function verifyAll() {
  scanning.value = true
  try {
    for (const b of visiblePending.value) {
      await decide(b, 'verify')
    }
  } finally {
    scanning.value = false
  }
}
</script>

<style scoped>
.staging { display: flex; flex-direction: column; gap: 10px; }
/* 中栏可能是 340 宽：标题与计数条放不下时整条换行，标题不再被压成竖排。 */
.shead { display: flex; align-items: flex-start; justify-content: space-between; flex-wrap: wrap; gap: 8px 12px; }
.shead > div:first-child { flex: 1 1 220px; min-width: 0; }
.shead h2 { font-size: 15px; font-weight: 600; }
.shead p { font-size: 12px; color: var(--text-faint); margin-top: 2px; }
.sum { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; flex-shrink: 0; }
.chip { font-size: 11px; padding: 1px 8px; border-radius: 5px; border: 1px solid var(--border-strong); color: var(--text-muted); background: var(--surface); }
.chip.ok { color: var(--text-faint); background: var(--surface-2); }
.chip.warn { color: var(--data); background: var(--data-soft); border-color: var(--data-fill); }
.chip.bad { color: var(--seal); background: var(--seal-soft); }
.chip.edited { color: var(--accent-ink); background: var(--accent-soft); border-color: var(--accent-border); }
.btn-line { height: 30px; padding: 0 12px; border-radius: 8px; border: 1px solid var(--border-strong); background: var(--surface); color: var(--text); font-size: 12px; font-family: var(--font); cursor: pointer; }
.btn-line:hover:not(:disabled) { background: var(--surface-2); }
.btn-line:disabled { opacity: 0.5; }
.empty { font-size: 13px; color: var(--text-faint); padding: 24px; text-align: center; }

.blk { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; cursor: pointer; transition: border-color var(--fast) var(--ease), box-shadow var(--fast) var(--ease); }
.blk:hover { border-color: var(--border-strong); }
.blk.focused { border-color: var(--accent-border); box-shadow: 0 0 0 2px var(--accent-soft), var(--shadow-md); }
.blk.decided { opacity: 0.6; }
.bhead { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.bidx { font-size: 11px; color: var(--text-faint); font-variant-numeric: tabular-nums; }
.btype { font-size: 10.5px; font-weight: 600; border-radius: 5px; padding: 1px 8px; }
.btype.table { color: var(--accent-ink); background: var(--accent-soft); }
.btype.text { color: var(--text-muted); background: var(--surface-2); }
.btype.image { color: var(--data); background: var(--data-soft); }
.bhead-path { font-size: 11px; color: var(--text-faint); }
.bparent { margin-top: 6px; font-size: 11px; color: var(--text-faint); }
.bchars { font-size: 11px; color: var(--text-faint); margin-left: auto; font-variant-numeric: tabular-nums; }
.flags { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.flag { font-size: 11px; color: var(--seal); background: var(--seal-soft); border-radius: 5px; padding: 1px 8px; }
.sigs { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.sig { font-size: 11px; color: var(--data); background: var(--data-soft); border: 1px solid var(--data-fill); border-radius: 5px; padding: 1px 8px; cursor: help; }
.btext { margin-top: 8px; font-size: 12.5px; line-height: 1.85; color: var(--text); white-space: pre-wrap; max-height: 140px; overflow-y: auto; }

.bedit { margin-top: 10px; }
.bedit-field { --floating-bg: var(--surface-2); --floating-textarea-top: 21px; --floating-font: 13px; }
.bedit-area { display: block; width: 100%; border: 1px solid var(--accent-border); border-radius: 8px; background: var(--surface-2); padding: 9px 11px; font-size: 12.5px; line-height: 1.8; font-family: var(--font); color: var(--text); resize: vertical; }
.bedit-area:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent-soft); }
.bedit-acts { display: flex; align-items: center; gap: 8px; margin-top: 8px; }
.bedit-hint { font-size: 11px; color: var(--text-faint); }

.bacts { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
.btn-primary, .btn-danger { height: 30px; padding: 0 12px; border-radius: 8px; font-size: 12px; font-family: var(--font); display: inline-flex; align-items: center; gap: 5px; border: none; cursor: pointer; }
.btn-primary { background: var(--brand-navy); color: var(--text-on-accent); }
.btn-primary:hover:not(:disabled) { background: var(--brand-navy-hover); }
.btn-primary:disabled { opacity: 0.5; }
.btn-danger { border: 1px solid var(--border-strong); color: var(--seal); background: var(--surface); }
.btn-danger:hover { background: var(--seal-soft); border-color: var(--seal); }

.btext::-webkit-scrollbar, .bedit-area::-webkit-scrollbar { width: 8px; }
.btext::-webkit-scrollbar-track, .bedit-area::-webkit-scrollbar-track { background: transparent; }
.btext::-webkit-scrollbar-thumb, .bedit-area::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 4px; }
.btext::-webkit-scrollbar-thumb:hover, .bedit-area::-webkit-scrollbar-thumb:hover { background: var(--accent-border); }
</style>
