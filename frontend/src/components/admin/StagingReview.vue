<template>
  <div class="staging">
    <div class="shead">
      <div>
        <h2>预备区 · {{ doc.title }}</h2>
        <p>解析出的块尚未入库——verify 后才允许进检索索引，reject 直接淘汰</p>
      </div>
      <div class="sum">
        <span class="chip ok">已核 {{ doc.verified }}</span>
        <span class="chip warn">待裁 {{ doc.pending }}</span>
        <span class="chip bad">剔除 {{ doc.rejected }}</span>
        <button class="btn-line" :disabled="doc.pending === 0 || scanning" @click="verifyAll">
          {{ scanning ? '处理中…' : '全部确认' }}
        </button>
      </div>
    </div>

    <p v-if="scanning" class="empty">扫描中…</p>
    <p v-else-if="!blocks.length" class="empty">该文档没有可审的块。</p>

    <div v-for="b in blocks" :key="b.chunk_sha256" class="blk" :class="{ decided: !!b.decided }">
      <div class="bhead">
        <span class="bidx num">#{{ b.chunk_index + 1 }}</span>
        <span v-if="b.heading" class="bhead-path">{{ b.heading }}</span>
        <span class="bchars num">{{ b.char_count }} 字</span>
        <span v-if="b.decided === 'verify'" class="chip ok">已确认</span>
        <span v-else-if="b.decided === 'reject'" class="chip bad">已剔除</span>
        <span v-else class="chip warn">待裁</span>
      </div>

      <div v-if="b.review_flags.length" class="flags">
        <span v-for="(f, i) in b.review_flags" :key="i" class="flag">⚠ {{ f }}</span>
      </div>
      <div v-if="b.signals.length" class="sigs">
        <span v-for="sig in b.signals" :key="sig.kind" class="sig" :title="sig.human_reason">
          {{ kindLabel({ scope: 'corpus', kind: sig.kind } as QueueItem) }}
        </span>
      </div>

      <p class="btext">{{ b.text }}</p>

      <div class="bacts" v-if="!b.decided">
        <button class="btn-primary" @click="decide(b, 'verify')"><kbd>✓</kbd> 确认入库</button>
        <button class="btn-danger" @click="decide(b, 'reject')"><kbd>✕</kbd> 剔除</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import api from '../../api'
import { kindLabel, type QueueItem } from '../../api/review'

export interface StagingDoc {
  key: number
  title: string
  markdown: string
  category: string
  source_type: string
  source_filename: string
  asset_id: string | null
  parse_issues: { failed_pages: number[]; empty_pages: number[]; layout_degraded: boolean } | null
  blocks: Block[]
  pending: number
  verified: number
  rejected: number
  ingested?: boolean
}

export interface Block {
  chunk_index: number
  chunk_sha256: string
  text: string
  heading: string
  char_count: number
  review_flags: string[]
  signals: Array<{ kind: string; human_reason: string }>
  decided: 'verify' | 'reject' | null
}

const props = defineProps<{ doc: StagingDoc }>()
const emit = defineEmits<{ (e: 'decided'): void }>()

const blocks = ref<Block[]>(props.doc.blocks ?? [])
const scanning = ref(false)

async function scan() {
  scanning.value = true
  try {
    const res = await api.post('/admin/review/staging/scan', {
      markdown: props.doc.markdown, category: props.doc.category,
    })
    blocks.value = res.data.blocks
    props.doc.pending = res.data.pending
    props.doc.verified = res.data.verified
    props.doc.rejected = res.data.rejected
  } finally {
    scanning.value = false
  }
}
onMounted(scan)

async function decide(b: Block, action: 'verify' | 'reject') {
  await api.post('/admin/review/decide', {
    scope: 'corpus', action, document_id: 0,
    items: [{ scope: 'corpus', kind: 'staging', document_id: 0,
              chunk_sha256: b.chunk_sha256, chunk_index: b.chunk_index,
              title: props.doc.title }],
  })
  b.decided = action
  props.doc[action === 'verify' ? 'verified' : 'rejected']++
  props.doc.pending--
  emit('decided')
}

async function verifyAll() {
  scanning.value = true
  try {
    for (const b of blocks.value.filter((x) => !x.decided)) {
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
.btn-line { height: 30px; padding: 0 12px; border-radius: 8px; border: 1px solid var(--border-strong); background: var(--surface); color: var(--text); font-size: 12px; font-family: var(--font); }
.btn-line:hover:not(:disabled) { background: var(--surface-2); }
.btn-line:disabled { opacity: 0.5; }
.empty { font-size: 13px; color: var(--text-faint); padding: 24px; text-align: center; }

.blk { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; }
.blk.decided { opacity: 0.6; }
.bhead { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.bidx { font-size: 11px; color: var(--text-faint); font-variant-numeric: tabular-nums; }
.bhead-path { font-size: 11px; color: var(--text-faint); }
.bchars { font-size: 11px; color: var(--text-faint); margin-left: auto; font-variant-numeric: tabular-nums; }
.flags { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.flag { font-size: 11px; color: var(--seal); background: var(--seal-soft); border-radius: 5px; padding: 1px 8px; }
.sigs { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.sig { font-size: 11px; color: var(--data); background: var(--data-soft); border: 1px solid var(--data-fill); border-radius: 5px; padding: 1px 8px; cursor: help; }
.btext { margin-top: 8px; font-size: 12.5px; line-height: 1.85; color: var(--text); white-space: pre-wrap; max-height: 140px; overflow-y: auto; }
.bacts { display: flex; gap: 8px; margin-top: 10px; }
.btn-primary, .btn-danger { height: 30px; padding: 0 12px; border-radius: 8px; font-size: 12px; font-family: var(--font); display: inline-flex; align-items: center; gap: 5px; border: none; cursor: pointer; }
.btn-primary { background: var(--brand-navy); color: #fff; }
.btn-primary:hover { background: var(--brand-navy-hover); }
.btn-danger { border: 1px solid var(--border-strong); color: var(--seal); background: var(--surface); }
.btn-danger:hover { background: var(--seal-soft); border-color: var(--seal); }
kbd { font-size: 10px; }
</style>
