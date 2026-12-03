<template>
  <div class="wb" :style="`--kbd-h:${kbdBarH}px`">
    <ReviewWorkbenchSteps
      :tab="tab"
      :staging-docs="stagingDocs"
      :assets="assets"
      :data-asset="dataAsset"
      @update:tab="tab = $event"
    />

    <div class="page-body">
      <!-- ① 上传解析（全宽） -->
      <div v-if="tab === 'upload'" class="page-full">
        <UploadFlow @ready="onStagingReady" @changed="loadOverview" />
        <p class="tab-hint">{{ $t('adminReview.upload.hint') }}</p>
      </div>

      <!-- ② 数据审核（三栏：文件清单 | 裁决区 | 源文件/文件信息） -->
      <div v-else-if="tab === 'audit'" class="audit-grid">
        <ReviewWorkbenchAssets
          v-model:keyword="keyword"
          :staging-docs="stagingDocs"
          :assets="assets"
          :selected="selected"
          @select="selectEntry"
        />

        <ReviewWorkbenchQueue
          ref="queueRef"
          v-model:content-type="contentType"
          v-model:filter-kind="filterKind"
          v-model:view-mode="viewMode"
          :selected="selected"
          :active-staging="activeStaging"
          :scope="scope"
          :loading="loading"
          :session-reviewed="sessionReviewed"
          :items="items"
          :kind-filtered="kindFiltered"
          :filtered-items="filteredItems"
          :current-item="currentItem"
          :up-next="upNext"
          :idx="idx"
          :kind-label="kindLabelText"
          :latest-pending="latestPending"
          :pending-count="pendings.length - 1"
          :pending-pct="pendingPct"
          @decide="onDecide"
          @batch="onBatch"
          @inspect="onInspect"
          @navigate="goto"
          @staging-decided="onStagingDecided"
          @focus="onFocusBlock"
          @scroll="queueFraction = $event"
          @remove-staging="removeStaging"
          @height="kbdBarH = $event"
          @undo="undoLast"
        />

        <!-- 右栏：预备文件原文对照 / 已入库源文件对照 -->
        <StagingSource
          v-if="selected?.kind === 'staging' && activeStaging"
          :doc="activeStaging"
          :block="focusedBlock"
          :scroll-fraction="queueFraction"
        />
        <SourcePanel
          v-else
          :scope="scope"
          :source-title="sourceTitle"
          :md-content="sourceContent"
          :md-offset="sourceOffset"
          :highlight="sourceHighlights"
          :plan-id="selected?.kind === 'plan' ? selected.id : undefined"
          :anchor-code="String(currentItem?.extracted?.course_code ?? '')"
          :report="corpusReport"
        />
      </div>

      <!-- ③ 确认入库（全宽） -->
      <ReviewWorkbenchIngest v-else-if="tab === 'ingest'" :staging-docs="stagingDocs" @confirm="confirmIngest" />

      <!-- ④ 程序数据视图（全宽 + 资产选择） -->
      <ReviewWorkbenchData
        v-else-if="tab === 'data'"
        :staging-docs="stagingDocs"
        :assets="assets"
        :current-data-staging="currentDataStaging"
        :data-asset="dataAsset"
        @pick-staging="onPickStaging"
        @pick-asset="onPickAsset"
      />

      <!-- ⑤ 处理进度（全宽） -->
      <div v-else-if="tab === 'progress'" class="page-full">
        <ProgressView :assets="assets" :staging-docs="stagingDocs" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onDeactivated, onMounted, onUnmounted, ref, watch } from 'vue'
import SourcePanel from '@/features/admin/review/components/SourcePanel.vue'
import StagingSource from '@/features/admin/review/components/StagingSource.vue'
import UploadFlow from '@/features/admin/review/components/UploadFlow.vue'
import ProgressView from '@/features/admin/review/components/ProgressView.vue'
import ReviewWorkbenchSteps from '@/features/admin/review/components/ReviewWorkbenchSteps.vue'
import ReviewWorkbenchAssets from '@/features/admin/review/components/ReviewWorkbenchAssets.vue'
import ReviewWorkbenchQueue from '@/features/admin/review/components/ReviewWorkbenchQueue.vue'
import ReviewWorkbenchIngest from '@/features/admin/review/components/ReviewWorkbenchIngest.vue'
import ReviewWorkbenchData from '@/features/admin/review/components/ReviewWorkbenchData.vue'
import type { Block as StagingBlock } from '@/features/admin/review/components/StagingReview.vue'
import { useReviewUndo, type DecidePayload } from '@/features/admin/review/composables/useReviewUndo'
import { useReviewPrefs } from '@/features/admin/review/composables/useReviewPrefs'
import { useReviewStaging } from '@/features/admin/review/composables/useReviewStaging'
import {
  decide as apiDecide,
  fetchAssets,
  fetchCorpusReport,
  fetchPlanSource,
  fetchQueue,
  type AssetRow,
  type ContentType,
  type CorpusReport,
  type QueueItem,
  type ReviewAction,
  type ReviewScope,
  type StagingDocMeta,
} from '@/features/admin/review/api'
import { useUploadQueue } from '@/features/admin/review/store/uploadQueue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{ initialPlanId?: number | null }>()
const { t, te } = useI18n()
const uploadQueue = useUploadQueue()

