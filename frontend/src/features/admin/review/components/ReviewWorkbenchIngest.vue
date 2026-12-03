<template>
  <div class="page-full">
    <p v-if="!stagingDocs.length" class="empty">{{ $t('adminReview.ingest.empty') }}</p>
    <div v-for="d in stagingDocs" :key="d.key" class="ing-card">
      <div class="ing-head">
        <b>{{ d.title }}</b>
        <span class="chip" :class="d.ingested ? 'ok' : d.failed ? 'bad' : d.pending ? 'warn' : 'ready-ing'">
          {{ d.ingested ? $t('adminReview.status.ingested') : d.failed ? $t('adminReview.status.ingestFailed') : d.pending ? $t('adminReview.ingest.pendingBlocks', { n: d.pending }) : $t('adminReview.status.ingestReady') }}
        </span>
      </div>
      <p class="ing-nums num">{{ $t('adminReview.ingest.nums', { verified: d.verified, rejected: d.rejected, pending: d.pending }) }}</p>
      <p class="ing-hint" v-if="!d.ingested">
        {{ d.failed ? $t('adminReview.ingest.hintFailed') : d.pending ? $t('adminReview.ingest.hintPending') : $t('adminReview.ingest.hintReady') }}
      </p>
      <button
        v-if="!d.ingested"
        class="btn-ing" :disabled="d.pending > 0 || d.verified === 0"
        @click="emit('confirm', d)"
      >{{ d.failed ? $t('adminReview.ingest.retry') : $t('adminReview.ingest.confirm') }}{{ $t('adminReview.ingest.blockCount', { n: d.verified }) }}</button>
    </div>
  </div>
</template>

<script setup lang="ts">
// ③ 确认入库：按文件列出 verified/rejected/pending 与可入库按钮，动作上报父级。
import type { StagingDocMeta } from '@/features/admin/review/api'

defineProps<{ stagingDocs: StagingDocMeta[] }>()
const emit = defineEmits<{ (e: 'confirm', doc: StagingDocMeta): void }>()
</script>

<style scoped>
.page-full { flex: 1; min-height: 0; overflow-y: auto; padding: 12px 20px 20px; }
.empty { font-size: 13px; color: var(--text-faint); padding: 32px 16px; text-align: center; }
.chip { font-size: 11px; padding: 1px 8px; border-radius: 5px; border: 1px solid var(--border-strong); color: var(--text-muted); background: var(--surface); cursor: pointer; }
.chip.ok { color: var(--text-faint); background: var(--surface-2); }
.chip.bad { color: var(--seal); background: var(--seal-soft); border-color: var(--seal); }
.chip.warn { color: var(--data); background: var(--data-soft); border-color: var(--data-fill); }
.chip.ready-ing { color: var(--accent-ink); background: var(--accent-soft); border-color: var(--accent-border); }
.ing-card { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; margin-bottom: 12px; }
.ing-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.ing-head b { font-size: 14px; }
.ing-nums { font-size: 12px; color: var(--text-muted); margin-top: 6px; font-variant-numeric: tabular-nums; }
.ing-hint { font-size: 12px; color: var(--text-faint); margin-top: 4px; }
.btn-ing { margin-top: 10px; height: 34px; padding: 0 16px; border-radius: 8px; background: var(--brand-navy); color: var(--text-on-accent); font-size: 13px; font-family: var(--font); border: none; cursor: pointer; }
.btn-ing:hover:not(:disabled) { background: var(--brand-navy-hover); }
.btn-ing:disabled { opacity: 0.5; }

/* ── 审核台滚动条：沿用面板调色，不用浏览器默认灰 ── */
.page-full::-webkit-scrollbar { width: 8px; }
.page-full::-webkit-scrollbar-track { background: transparent; }
.page-full::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 4px; }
.page-full::-webkit-scrollbar-thumb:hover { background: var(--accent-border); }
</style>
