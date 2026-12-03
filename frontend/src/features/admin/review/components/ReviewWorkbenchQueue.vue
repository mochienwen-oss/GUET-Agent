<template>
  <section class="queue">
    <!-- 内容类型过滤：表格 / 文本 / 图片（取代旧的来源分段） -->
    <div class="type-filter">
      <button class="chip" :class="{ on: !contentType }" @click="contentType = ''">{{ $t('adminReview.filter.all') }} {{ typeTotal }}</button>
      <button
        v-for="t in CONTENT_TYPES"
        :key="t"
        class="chip"
        :class="{ on: contentType === t }"
        :disabled="!typeCounts[t]"
        @click="contentType = contentType === t ? '' : t"
      >{{ $t('adminReview.contentType.' + t) }} {{ typeCounts[t] }}</button>
    </div>

    <!-- 预备区文件：块级裁决 -->
    <div v-if="selected?.kind === 'staging' && activeStaging" class="staging-wrap">
      <div class="staging-head">
        <span class="sh-file" :title="activeStaging.source_filename">{{ activeStaging.source_filename || activeStaging.title }}</span>
        <button class="chip chip-danger" @click="onRemoveStaging">{{ $t('adminReview.side.removeFile') }}</button>
      </div>
      <StagingReview
        :key="activeStaging.key"
        :doc="activeStaging"
        :content-type="contentType"
        @decided="emit('staging-decided')"
        @focus="emit('focus', $event)"
        @scroll="emit('scroll', $event)"
      />
    </div>

    <!-- 已入库文档：信号队列（卡片 / 分组） -->
    <template v-else-if="selected">
      <div class="qhead">
        <h2>{{ $t('adminReview.queue.pendingCount', { n: filteredItems.length }) }}</h2>
        <span v-if="sessionReviewed" class="session-progress">{{ $t('adminReview.queue.sessionReviewedLabel') }} <b class="num">{{ sessionReviewed }}</b></span>
        <div class="qtools">
          <div class="viewseg" role="tablist" :aria-label="$t('adminReview.a11y.reviewView')">
            <button :class="{ on: viewMode === 'cards' }" :title="$t('adminReview.view.cardsTitle')" @click="viewMode = 'cards'">{{ $t('adminReview.view.cards') }}</button>
            <button :class="{ on: viewMode === 'groups' }" :title="$t('adminReview.view.groupsTitle')" @click="viewMode = 'groups'">{{ $t('adminReview.view.groups') }}</button>
          </div>
        </div>
      </div>
      <div class="kind-filter">
        <button class="chip" :class="{ on: !filterKind }" @click="filterKind = ''">{{ $t('adminReview.filter.allKinds') }}</button>
        <button
          v-for="k in presentKinds"
          :key="k"
          class="chip"
          :class="{ on: filterKind === k }"
          @click="filterKind = filterKind === k ? '' : k"
        >{{ kindLabel(k) }}</button>
      </div>

      <div v-if="viewMode === 'cards'" class="cards" :class="'sev-' + (currentItem?.severity ?? 'mid')">
        <p v-if="loading" class="empty">{{ $t('common.action.loading') }}</p>
        <p v-else-if="!filteredItems.length" class="empty">{{ $t('adminReview.queue.empty') }}</p>

        <Transition v-else name="cardfade" mode="out-in">
          <ReviewCardTable
            v-if="scope === 'plan' && currentItem"
            ref="tableCard"
            :key="currentItem.pk"
            :item="currentItem"
            @decide="onCardDecide"
          />
          <ReviewCardText
            v-else-if="currentItem"
            :key="currentItem.chunk_sha256"
            :item="currentItem"
            :text="currentItem.chunk_text"
            @decide="onCardDecide"
          />
        </Transition>
      </div>
      <div v-else class="cards groups">
        <p v-if="loading" class="empty">{{ $t('common.action.loading') }}</p>
        <GroupQueue v-else :items="filteredItems" @decide-batch="onBatch" @inspect="emit('inspect', $event)" />
      </div>

      <div v-if="viewMode === 'cards' && upNext.length" class="upnext">
        <div class="uhead">{{ $t('adminReview.queue.remaining') }} <span class="chip">{{ $t('adminReview.queue.items', { n: upNext.length }) }}</span></div>
        <button v-for="(it, i) in upNext.slice(0, 4)" :key="i" class="urow" @click="emit('navigate', idx + 1 + i)">
          <span class="kind" :class="{ mid: it.severity === 'mid' }">{{ kindLabel(it.kind) }}</span>
          <span class="uq">{{ it.human_reason.slice(0, 42) }}…</span>
          <kbd>k</kbd>
        </button>
      </div>
    </template>
    <p v-else class="empty">{{ $t('adminReview.queue.selectPrompt') }}</p>

    <ReviewWorkbenchKbdBar
      v-if="selected && selected.kind !== 'staging'"
      :scope="scope"
      @height="emit('height', $event)"
    />

    <!-- 后悔窗：乐观移除后 5 秒内可撤销，超时才真正落库 -->
    <ReviewWorkbenchUndoToast
      :visible="!!latestPending"
      :label="latestPending?.label ?? ''"
      :count="latestPending?.items.length ?? 0"
      :more="pendingCount"
      :pct="pendingPct"
      @undo="emit('undo')"
    />
  </section>