/** 信号 kind → 本地化标签（缺失时回退原始 kind） */
const kindLabelText = (kind: string) => {
  const key = `adminReview.kind.${kind.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase())}`
  return te(key) ? t(key) : kind
}
type WorkbenchTab = 'upload' | 'audit' | 'ingest' | 'data' | 'progress'
const tab = ref<WorkbenchTab>('upload')

// —— 选择模型：一份文件（预备区或已入库）驱动整个裁决区 ——
type Selection = { kind: 'staging'; key: string } | { kind: 'plan' | 'corpus'; id: number }
const selected = ref<Selection | null>(null)
/** 后端裁决接口的 scope 由选择派生：预备区块按 corpus 裁决 */
const scope = computed<ReviewScope>(() => selected.value?.kind === 'plan' ? 'plan' : 'corpus')

/** 预备区当前聚焦的块：右栏原文对照跟着它定位 */
const focusedBlock = ref<StagingBlock | null>(null)
/** 块队列滚动比例 → 同步给右栏 PDF 原页跟随滚动 */
const queueFraction = ref(0)
/** ④ 程序数据视图的选中资产（本页签内独立选择） */
const dataAsset = ref<AssetRow | null>(null)
/** ④ 也可查看预备区文件：审核中即可看程序切块形态，默认跟随当前审核文件 */
const dataStaging = ref<StagingDocMeta | null>(null)
const currentDataStaging = computed(() => dataStaging.value ?? (dataAsset.value ? null : activeStaging.value))

const assets = ref<AssetRow[]>([])
const keyword = ref('')
const items = ref<QueueItem[]>([])
const idx = ref(0)
const filterKind = ref('')
const contentType = ref<'' | ContentType>('')
const loading = ref(false)

// 预备区文件清单与入库请求（登记 / 移除 / 块级裁决刷新 / 确认入库）
const {
  stagingDocs, activeStaging, loadStaging, onStagingReady, removeStaging, onStagingDecided, confirmIngest,
} = useReviewStaging({ selected, contentType, goAudit: () => { tab.value = 'audit' }, reloadOverview: loadOverview })

const sourceContent = ref('')
const sourceOffset = ref(0)
const sourceTitle = ref('')
const corpusReport = ref<CorpusReport | null>(null)

/** 中栏子件的公开能力：卡片纠正表单的开合与提交（键盘动线用） */
const queueRef = ref<InstanceType<typeof ReviewWorkbenchQueue> | null>(null)
/** 固定底栏实际高度（窄屏会换行变高）：由子件量出上报，toast 与内容让位都跟着它走 */
const kbdBarH = ref(38)

// —— 效率层：视图/会话进度 + 乐观裁决后悔窗 ——
const viewMode = ref<'cards' | 'groups'>('cards')
const sessionReviewed = ref(0)

/** ④ 资产 / 预备文件互斥选择（④ 页签内独立于审核页签的选择） */
function onPickStaging(d: StagingDocMeta | null) { dataStaging.value = d; dataAsset.value = null }
function onPickAsset(a: AssetRow | null) { dataAsset.value = a; dataStaging.value = null }
/** 中栏上报的聚焦块（类型由 StagingReview 定义，此处只做收窄） */
function onFocusBlock(block: unknown) { focusedBlock.value = block as StagingBlock | null }

const currentItem = computed<QueueItem | undefined>(() => filteredItems.value[idx.value])
const upNext = computed(() => filteredItems.value.slice(idx.value + 1))
/** 卡片问题描述里的「」片段 → 源文双向高亮 */
const sourceHighlights = computed(() =>
  [...(currentItem.value?.human_reason ?? '').matchAll(/[「『]([^」』]+)[」』]/g)].map((m) => m[1]))

const kindFiltered = computed(() =>
  filterKind.value ? items.value.filter((it) => it.kind === filterKind.value) : items.value)
const filteredItems = computed(() =>
  contentType.value ? kindFiltered.value.filter((it) => (it.content_type ?? 'text') === contentType.value) : kindFiltered.value)

// 乐观移除 + 5 秒后悔窗（撤销/落库时机都在 composable 内）
const { pendings, latestPending, pendingPct, scheduleCommit, undoLast, flushPendings, itemKey } = useReviewUndo({
  items,
  idx,
  filteredLen: () => filteredItems.value.length,
  scope,
  sessionReviewed,
  reload: () => { void loadOverview() },
})

