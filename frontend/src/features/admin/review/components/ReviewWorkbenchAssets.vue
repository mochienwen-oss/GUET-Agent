<template>
  <aside class="plans">
    <label class="search floating-field">
      <Icon name="search" :size="14" />
      <input v-model="keyword" class="floating-field__control" placeholder=" " />
      <span class="floating-field__label">{{ $t('adminReview.side.searchPlaceholder') }}</span>
    </label>

    <div class="file-group">
      <div class="fg-head">{{ $t('adminReview.side.staging') }} <span class="chip">{{ stagingDocs.length }}</span></div>
      <button
        v-for="d in filteredStaging"
        :key="d.key"
        class="plan-row"
        :class="{ active: selected?.kind === 'staging' && selected.key === d.key }"
        @click="emit('select', { kind: 'staging', key: d.key })"
      >
        <span class="pname">{{ d.title }}</span>
        <span class="mini-types">
          <span v-if="d.by_type.table" class="mt table">{{ $t('adminReview.side.badge.table') }} {{ d.by_type.table }}</span>
          <span v-if="d.by_type.text" class="mt text">{{ $t('adminReview.side.badge.text') }} {{ d.by_type.text }}</span>
          <span v-if="d.by_type.image" class="mt image">{{ $t('adminReview.side.badge.image') }} {{ d.by_type.image }}</span>
        </span>
        <span class="cnt" :class="{ zero: !d.pending }">{{ d.pending }}</span>
        <span class="status-chip" :class="d.ingested ? 'ok' : 'warn'">{{ d.ingested ? $t('adminReview.status.ingested') : $t('adminReview.status.staging') }}</span>
      </button>
      <p v-if="!filteredStaging.length" class="fg-empty">{{ $t('adminReview.side.emptyStaging') }}</p>
    </div>

    <div class="file-group">
      <div class="fg-head">{{ $t('adminReview.side.ingested') }} <span class="chip">{{ assets.length }}</span></div>
      <button
        v-for="a in filteredAssets"
        :key="a.kind + a.id"
        class="plan-row"
        :class="{ active: selected?.kind === a.kind && selected.id === a.id }"
        @click="emit('select', { kind: a.kind, id: a.id })"
      >
        <span class="pname">{{ a.title }}</span>
        <span class="cnt" :class="{ zero: !a.pending }">{{ a.pending }}</span>
      </button>
      <p v-if="!filteredAssets.length" class="fg-empty">{{ $t('adminReview.side.emptyIngested') }}</p>
    </div>

    <div class="legend">
      {{ $t('adminReview.side.legend1') }}<br />
      {{ $t('adminReview.side.legend2') }}
    </div>
  </aside>
</template>

<script setup lang="ts">
// 左栏：资产 / 队列文件清单（关键词过滤只影响本栏展示，不改队列数据）。
import { computed } from 'vue'
import Icon from '@/components/common/Icon.vue'
import type { AssetRow, StagingDocMeta } from '@/features/admin/review/api'

export type Selection = { kind: 'staging'; key: string } | { kind: 'plan' | 'corpus'; id: number }

const props = defineProps<{
  stagingDocs: StagingDocMeta[]
  assets: AssetRow[]
  selected: Selection | null
}>()
/** 关键词与父级双向同步：输入框内容即父级 keyword */
const keyword = defineModel<string>('keyword', { required: true })
const emit = defineEmits<{ (e: 'select', sel: Selection): void }>()

const filteredStaging = computed(() => {
  const kw = keyword.value.trim()
  return kw ? props.stagingDocs.filter((d) => d.title.includes(kw)) : props.stagingDocs
})
const filteredAssets = computed(() => {
  const kw = keyword.value.trim()
  return kw ? props.assets.filter((a) => a.title.includes(kw)) : props.assets
})
</script>

<style scoped>
/* 栏宽会随视口收缩（clamp）：内容一律换行/省略，不冒横向滚动条。 */
.plans { border-right: 1px solid var(--border); overflow-y: auto; overflow-x: hidden; padding: 12px 10px; }
.search.floating-field { display: flex; align-items: center; gap: 8px; height: 34px; padding: 0 12px; background: var(--surface); border: 1px solid var(--border-strong); border-radius: 8px; margin-bottom: 10px; color: var(--text-faint); --floating-inset: 34px; --floating-font: 13px; }
.search:focus-within { border-color: var(--accent); }
/* 输入框默认 min-width:auto，会按 size 属性撑到 ~180px，把整栏顶出横向溢出；必须归零。 */
.search input { border: none; outline: none; background: transparent; font-size: 13px; flex: 1; min-width: 0; color: var(--text); font-family: var(--font); }
.file-group { margin-bottom: 12px; }
.fg-head { display: flex; align-items: center; gap: 6px; font-size: 11px; font-weight: 700; letter-spacing: 0.05em; color: var(--text-faint); padding: 4px 10px 6px; }
.fg-empty { font-size: 11.5px; color: var(--text-faint); padding: 4px 10px 8px; }
.chip { font-size: 11px; padding: 1px 8px; border-radius: 5px; border: 1px solid var(--border-strong); color: var(--text-muted); background: var(--surface); cursor: pointer; }
.plan-row { width: 100%; display: flex; align-items: center; flex-wrap: wrap; row-gap: 4px; gap: 7px; padding: 7px 10px; border-radius: 8px; font-size: 12.5px; color: var(--text-muted); text-align: left; border: 1px solid transparent; }
.plan-row:hover { background: var(--surface-2); color: var(--text); }
.plan-row.active { background: var(--surface); color: var(--text); font-weight: 500; box-shadow: var(--shadow-md); border-color: var(--border); }
.pname { flex: 1 1 100%; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: left; }
.mini-types { display: inline-flex; gap: 3px; flex-shrink: 0; }
.mt { font-size: 9.5px; font-weight: 600; border-radius: 4px; padding: 0 4px; line-height: 15px; }
.mt.table { color: var(--accent-ink); background: var(--accent-soft); }
.mt.text { color: var(--text-faint); background: var(--surface-2); }
.mt.image { color: var(--data); background: var(--data-soft); }
.cnt { font-size: 11px; font-variant-numeric: tabular-nums; color: var(--data); background: var(--data-soft); border-radius: 5px; padding: 0 6px; line-height: 18px; flex-shrink: 0; }
.cnt.zero { color: var(--text-faint); background: var(--surface-2); }
.status-chip { font-size: 9.5px; border-radius: 4px; padding: 0 5px; line-height: 16px; flex-shrink: 0; }
.status-chip.warn { color: var(--data); background: var(--data-soft); }
.status-chip.ok { color: var(--text-faint); background: var(--surface-2); }
.legend { margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--border-strong); font-size: 11px; color: var(--text-faint); line-height: 1.9; }

/* ── 清单滚动条：沿用面板调色，不用浏览器默认灰 ── */
.plans::-webkit-scrollbar { width: 8px; }
.plans::-webkit-scrollbar-track { background: transparent; }
.plans::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 4px; }
.plans::-webkit-scrollbar-thumb:hover { background: var(--accent-border); }
</style>
