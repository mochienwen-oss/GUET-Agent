<template>
  <div class="pgv">
    <div class="pgsum">
      <div class="pg-card">
        <div class="num">{{ assets.length }}</div>
        <div class="lbl">{{ $t('adminStaging.progress.totalDocs') }}</div>
      </div>
      <div class="pg-card warn">
        <div class="num">{{ totalPending }}</div>
        <div class="lbl">{{ $t('adminStaging.progress.pendingItems') }}</div>
      </div>
      <div class="pg-card ok">
        <div class="num">{{ totalDecided }}</div>
        <div class="lbl">{{ $t('adminStaging.progress.decided') }}</div>
      </div>
      <div class="pg-card">
        <div class="num">{{ stagingDocs.length }}</div>
        <div class="lbl">{{ $t('adminStaging.progress.stagingDocs') }}</div>
      </div>
    </div>

    <div class="pg-list">
      <div v-for="a in assets" :key="a.kind + a.id" class="pg-row">
        <span class="kind-chip" :class="a.kind">{{ a.kind === 'plan' ? $t('adminStaging.progress.kindPlan') : $t('adminStaging.progress.kindCorpus') }}</span>
        <span class="pg-title" :title="a.title">{{ a.title }}</span>
        <div class="bar">
          <div class="seg ok" :style="{ width: segW(a, 'ok') }"></div>
          <div class="seg warn" :style="{ width: segW(a, 'warn') }"></div>
          <div class="seg bad" :style="{ width: segW(a, 'bad') }"></div>
        </div>
        <span class="pg-nums num">
          {{ $t('adminStaging.progress.nums', { verified: a.verified ?? 0, pending: a.pending, rejected: a.rejected ?? 0 }) }}
        </span>
        <span class="phase" :class="phaseOf(a)">{{ phaseText(a) }}</span>
      </div>

      <div v-for="d in stagingDocs" :key="'s' + d.key" class="pg-row staging">
        <span class="kind-chip staging">{{ $t('adminStaging.progress.stagingChip') }}</span>
        <span class="pg-title" :title="d.title">{{ d.title }}</span>
        <div class="bar">
          <div class="seg warn" :style="{ width: (d.pending / Math.max(d.pending + d.verified + d.rejected, 1) * 100) + '%' }"></div>
        </div>
        <span class="pg-nums num">{{ $t('adminStaging.progress.stagingNums', { pending: d.pending, verified: d.verified, rejected: d.rejected }) }}</span>
        <span class="phase">{{ d.ingested ? $t('adminStaging.progress.ingested') : $t('adminStaging.progress.pendingIngest') }}</span>
      </div>

      <p v-if="!assets.length && !stagingDocs.length" class="empty">{{ $t('adminStaging.progress.empty') }}</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import type { AssetRow, StagingDocMeta } from '@/features/admin/review/api'

const props = defineProps<{ assets: AssetRow[]; stagingDocs: StagingDocMeta[] }>()

const { t } = useI18n()

const totalPending = computed(() =>
  props.assets.reduce((n, a) => n + a.pending, 0)
  + props.stagingDocs.reduce((n, d) => n + d.pending, 0))
const totalDecided = computed(() =>
  props.assets.reduce((n, a) => n + (a.verified ?? 0) + (a.rejected ?? 0), 0)
  + props.stagingDocs.reduce((n, d) => n + d.verified + d.rejected, 0))

function segW(a: AssetRow, which: 'ok' | 'warn' | 'bad'): string {
  const total = a.pending + (a.verified ?? 0) + (a.rejected ?? 0)
  if (!total) return '0%'
  const v = which === 'ok' ? (a.verified ?? 0) : which === 'warn' ? a.pending : (a.rejected ?? 0)
  return (v / total * 100) + '%'
}

function phaseOf(a: AssetRow): string {
  if (a.pending > 0) return 'in-review'
  return 'done'
}
function phaseText(a: AssetRow): string {
  return a.pending > 0 ? t('adminStaging.progress.phaseReviewing', { n: a.pending }) : t('adminStaging.progress.phaseDone')
}
</script>

<style scoped>
.pgv { display: flex; flex-direction: column; gap: 14px; }
/* auto-fit：宽屏四列，窄屏自动折成两列，不会把文案压成竖排。 */
.pgsum { display: grid; grid-template-columns: repeat(auto-fit, minmax(132px, 1fr)); gap: 12px; }
.pg-card { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; }
.pg-card .num { font-size: 28px; font-weight: 600; font-variant-numeric: tabular-nums; color: var(--text); }
.pg-card.warn .num { color: var(--data); }
.pg-card.ok .num { color: var(--text-muted); }
.pg-card .lbl { font-size: 12px; color: var(--text-faint); margin-top: 2px; }

.pg-list { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 6px 16px; }
/* 允许折行：极窄时进度条整条掉到下一行，而不是把整页顶出横向滚动条。 */
.pg-row { display: flex; flex-wrap: wrap; row-gap: 8px; align-items: center; gap: 10px; padding: 10px 0; border-bottom: 1px dashed var(--border); font-size: 13px; }
.pg-row:last-child { border-bottom: none; }
.kind-chip { flex-shrink: 0; font-size: 11px; border-radius: 5px; padding: 1px 8px; border: 1px solid var(--border-strong); color: var(--text-muted); }
.kind-chip.plan { color: var(--accent-ink); background: var(--accent-soft); border-color: var(--accent-border); }
.kind-chip.staging { color: var(--data); background: var(--data-soft); border-color: var(--data-fill); }
.pg-title { flex: 1 1 220px; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text); }
.bar { flex: 1 1 80px; min-width: 40px; height: 8px; border-radius: 4px; background: var(--surface-2); display: flex; overflow: hidden; }
.seg { height: 100%; }
.seg.ok { background: var(--success); }
.seg.warn { background: var(--data-fill); }
.seg.bad { background: var(--border-strong); }
.pg-nums { flex-shrink: 0; font-size: 11.5px; color: var(--text-faint); font-variant-numeric: tabular-nums; }
.phase { flex-shrink: 0; font-size: 11px; border-radius: 5px; padding: 1px 8px; background: var(--surface-2); color: var(--text-faint); }
.phase.in-review { color: var(--data); background: var(--data-soft); }
.empty { font-size: 13px; color: var(--text-faint); padding: 24px; text-align: center; }
</style>