// 会话偏好持久化：上次审到哪、用什么视图/过滤，进来即恢复
const { loadPrefs } = useReviewPrefs({ selected, filterKind, viewMode, contentType })

async function loadOverview() {
  const { assets: rows } = await fetchAssets()
  assets.value = rows
}

async function loadQueue() {
  loading.value = true
  try {
    const sel = selected.value
    if (sel?.kind === 'plan') {
      const { items: rows } = await fetchQueue({ scope: 'plan', plan_id: sel.id, limit: 200 })
      items.value = rows
    } else if (sel?.kind === 'corpus') {
      const { items: rows } = await fetchQueue({ scope: 'corpus', document_id: sel.id, limit: 200 })
      items.value = rows
    } else {
      items.value = []
    }
    idx.value = 0
  } finally {
    loading.value = false
  }
}

async function loadContext() {
  const sel = selected.value
  if (sel?.kind === 'plan') {
    const anchor = String(currentItem.value?.extracted?.course_code ?? currentItem.value?.anchor?.row_id ?? '')
    const src = await fetchPlanSource(sel.id, anchor)
    sourceContent.value = src.content
    sourceOffset.value = src.offset
    sourceTitle.value = src.title
  } else if (sel?.kind === 'corpus') {
    corpusReport.value = await fetchCorpusReport(sel.id)
    sourceTitle.value = assets.value.find((r) => r.kind === 'corpus' && r.id === sel.id)?.title ?? ''
  }
}

function selectEntry(sel: Selection) {
  const cur = selected.value
  const same = !!cur && (
    (cur.kind === 'staging' && sel.kind === 'staging' && cur.key === sel.key)
    || (cur.kind !== 'staging' && sel.kind !== 'staging' && cur.kind === sel.kind && cur.id === sel.id)
  )
  if (same) return
  selected.value = sel
  contentType.value = ''
  filterKind.value = ''
  items.value = []
  corpusReport.value = null
  focusedBlock.value = null
  if (sel.kind !== 'staging') void loadQueue().then(loadContext)
}

function onBatch(action: ReviewAction, targets: QueueItem[], reason: string) {
  const label = `${action === 'verify' ? t('adminReview.group.verifyAll') : t('adminReview.group.rejectAll')} · ${kindLabelText(targets[0].kind)}`
  scheduleCommit(action, targets, { reason }, label)
}
function onInspect(item: QueueItem) {
  viewMode.value = 'cards'
  const at = filteredItems.value.findIndex((it) => itemKey(it) === itemKey(item))
  if (at >= 0) idx.value = at
}

async function onDecide(action: ReviewAction, payload: DecidePayload) {
  const item = currentItem.value
  if (!item) return
  // 确认/剔除走乐观移除 + 后悔窗；纠正是人工键入的明确动作，立即落库。
  if (action === 'verify' || action === 'reject') {
    scheduleCommit(action, [item], payload,
      `${action === 'verify' ? t('adminReview.toast.confirmed') : t('adminReview.toast.rejected')} · ${kindLabelText(item.kind)}`)
    return
  }
  try {
    await apiDecide({
      scope: scope.value,
      action,
      items: [item],
      field: payload.field,
      value: payload.value,
      reason: payload.reason,
      by_content_hash: payload.byContentHash,
    })
  } catch (e) {
    window.alert(e instanceof Error ? e.message : t('adminReview.error.decide'))
    return
  }
  items.value = items.value.filter((it) => it !== item)
  goto(idx.value)
  sessionReviewed.value += 1
  loadOverview()
}

// —— 键盘动线（输入框聚焦时不劫持；预备区块裁决有自己的按钮）
function onKey(e: KeyboardEvent) {
  if (tab.value !== 'audit') return
  const tag = (document.activeElement?.tagName ?? '').toLowerCase()
  if (tag === 'input' || tag === 'textarea' || tag === 'select') return
  if (!selected.value || selected.value.kind === 'staging') return
  if (e.key === 'j') goto(idx.value - 1)
  else if (e.key === 'k') goto(idx.value + 1)
  else if (e.key === '1') onDecide('verify', {})
  else if (e.key === '3') onDecide('reject', { reason: '' })
  else if (e.key === '2' || e.key === 'e') queueRef.value?.toggleCorrect()
  else if (e.key === 'Enter') queueRef.value?.submitCorrect()
  else if (e.key === 'u') undoLast()
  else if (e.key === 'v') viewMode.value = viewMode.value === 'cards' ? 'groups' : 'cards'
  else return
  e.preventDefault()
}