</template>

<script setup lang="ts">
// 中栏裁决区：内容类型/kind 过滤、预备区块队列、卡片与分组两种视图、下一批预告，
// 以及固定键盘底栏与后悔窗 toast。状态与请求仍全部留在父组件，这里只做展示与动作上报。
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import ReviewCardTable from '@/features/admin/review/components/ReviewCardTable.vue'
import ReviewCardText from '@/features/admin/review/components/ReviewCardText.vue'
import GroupQueue from '@/features/admin/review/components/GroupQueue.vue'
import StagingReview from '@/features/admin/review/components/StagingReview.vue'
import ReviewWorkbenchKbdBar from '@/features/admin/review/components/ReviewWorkbenchKbdBar.vue'
import ReviewWorkbenchUndoToast from '@/features/admin/review/components/ReviewWorkbenchUndoToast.vue'
import type { DecidePayload } from '@/features/admin/review/composables/useReviewUndo'
import type {
  ContentType, QueueItem, ReviewAction, ReviewScope, StagingDocMeta,
} from '@/features/admin/review/api'

/** 与父组件共享的选择模型 */
type Selection = { kind: 'staging'; key: string } | { kind: 'plan' | 'corpus'; id: number }

const props = defineProps<{
  /** 当前选中的文件（决定渲染哪一支） */
  selected: Selection | null
  /** 选中的预备文件实体（staging 分支用） */
  activeStaging: StagingDocMeta | null
  scope: ReviewScope
  loading: boolean
  /** 本次会话已裁决条数 */
  sessionReviewed: number
  /** 全部队列项（派生 kind 过滤选项） */
  items: QueueItem[]
  /** kind 过滤后的队列 */
  kindFiltered: QueueItem[]
  /** 再按内容类型过滤后的队列 */
  filteredItems: QueueItem[]
  currentItem: QueueItem | undefined
  upNext: QueueItem[]
  idx: number
  /** kind → 本地化标签 */
  kindLabel: (kind: string) => string
  /** 最近一批待落库裁决（后悔窗展示） */
  latestPending: { label: string; items: QueueItem[] } | null
  /** 除最近一批外还排队的批数 */
  pendingCount: number
  /** 倒计时剩余百分比 */
  pendingPct: number
}>()

const emit = defineEmits<{
  (e: 'decide', action: ReviewAction, payload: DecidePayload): void
  (e: 'batch', action: ReviewAction, targets: QueueItem[], reason: string): void
  (e: 'inspect', item: QueueItem): void
  (e: 'navigate', i: number): void
  (e: 'staging-decided'): void
  (e: 'focus', block: unknown): void
  (e: 'scroll', fraction: number): void
  (e: 'remove-staging', doc: StagingDocMeta): void
  (e: 'height', h: number): void
  (e: 'undo'): void
}>()

/** 内容类型过滤 / kind 过滤 / 视图切换都与父级双向同步 */
const contentType = defineModel<'' | ContentType>('contentType', { required: true })
const filterKind = defineModel<string>('filterKind', { required: true })
const viewMode = defineModel<'cards' | 'groups'>('viewMode', { required: true })

const { t } = useI18n()

const CONTENT_TYPES: ContentType[] = ['table', 'text', 'image']
const tableCard = ref<InstanceType<typeof ReviewCardTable> | null>(null)

const presentKinds = computed(() => [...new Set(props.items.map((it) => it.kind))])
/** 内容类型计数：预备区取服务端 by_type；队列按项统计 */
const typeCounts = computed<Record<ContentType, number>>(() => {
  if (props.selected?.kind === 'staging') {
    return props.activeStaging?.by_type ?? { table: 0, text: 0, image: 0 }
  }
  const counts: Record<ContentType, number> = { table: 0, text: 0, image: 0 }
  for (const it of props.kindFiltered) counts[it.content_type ?? 'text'] += 1
  return counts
})
const typeTotal = computed(() =>
  props.selected?.kind === 'staging'
    ? (props.activeStaging?.pending ?? 0)
    : props.kindFiltered.length)

function onRemoveStaging() {
  if (props.activeStaging) emit('remove-staging', props.activeStaging)
}
function onCardDecide(action: ReviewAction, payload: DecidePayload) {
  emit('decide', action, payload)
}
function onBatch(action: ReviewAction, targets: QueueItem[], reason: string) {
  emit('batch', action, targets, reason)
}

/** 键盘 2/e：翻开卡片的纠正表单 */
function toggleCorrect() {
  tableCard.value?.toggleCorrect()
}
/** 键盘 Enter：提交纠正（空值校验与原实现一致） */
function submitCorrect() {
  const card = tableCard.value
  if (!card || !card.correctOpen) return
  if (!card.newValue && card.newValue !== '0') {
    window.alert(t('adminReview.error.correctNeedsValue'))
    return
  }
  emit('decide', 'correct', {
    field: card.currentField,
    value: card.newValue,
    reason: card.reason,
    byContentHash: card.batch,
  })
}

