<template>
  <div class="staging" ref="root">
    <div class="shead">
      <div>
        <h2>预备区 · {{ doc.title }}</h2>
        <p>解析出的块尚未入库——可编辑修正、确认后入库，剔除直接淘汰；点击块可在右栏对照原文</p>
      </div>
      <div class="sum">
        <span class="chip ok">已核 {{ doc.verified }}</span>
        <span class="chip warn">待裁 {{ doc.pending }}</span>
        <span class="chip bad">剔除 {{ doc.rejected }}</span>
        <button class="btn-line" :disabled="!visiblePending.length || scanning" @click="verifyAll">
          {{ scanning ? '处理中…' : `全部确认${contentType ? '（当前类型）' : ''}` }}
        </button>
      </div>
    </div>

    <p v-if="scanning" class="empty">扫描中…</p>
    <p v-else-if="!blocks.length" class="empty">该文档没有可审的块。</p>
    <p v-else-if="!visibleBlocks.length" class="empty">当前内容类型下没有块。</p>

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
        <span class="btype" :class="b.content_type">{{ CONTENT_TYPE_LABELS[b.content_type] ?? '文本' }}</span>
        <span v-if="b.heading" class="bhead-path">{{ b.heading }}</span>
        <span v-if="b.edited" class="chip edited">已编辑</span>
        <span class="bchars num">{{ b.char_count }} 字 · 第 {{ b.page }} 页</span>
        <span v-if="b.decided === 'verify'" class="chip ok">已确认</span>
        <span v-else-if="b.decided === 'reject'" class="chip bad">已剔除</span>
        <span v-else class="chip warn">待裁</span>
      </div>

      <p class="bparent">父集（模型回读对象）：{{ b.block_type === 'table' ? ('整表' + ((b.group_path || []).length ? ' / ' + (b.group_path || []).join(' / ') : '')) : '同标题整节' }}</p>

      <div v-if="b.review_flags.length" class="flags">
        <span v-for="(f, i) in b.review_flags" :key="i" class="flag">⚠ {{ f }}</span>
      </div>
      <div v-if="b.signals.length" class="sigs">
        <span v-for="sig in b.signals" :key="sig.kind" class="sig" :title="sig.human_reason">
          {{ kindLabel({ scope: 'corpus', kind: sig.kind } as QueueItem) }}
        </span>
      </div>

      <p class="btext">{{ showOriginal === b.chunk_sha256 ? b.original_text : b.text }}</p>

      <!-- 人工编辑：修正解析/OCR 错误，保存后随 verify 入库 -->
      <div v-if="editingSha === b.chunk_sha256" class="bedit" @click.stop>
        <textarea v-model="editDraft" class="bedit-area" rows="6" spellcheck="false" />
        <div class="bedit-acts">
          <button class="btn-primary" :disabled="!editDraft.trim() || savingEdit" @click="saveEdit(b)">
            {{ savingEdit ? '保存中…' : '保存编辑' }}
          </button>
          <button class="btn-line" @click="editingSha = null">取消</button>
          <span class="bedit-hint">编辑以原块身份保存，确认后入库的就是这段文字</span>
        </div>
      </div>

      <div class="bacts" v-if="editingSha !== b.chunk_sha256">
        <template v-if="!b.decided">
          <button class="btn-primary" @click.stop="decide(b, 'verify')">✓ 确认入库</button>
          <button class="btn-line" @click.stop="startEdit(b)">✎ 编辑</button>
          <button class="btn-danger" @click.stop="decide(b, 'reject')">✕ 剔除</button>
        </template>
        <button v-if="b.edited" class="btn-line" @click.stop="revertEdit(b)">还原原文</button>
        <button v-if="b.edited" class="btn-line" @click.stop="showOriginal = showOriginal === b.chunk_sha256 ? '' : b.chunk_sha256">
          {{ showOriginal === b.chunk_sha256 ? '看编辑后' : '对照原文' }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import api from '../../api'
import {
  CONTENT_TYPE_LABELS, editStagingBlock, kindLabel, revertStagingBlock,
  type ContentType, type QueueItem, type StagingDocMeta,
} from '../../api/review'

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
    window.alert(e instanceof Error ? e.message : '保存编辑失败')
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
    window.alert(e instanceof Error ? e.message : '还原失败')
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
.shead { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.shead h2 { font-size: 15px; font-weight: 600; }
.shead p { font-size: 12px; color: var(--text-faint); margin-top: 2px; }
.sum { display: flex; align-items: center; gap: 6px; flex-shrink: 0; }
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
.bedit-area { width: 100%; border: 1px solid var(--accent-border); border-radius: 8px; background: var(--surface-2); padding: 9px 11px; font-size: 12.5px; line-height: 1.8; font-family: var(--font); color: var(--text); resize: vertical; }
.bedit-area:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 2px var(--accent-soft); }
.bedit-acts { display: flex; align-items: center; gap: 8px; margin-top: 8px; }
.bedit-hint { font-size: 11px; color: var(--text-faint); }

.bacts { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
.btn-primary, .btn-danger { height: 30px; padding: 0 12px; border-radius: 8px; font-size: 12px; font-family: var(--font); display: inline-flex; align-items: center; gap: 5px; border: none; cursor: pointer; }
.btn-primary { background: var(--brand-navy); color: #fff; }
.btn-primary:hover:not(:disabled) { background: var(--brand-navy-hover); }
.btn-primary:disabled { opacity: 0.5; }
.btn-danger { border: 1px solid var(--border-strong); color: var(--seal); background: var(--surface); }
.btn-danger:hover { background: var(--seal-soft); border-color: var(--seal); }

.btext::-webkit-scrollbar, .bedit-area::-webkit-scrollbar { width: 8px; }
.btext::-webkit-scrollbar-track, .bedit-area::-webkit-scrollbar-track { background: transparent; }
.btext::-webkit-scrollbar-thumb, .bedit-area::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 4px; }
.btext::-webkit-scrollbar-thumb:hover, .bedit-area::-webkit-scrollbar-thumb:hover { background: var(--accent-border); }
</style>