function goto(i: number) {
  idx.value = Math.max(0, Math.min(i, filteredItems.value.length - 1))
}

onMounted(async () => {
  loadPrefs()
  await Promise.all([loadStaging(), loadOverview()])
  // 外部跳转（总览/知识库 → 指定方案）优先
  if (props.initialPlanId) {
    tab.value = 'audit'
    selectEntry({ kind: 'plan', id: props.initialPlanId })
    return
  }
  // 偏好里的选择可能已失效：校验后保留，否则自动聚焦待审最多的文件
  const sel = selected.value
  const valid = sel?.kind === 'staging'
    ? stagingDocs.value.some((d) => d.key === sel.key)
    : sel ? assets.value.some((a) => a.kind === sel.kind && a.id === sel.id) : false
  if (!valid) {
    const topStaging = stagingDocs.value.filter((d) => !d.ingested && d.pending > 0)
      .sort((a, b) => b.pending - a.pending)[0]
    const topAsset = assets.value.filter((a) => a.pending > 0).sort((a, b) => b.pending - a.pending)[0]
    if (topStaging) selected.value = { kind: 'staging', key: topStaging.key }
    else if (topAsset) selected.value = { kind: topAsset.kind, id: topAsset.id }
    else selected.value = null
  }
  if (selected.value && selected.value.kind !== 'staging') {
    await loadQueue()
    await loadContext()
  }
})
// keep-alive 缓存期间组件不卸载：键盘动线只在页签可见时生效。
onActivated(() => window.addEventListener('keydown', onKey))
onDeactivated(() => { window.removeEventListener('keydown', onKey); flushPendings() })
onUnmounted(() => { window.removeEventListener('keydown', onKey); flushPendings() })

// 缓存态下从总览/知识库再次跳转进来：响应新的目标方案。
watch(() => props.initialPlanId, id => { if (id) { tab.value = 'audit'; selectEntry({ kind: 'plan', id }) } })

// Admin 层指示条「前往上传解析」：切到上传页签
watch(() => uploadQueue.requestUploadTab, () => { tab.value = 'upload' })

watch(idx, () => {
  if (selected.value?.kind === 'plan') loadContext()
})
</script>

<style scoped>
.wb { flex: 1; min-height: 0; display: flex; flex-direction: column; }

.page-body { flex: 1; min-height: 0; overflow: hidden; display: flex; flex-direction: column; }
.page-full { flex: 1; min-height: 0; overflow-y: auto; padding: 12px 20px 20px; }
/* 三栏宽度：中栏（裁决卡）保底 430px —— 低于这个数卡片标题会被挤成竖条；
   两侧用 clamp 按视口换算，窄屏先压侧栏、再让网格自己横滚，绝不把右栏裁到屏幕外。
   原来写死 252 + 430 + 300 = 982，1440 屏内容区只有 ~866，唯一后果就是溢出+裁切。 */
.audit-grid {
  flex: 1; min-height: 0; display: grid;
  grid-template-columns: clamp(180px, 14vw, 232px) minmax(430px, 1fr) clamp(200px, 16vw, 300px);
  /* 行轨道必须显式收成 1fr：不写的话只有隐式 auto 行，行高按内容算，
     三栏会被撑到 4000+px 变成整块滚动，栏内自己的滚动条永远不出现。 */
  grid-template-rows: minmax(0, 1fr);
  /* 横向不够时网格自己滚；纵向必须 hidden，否则会多出一条竖向滚动条把三栏再挤一遍 */
  overflow-x: auto; overflow-y: hidden;
}
/* 1280 一档（笔记本最常见）：外壳 264 + 后台内栏 236 吃掉 500，内容区只剩 ~706。
   这里把两侧收到 150~200、中栏保底 340，三栏正好塞满；更窄（<1200）才交给网格自己横滚。 */
@media (max-width: 1439px) {
  .audit-grid { grid-template-columns: clamp(150px, 13vw, 180px) minmax(340px, 1fr) clamp(160px, 15vw, 200px); }
}
/* 网格项默认 min-height:auto，会被内容顶住；归零后每栏才能各自滚动。 */
.audit-grid > * { min-height: 0; }
.tab-hint { font-size: 12px; color: var(--text-faint); margin-top: 10px; }

/* 固定底栏让位：内容可滚到栏上方，不被遮挡 */
.wb:has(.kbd-bar) { padding-bottom: calc(var(--kbd-h, 38px) + 14px); }

/* ── 审核台滚动条：沿用面板调色，不用浏览器默认灰 ── */
.page-full { scrollbar-gutter: stable; }
.page-full::-webkit-scrollbar { width: 8px; }
.page-full::-webkit-scrollbar-track { background: transparent; }
.page-full::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 4px; }
.page-full::-webkit-scrollbar-thumb:hover { background: var(--accent-border); }
</style>