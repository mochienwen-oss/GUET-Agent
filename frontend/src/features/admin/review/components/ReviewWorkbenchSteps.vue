<template>
  <nav class="steps">
    <button v-for="st in STEPS" :key="st.key" class="step-btn"
            :class="{ on: tab === st.key }"
            @click="emit('update:tab', st.key)">
      <span class="step-ic">
        <Icon :name="st.icon" :size="26" />
        <span v-if="stepDone(st.key) && tab !== st.key" class="ic-check">✓</span>
        <span v-else-if="stepBadge(st.key)" class="step-badge num">{{ stepBadge(st.key) }}</span>
      </span>
      <span class="step-name">{{ $t(st.labelKey) }}</span>
    </button>
  </nav>
</template>

<script setup lang="ts">
// 顶部五步图形化入口：徽标（待办数 / 未入库数 / 可入库数）与完成态全部由文件清单派生。
import { computed } from 'vue'
import Icon from '@/components/common/Icon.vue'
import type { AssetRow, StagingDocMeta } from '@/features/admin/review/api'

const props = defineProps<{
  /** 当前页签名（与父级 tab 同值域） */
  tab: string
  stagingDocs: StagingDocMeta[]
  assets: AssetRow[]
  /** ④ 程序数据视图是否已选资产（决定 data 步骤的完成态） */
  dataAsset: AssetRow | null
}>()
const emit = defineEmits<{ (e: 'update:tab', key: StepKey): void }>()

const STEPS = [
  { key: 'upload', icon: 'upload', labelKey: 'adminReview.step.upload' },
  { key: 'audit', icon: 'check', labelKey: 'adminReview.step.audit' },
  { key: 'ingest', icon: 'download', labelKey: 'adminReview.step.ingest' },
  { key: 'data', icon: 'table', labelKey: 'adminReview.step.data' },
  { key: 'progress', icon: 'overview', labelKey: 'adminReview.step.progress' },
] as const

type StepKey = typeof STEPS[number]['key']

const auditPendingCount = computed(() =>
  props.stagingDocs.reduce((n, d) => n + d.pending, 0)
  + props.assets.reduce((n, a) => n + a.pending, 0))
const ingestReadyCount = computed(() =>
  props.stagingDocs.filter((d) => !d.ingested && d.pending === 0 && d.verified > 0).length)

function stepBadge(key: string): number | null {
  if (key === 'audit') return auditPendingCount.value || null
  if (key === 'ingest') return ingestReadyCount.value || null
  if (key === 'upload') return props.stagingDocs.filter((d) => !d.ingested).length || null
  return null
}
function stepDone(key: string): boolean {
  if (key === 'upload') return props.stagingDocs.length > 0
  if (key === 'ingest') return props.stagingDocs.some((d) => d.ingested)
  if (key === 'data') return !!props.dataAsset
  if (key === 'progress') return false
  return auditPendingCount.value === 0 && props.stagingDocs.length > 0
}
</script>

<style scoped>
/* ── 顶部跳转区块按钮：图形化入口（大图标 + 居中标题），当前步骤 navy 实底 ── */
.steps {
  flex-shrink: 0;
  /* 用 grid auto-fit 而不是 flex-wrap：列数由可用宽度整除决定，1280 这一档不会莫名折成两行。 */
  display: grid; grid-template-columns: repeat(auto-fit, minmax(118px, 1fr)); gap: 12px;
  padding: 14px 24px;
  background: var(--bg);
  border-bottom: 1px solid var(--border);
}
.step-btn {
  position: relative;
  min-width: 0;
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 8px;
  padding: 16px 12px;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--surface);
  cursor: pointer; font-family: var(--font);
  color: var(--text-muted);
  transition: border-color var(--fast) var(--ease), background var(--fast) var(--ease),
              box-shadow var(--fast) var(--ease), color var(--fast) var(--ease);
}
.step-btn:hover { border-color: var(--accent-border); background: var(--surface-2); color: var(--text); }
.step-btn.on {
  background: var(--brand-navy);
  border-color: var(--brand-navy);
  color: var(--text-on-accent);
  box-shadow: var(--shadow-md);
}
.step-ic { position: relative; display: inline-flex; color: currentColor; }
.step-name { font-size: 14.5px; font-weight: 600; letter-spacing: 0.01em; white-space: nowrap; }
.step-badge {
  position: absolute; top: -7px; right: -9px;
  min-width: 18px; height: 18px; line-height: 16px;
  font-size: 11px; font-weight: 600; font-variant-numeric: tabular-nums;
  color: var(--data); background: var(--surface);
  border: 1px solid var(--data-fill); border-radius: 9px; padding: 0 4px;
  text-align: center;
}
.step-btn.on .step-badge { color: var(--text-on-accent); background: var(--data-fill); border-color: var(--data-fill); }
.ic-check {
  position: absolute; top: -6px; right: -8px;
  width: 18px; height: 18px; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 11px; font-weight: 700;
  background: var(--success); color: var(--text-on-accent);
}
</style>