defineExpose({ toggleCorrect, submitCorrect })
</script>

<style scoped>
.queue { display: flex; flex-direction: column; min-width: 0; border-right: 1px solid var(--border); }
.chip-danger { color: var(--seal); border-color: var(--seal); background: var(--surface); cursor: pointer; }
.chip-danger:hover { background: var(--seal-soft); }

.type-filter { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; padding: 10px 16px 6px; }
.type-filter .chip:disabled { opacity: 0.45; cursor: default; }
.qhead { display: flex; align-items: center; gap: 10px; padding: 4px 16px 6px; }
.qhead h2 { font-size: 15px; font-weight: 600; }
.session-progress { font-size: 11.5px; color: var(--success); background: color-mix(in srgb, var(--success) 10%, transparent); border-radius: 5px; padding: 1px 8px; }
.session-progress b { font-size: 12.5px; }
.qtools { margin-left: auto; display: flex; align-items: center; gap: 6px; }
.viewseg { display: flex; background: var(--surface-2); border: 1px solid var(--border); border-radius: 7px; padding: 2px; }
.viewseg button { height: 24px; padding: 0 11px; border-radius: 5px; font-size: 11.5px; color: var(--text-muted); font-family: var(--font); }
.viewseg button.on { background: var(--brand-navy); color: var(--text-on-accent); font-weight: 600; box-shadow: var(--shadow-md); }
.kind-filter { display: flex; gap: 4px; flex-wrap: wrap; padding: 0 16px 8px; }
.chip { font-size: 11px; padding: 1px 8px; border-radius: 5px; border: 1px solid var(--border-strong); color: var(--text-muted); background: var(--surface); cursor: pointer; }
.chip.on { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent-ink); font-weight: 500; }

.staging-wrap { flex: 1; min-height: 0; overflow-y: auto; padding: 2px 16px 12px; display: flex; flex-direction: column; gap: 10px; }
.staging-head { display: flex; align-items: center; gap: 8px; }
.sh-file { flex: 1; min-width: 0; font-size: 11.5px; color: var(--text-faint); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.cards { flex: 1; overflow-y: auto; padding: 2px 16px 8px; }
.cards.groups { padding-top: 2px; }
.cards :deep(.card.current) { border-left: 3px solid var(--data-fill); }
.cards.sev-high :deep(.card.current) { border-left-color: var(--seal); }
.empty { font-size: 13px; color: var(--text-faint); padding: 32px 16px; text-align: center; }

/* 卡片切换：轻位移淡入，配合 out-in 避免两张卡叠影 */
.cardfade-enter-active, .cardfade-leave-active { transition: opacity var(--fast) var(--ease), transform var(--fast) var(--ease); }
.cardfade-enter-from { opacity: 0; transform: translateY(8px); }
.cardfade-leave-to { opacity: 0; transform: translateY(-6px); }
@media (prefers-reduced-motion: reduce) {
  .cardfade-enter-active, .cardfade-leave-active { transition: none; }
}

.upnext { margin: 0 16px 8px; border: 1px solid var(--border); border-radius: 12px; background: var(--surface); overflow: hidden; }
.uhead { padding: 8px 14px 6px; font-size: 12px; font-weight: 600; color: var(--text-muted); border-bottom: 1px solid var(--border); display: flex; align-items: center; }
.uhead .chip { margin-left: auto; }
.urow { width: 100%; display: flex; align-items: center; gap: 8px; padding: 6px 14px; font-size: 12.5px; color: var(--text-muted); border-bottom: 1px dashed var(--border); }
.urow:last-child { border-bottom: none; }
.urow:hover { background: var(--surface-2); color: var(--text); }
.urow .kind { flex-shrink: 0; font-size: 11px; font-weight: 600; color: var(--seal); background: var(--seal-soft); border-radius: 5px; padding: 1px 8px; }
.urow .kind.mid { color: var(--data); background: var(--data-soft); }
.urow .uq { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: left; }
kbd { display: inline-block; min-width: 20px; text-align: center; padding: 0 5px; font: 600 11px/20px var(--font); font-variant-numeric: tabular-nums; color: var(--text-muted); background: var(--surface); border: 1px solid var(--border-strong); border-bottom-width: 2px; border-radius: 5px; }

/* ── 审核台滚动条：沿用面板调色，不用浏览器默认灰 ── */
.cards::-webkit-scrollbar, .staging-wrap::-webkit-scrollbar { width: 8px; }
.cards::-webkit-scrollbar-track, .staging-wrap::-webkit-scrollbar-track { background: transparent; }
.cards::-webkit-scrollbar-thumb, .staging-wrap::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 4px; }
.cards::-webkit-scrollbar-thumb:hover, .staging-wrap::-webkit-scrollbar-thumb:hover { background: var(--accent-border); }
</style>
