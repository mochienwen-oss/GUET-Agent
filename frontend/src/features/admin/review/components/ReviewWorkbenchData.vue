<template>
  <div class="page-full">
    <div class="asset-picker">
      <button v-for="d in stagingDocs" :key="'s' + d.key" class="chip"
              :class="{ on: currentDataStaging?.key === d.key }"
              @click="emit('pick-staging', d)">{{ d.title }}{{ $t('adminReview.side.stagingTag') }}</button>
      <button v-for="a in assets" :key="a.kind + a.id" class="chip"
              :class="{ on: dataAsset?.kind === a.kind && dataAsset?.id === a.id }"
              @click="emit('pick-asset', a)">{{ a.title }}</button>
      <span v-if="!assets.length && !stagingDocs.length" class="muted">{{ $t('adminReview.data.empty') }}</span>
    </div>
    <ProgramDataView :asset="dataAsset" :staging-doc="currentDataStaging" />
  </div>
</template>

<script setup lang="ts">
// ④ 程序数据视图：资产/预备文件的横向选择 + 切块形态展示。
import ProgramDataView from '@/features/admin/review/components/ProgramDataView.vue'
import type { AssetRow, StagingDocMeta } from '@/features/admin/review/api'

defineProps<{
  stagingDocs: StagingDocMeta[]
  assets: AssetRow[]
  /** 当前展示的预备文件（选择由父级持有） */
  currentDataStaging: StagingDocMeta | null
  dataAsset: AssetRow | null
}>()
const emit = defineEmits<{
  (e: 'pick-staging', doc: StagingDocMeta | null): void
  (e: 'pick-asset', asset: AssetRow | null): void
}>()
</script>

<style scoped>
.page-full { flex: 1; min-height: 0; overflow-y: auto; padding: 12px 20px 20px; }
.asset-picker { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px; }
.asset-picker .chip.on { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent-ink); font-weight: 500; }
.muted { font-size: 12px; color: var(--text-faint); }
.chip { font-size: 11px; padding: 1px 8px; border-radius: 5px; border: 1px solid var(--border-strong); color: var(--text-muted); background: var(--surface); cursor: pointer; }

/* ── 审核台滚动条：沿用面板调色，不用浏览器默认灰 ── */
.page-full::-webkit-scrollbar { width: 8px; }
.page-full::-webkit-scrollbar-track { background: transparent; }
.page-full::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 4px; }
.page-full::-webkit-scrollbar-thumb:hover { background: var(--accent-border); }
</style>
