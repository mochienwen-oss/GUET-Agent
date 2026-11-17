<template>
  <div class="wb" :style="`--kbd-h:${kbdBarH}px`">
    <nav class="steps">
      <button v-for="st in STEPS" :key="st.key" class="step-btn"
              :class="{ on: tab === st.key }"
              @click="tab = st.key">
        <span class="step-ic">
          <Icon :name="st.icon" :size="26" />
          <span v-if="stepDone(st.key) && tab !== st.key" class="ic-check">✓</span>
          <span v-else-if="stepBadge(st.key)" class="step-badge num">{{ stepBadge(st.key) }}</span>
        </span>
        <span class="step-name">{{ st.label }}</span>
      </button>
    </nav>

    <div class="page-body">
      <!-- ① 上传解析（全宽） -->
      <div v-if="tab === 'upload'" class="page-full">
        <UploadFlow @ready="onStagingReady" @changed="loadOverview" />
        <p class="tab-hint">解析完成的文件登记进预备区（服务端保存，切页不丢）——在「数据审核」按内容类型逐块裁决。</p>
      </div>

      <!-- ② 数据审核（三栏：文件清单 | 裁决区 | 源文件/文件信息） -->
      <div v-else-if="tab === 'audit'" class="audit-grid">
        <aside class="plans">
          <div class="search"><Icon name="search" :size="14" /><input v-model="keyword" placeholder="搜索文件…" /></div>

          <div class="file-group">
            <div class="fg-head">预备区 <span class="chip">{{ stagingDocs.length }}</span></div>
            <button
              v-for="d in filteredStaging"
              :key="d.key"
              class="plan-row"
              :class="{ active: selected?.kind === 'staging' && selected.key === d.key }"
              @click="selectEntry({ kind: 'staging', key: d.key })"
            >
              <span class="pname">{{ d.title }}</span>
              <span class="mini-types">
                <span v-if="d.by_type.table" class="mt table">表 {{ d.by_type.table }}</span>
                <span v-if="d.by_type.text" class="mt text">文 {{ d.by_type.text }}</span>
                <span v-if="d.by_type.image" class="mt image">图 {{ d.by_type.image }}</span>
              </span>
              <span class="cnt" :class="{ zero: !d.pending }">{{ d.pending }}</span>
              <span class="status-chip" :class="d.ingested ? 'ok' : 'warn'">{{ d.ingested ? '已入库' : '预备' }}</span>
            </button>
            <p v-if="!filteredStaging.length" class="fg-empty">暂无预备文件——去「上传解析」添加。</p>
          </div>

          <div class="file-group">
            <div class="fg-head">已入库 <span class="chip">{{ assets.length }}</span></div>
            <button
              v-for="a in filteredAssets"
              :key="a.kind + a.id"
              class="plan-row"
              :class="{ active: selected?.kind === a.kind && selected.id === a.id }"
              @click="selectEntry({ kind: a.kind, id: a.id })"
            >
              <span class="pname">{{ a.title }}</span>
              <span class="cnt" :class="{ zero: !a.pending }">{{ a.pending }}</span>
            </button>
            <p v-if="!filteredAssets.length" class="fg-empty">还没有已入库文档。</p>
          </div>

          <div class="legend">
            徽章 = 待审条数 · 表/文/图 = 待裁块的内容构成<br />
            信号只是提示，裁决权在人
          </div>
        </aside>

        <section class="queue">
          <!-- 内容类型过滤：表格 / 文本 / 图片（取代旧的来源分段） -->
          <div class="type-filter">
            <button class="chip" :class="{ on: !contentType }" @click="contentType = ''">全部 {{ typeTotal }}</button>
            <button
              v-for="t in CONTENT_TYPES"
              :key="t"
              class="chip"
              :class="{ on: contentType === t }"
              :disabled="!typeCounts[t]"
              @click="contentType = contentType === t ? '' : t"
            >{{ CONTENT_TYPE_LABELS[t] }} {{ typeCounts[t] }}</button>
          </div>

          <!-- 预备区文件：块级裁决 -->
          <div v-if="selected?.kind === 'staging' && activeStaging" class="staging-wrap">
            <div class="staging-head">
              <span class="sh-file" :title="activeStaging.source_filename">{{ activeStaging.source_filename || activeStaging.title }}</span>
              <button class="chip chip-danger" @click="removeStaging(activeStaging)">移除文件</button>
            </div>
            <StagingReview
              :key="activeStaging.key"
              :doc="activeStaging"
              :content-type="contentType"
              @decided="onStagingDecided"
              @focus="focusedBlock = $event"
              @scroll="queueFraction = $event"
            />
          </div>

          <!-- 已入库文档：信号队列（卡片 / 分组） -->
          <template v-else-if="selected">
            <div class="qhead">
              <h2>待审 {{ filteredItems.length }} 项</h2>
              <span v-if="sessionReviewed" class="session-progress">本次已审 <b class="num">{{ sessionReviewed }}</b></span>
              <div class="qtools">
                <div class="viewseg" role="tablist" aria-label="审核视图">
                  <button :class="{ on: viewMode === 'cards' }" title="单卡逐张对照" @click="viewMode = 'cards'">卡片</button>
                  <button :class="{ on: viewMode === 'groups' }" title="同类信号分组批量" @click="viewMode = 'groups'">分组</button>
                </div>
              </div>
            </div>
            <div class="kind-filter">
              <button class="chip" :class="{ on: !filterKind }" @click="filterKind = ''">全部信号</button>
              <button
                v-for="k in presentKinds"
                :key="k"
                class="chip"
                :class="{ on: filterKind === k }"
                @click="filterKind = filterKind === k ? '' : k"
              >{{ kindLabel({ scope, kind: k } as QueueItem) }}</button>
            </div>

            <div v-if="viewMode === 'cards'" class="cards" :class="'sev-' + (currentItem?.severity ?? 'mid')">
              <p v-if="loading" class="empty">加载中…</p>
              <p v-else-if="!filteredItems.length" class="empty">该选择下没有待审项 —— 全部处理完毕。</p>

              <Transition v-else name="cardfade" mode="out-in">
                <ReviewCardTable
                  v-if="scope === 'plan' && currentItem"
                  ref="tableCard"
                  :key="currentItem.pk"
                  :item="currentItem"
                  @decide="onDecide"
                />
                <ReviewCardText
                  v-else-if="currentItem"
                  :key="currentItem.chunk_sha256"
                  :item="currentItem"
                  :text="currentItem.chunk_text"
                  @decide="onDecide"
                />
              </Transition>
            </div>
            <div v-else class="cards groups">
              <p v-if="loading" class="empty">加载中…</p>
              <GroupQueue v-else :items="filteredItems" @decide-batch="onBatch" @inspect="onInspect" />
            </div>

            <div v-if="viewMode === 'cards' && upNext.length" class="upnext">
              <div class="uhead">本文档队列剩余 <span class="chip">{{ upNext.length }} 项</span></div>
              <button v-for="(it, i) in upNext.slice(0, 4)" :key="i" class="urow" @click="goto(idx + 1 + i)">
                <span class="kind" :class="{ mid: it.severity === 'mid' }">{{ kindLabel(it) }}</span>
                <span class="uq">{{ it.human_reason.slice(0, 42) }}…</span>
                <kbd>k</kbd>
              </button>
            </div>
          </template>
          <p v-else class="empty">从左侧选择一份文件开始审核。</p>

          <footer v-if="selected && selected.kind !== 'staging'" class="kbd-bar" ref="kbdBarEl">
            <span><kbd>j</kbd> 上一张 · <kbd>k</kbd> 下一张</span>
            <span><kbd>1</kbd> 确认</span>
            <span v-if="scope === 'plan'"><kbd>2</kbd> 纠正</span>
            <span><kbd>3</kbd> 剔除</span>
            <span v-if="scope === 'plan'"><kbd>Enter</kbd> 提交纠正</span>
            <span><kbd>u</kbd> 撤销</span>
            <span><kbd>v</kbd> 切换视图</span>
          </footer>

          <!-- 后悔窗：乐观移除后 5 秒内可撤销，超时才真正落库 -->
          <Transition name="toast">
            <div v-if="latestPending" class="undo-toast">
              <span class="ut-label">{{ latestPending.label }}</span>
              <span class="ut-count num">{{ latestPending.items.length }} 项</span>
              <span v-if="pendings.length > 1" class="ut-more num">+{{ pendings.length - 1 }}</span>
              <span class="ut-bar"><i :style="{ width: pendingPct + '%' }" /></span>
              <button class="ut-undo" @click="undoLast"><kbd>u</kbd> 撤销</button>
            </div>
          </Transition>
        </section>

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
      <div v-else-if="tab === 'ingest'" class="page-full">
        <p v-if="!stagingDocs.length" class="empty">预备区为空——先在「上传解析」添加文件并完成块级裁决。</p>
        <div v-for="d in stagingDocs" :key="d.key" class="ing-card">
          <div class="ing-head">
            <b>{{ d.title }}</b>
            <span class="chip" :class="d.ingested ? 'ok' : d.failed ? 'bad' : d.pending ? 'warn' : 'ready-ing'">
              {{ d.ingested ? '已入库' : d.failed ? '入库失败' : d.pending ? `待裁 ${d.pending}` : '可入库' }}
            </span>
          </div>
          <p class="ing-nums num">已核 {{ d.verified }} 块 · 剔除 {{ d.rejected }} 块 · 待裁 {{ d.pending }} 块</p>
          <p class="ing-hint" v-if="!d.ingested">
            {{ d.failed ? '上次入库失败（详见后端日志）——可直接重试，已核块不会丢失。' : d.pending ? '还有未裁决的块——全部裁决后才可入库。' : '将只把已确认的块写入检索索引，未通过审核的内容不会进入程序。' }}
          </p>
          <button
            v-if="!d.ingested"
            class="btn-ing" :disabled="d.pending > 0"
            @click="confirmIngest(d)"
          >{{ d.failed ? '重试入库' : '确认入库' }}（{{ d.verified }} 块）</button>
        </div>
      </div>

      <!-- ④ 程序数据视图（全宽 + 资产选择） -->
      <div v-else-if="tab === 'data'" class="page-full">
        <div class="asset-picker">
          <button v-for="d in stagingDocs" :key="'s' + d.key" class="chip"
                  :class="{ on: currentDataStaging?.key === d.key }"
                  @click="dataStaging = d; dataAsset = null">{{ d.title }}（预备）</button>
          <button v-for="a in assets" :key="a.kind + a.id" class="chip"
                  :class="{ on: dataAsset?.kind === a.kind && dataAsset?.id === a.id }"
                  @click="dataAsset = a; dataStaging = null">{{ a.title }}</button>
          <span v-if="!assets.length && !stagingDocs.length" class="muted">还没有文档——先在「上传解析」添加文件。</span>
        </div>
        <ProgramDataView :asset="dataAsset" :staging-doc="currentDataStaging" />
      </div>

      <!-- ⑤ 处理进度（全宽） -->
      <div v-else-if="tab === 'progress'" class="page-full">
        <ProgressView :assets="assets" :staging-docs="stagingDocs" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onActivated, onDeactivated, onMounted, onUnmounted, ref, watch } from 'vue'
import Icon from '../common/Icon.vue'
import SourcePanel from './SourcePanel.vue'
import ReviewCardTable from './ReviewCardTable.vue'
import ReviewCardText from './ReviewCardText.vue'
import GroupQueue from './GroupQueue.vue'
import {
  CONTENT_TYPE_LABELS,
  decide as apiDecide,
  fetchAssets,
  fetchCorpusReport,
  fetchPlanSource,
  fetchQueue,
  fetchStagingDocs,
  kindLabel,
  registerStagingDoc,
  removeStagingDoc,
  type AssetRow,
  type ContentType,
  type CorpusReport,
  type QueueItem,
  type ReviewAction,
  type ReviewScope,
  type StagingDocMeta,
} from '../../api/review'
import api from '../../api'
import UploadFlow, { type QItem as UploadQItem } from './UploadFlow.vue'
import StagingReview, { type Block as StagingBlock } from './StagingReview.vue'
import StagingSource from './StagingSource.vue'
import ProgramDataView from './ProgramDataView.vue'
import ProgressView from './ProgressView.vue'
import { useUploadQueue } from '../../store/uploadQueue'

const props = defineProps<{ initialPlanId?: number | null }>()
const uploadQueue = useUploadQueue()
const tab = ref<'upload' | 'audit' | 'ingest' | 'data' | 'progress'>('upload')

const STEPS = [
  { key: 'upload', icon: 'upload', label: '上传解析' },
  { key: 'audit', icon: 'check', label: '数据审核' },
  { key: 'ingest', icon: 'download', label: '确认入库' },
  { key: 'data', icon: 'table', label: '程序数据视图' },
  { key: 'progress', icon: 'overview', label: '处理进度' },
] as const

const CONTENT_TYPES: ContentType[] = ['table', 'text', 'image']

// —— 选择模型：一份文件（预备区或已入库）驱动整个裁决区 ——
type Selection = { kind: 'staging'; key: string } | { kind: 'plan' | 'corpus'; id: number }
const selected = ref<Selection | null>(null)
/** 后端裁决接口的 scope 由选择派生：预备区块按 corpus 裁决 */
const scope = computed<ReviewScope>(() => selected.value?.kind === 'plan' ? 'plan' : 'corpus')

/** 预备区文件清单（服务端持久化，切页/刷新都在） */
const stagingDocs = ref<StagingDocMeta[]>([])
const activeStaging = computed(() =>
  selected.value?.kind === 'staging'
    ? stagingDocs.value.find((d) => d.key === (selected.value as { key: string }).key) ?? null
    : null)
/** 预备区当前聚焦的块：右栏原文对照跟着它定位 */
const focusedBlock = ref<StagingBlock | null>(null)
/** 块队列滚动比例 → 同步给右栏 PDF 原页跟随滚动 */
const queueFraction = ref(0)
/** ④ 程序数据视图的选中资产（本页签内独立选择） */
const dataAsset = ref<AssetRow | null>(null)
/** ④ 也可查看预备区文件：审核中即可看程序切块形态，默认跟随当前审核文件 */
const dataStaging = ref<StagingDocMeta | null>(null)
const currentDataStaging = computed(() => dataStaging.value ?? (dataAsset.value ? null : activeStaging.value))

const auditPendingCount = computed(() =>
  stagingDocs.value.reduce((n, d) => n + d.pending, 0)
  + assets.value.reduce((n, a) => n + a.pending, 0))
const ingestReadyCount = computed(() =>
  stagingDocs.value.filter((d) => !d.ingested && d.pending === 0 && d.verified > 0).length)

function stepBadge(key: string): number | null {
  if (key === 'audit') return auditPendingCount.value || null
  if (key === 'ingest') return ingestReadyCount.value || null
  if (key === 'upload') return stagingDocs.value.filter((d) => !d.ingested).length || null
  return null
}
function stepDone(key: string): boolean {
  if (key === 'upload') return stagingDocs.value.length > 0
  if (key === 'ingest') return stagingDocs.value.some((d) => d.ingested)
  if (key === 'data') return !!dataAsset.value
  if (key === 'progress') return false
  return auditPendingCount.value === 0 && stagingDocs.value.length > 0
}

async function loadStaging() {
  try {
    const { docs } = await fetchStagingDocs()
    stagingDocs.value = docs
  } catch { /* 清单加载失败不阻塞审核台 */ }
}

/** UploadFlow 人工核对完成 → 登记进服务端预备区 → 选中它开始裁决 */
async function onStagingReady(item: UploadQItem) {
  try {
    const doc = await registerStagingDoc({
      title: item.title,
      markdown: item.markdown,
      category: item.category,
      source_type: item.source_type,
      source_filename: item.filename,
      asset_id: item.asset_id,
      parse_issues: item.parse_issues,
    })
    await loadStaging()
    selected.value = { kind: 'staging', key: doc.key }
    contentType.value = ''
    tab.value = 'audit'
  } catch (e) {
    window.alert(e instanceof Error ? e.message : '登记预备区失败')
  }
}

async function removeStaging(d: StagingDocMeta) {
  if (!window.confirm(`移除预备区文件「${d.title}」？已做的块裁决记录仍保留。`)) return
  try {
    await removeStagingDoc(d.key)
    if (selected.value?.kind === 'staging' && selected.value.key === d.key) selected.value = null
    await loadStaging()
  } catch (e) {
    window.alert(e instanceof Error ? e.message : '移除失败')
  }
}

function onStagingDecided() {
  void loadStaging()
  void loadOverview()
}

/** ③ 确认入库：只收 verify 块 */
async function confirmIngest(d: StagingDocMeta) {
  try {
    await api.post('/admin/review/staging/ingest', {
      title: d.title, markdown: d.markdown, category: d.category,
      source_type: d.source_type, source_filename: d.source_filename,
      asset_id: d.asset_id, parse_issues: d.parse_issues,
      staging_key: d.key,
    })
    await Promise.all([loadStaging(), loadOverview()])
  } catch (e) {
    window.alert(e instanceof Error ? e.message : '入库失败')
  }
}

const assets = ref<AssetRow[]>([])
const keyword = ref('')

const items = ref<QueueItem[]>([])
const idx = ref(0)
const filterKind = ref('')
const contentType = ref<'' | ContentType>('')
const loading = ref(false)

const sourceContent = ref('')
const sourceOffset = ref(0)
const sourceTitle = ref('')
const corpusReport = ref<CorpusReport | null>(null)

const tableCard = ref<InstanceType<typeof ReviewCardTable> | null>(null)

// 固定底栏实际高度（窄屏会换行变高）：toast 与内容让位都跟着它走
const kbdBarEl = ref<HTMLElement>()
const kbdBarH = ref(38)
let barRO: ResizeObserver | undefined
watch(kbdBarEl, (el) => {
  barRO?.disconnect()
  if (!el) return
  kbdBarH.value = el.offsetHeight
  barRO = new ResizeObserver(() => { kbdBarH.value = el.offsetHeight })
  barRO.observe(el)
}, { flush: 'post' })

// —— 效率层：视图/会话进度 + 乐观裁决后悔窗 ——
const viewMode = ref<'cards' | 'groups'>('cards')
const sessionReviewed = ref(0)

const UNDO_MS = 5000
const PREFS_KEY = 'guet-review-wb-prefs'
interface Pending {
  id: number
  action: ReviewAction
  items: QueueItem[]
  /** 移除前在 items 里的位置，撤销时原位插回 */
  spots: number[]
  payload: { field?: string; value?: number | string; reason?: string; byContentHash?: boolean }
  timer: number
  deadline: number
  label: string
}
const pendings = ref<Pending[]>([])
const now = ref(Date.now())
let ticker = 0
let pendingSeq = 0
const latestPending = computed(() => pendings.value[pendings.value.length - 1] ?? null)
const pendingPct = computed(() => {
  const p = latestPending.value
  return p ? Math.max(0, Math.min(100, (p.deadline - now.value) / UNDO_MS * 100)) : 0
})
function ensureTicker() {
  if (!ticker) ticker = window.setInterval(() => { now.value = Date.now() }, 200)
}
function stopTickerIfIdle() {
  if (!pendings.value.length && ticker) { clearInterval(ticker); ticker = 0 }
}
const itemKey = (it: QueueItem) => it.pk != null ? `pk:${it.pk}` : `sha:${it.chunk_sha256}`

function restoreItems(p: Pending) {
  const arr = [...items.value]
  const existing = new Set(arr.map(itemKey))
  p.items.forEach((it, i) => {
    if (existing.has(itemKey(it))) return
    arr.splice(Math.min(p.spots[i], arr.length), 0, it)
    existing.add(itemKey(it))
  })
  items.value = arr
}

async function commitPending(p: Pending) {
  pendings.value = pendings.value.filter((x) => x.id !== p.id)
  stopTickerIfIdle()
  try {
    await apiDecide({
      scope: p.items[0]?.scope ?? scope.value,
      action: p.action,
      items: p.items,
      field: p.payload.field,
      value: p.payload.value,
      reason: p.payload.reason,
      by_content_hash: p.payload.byContentHash,
    })
    sessionReviewed.value += p.items.length
    loadOverview()
  } catch (e) {
    restoreItems(p)
    window.alert(e instanceof Error ? e.message : '裁决失败，已恢复待审项')
  }
}

/** 乐观移除 + 5 秒后悔窗；超时或离开页签时真正落库。 */
function scheduleCommit(
  action: ReviewAction, targets: QueueItem[],
  payload: { field?: string; value?: number | string; reason?: string; byContentHash?: boolean },
  label: string,
) {
  if (!targets.length) return
  const set = new Set(targets.map(itemKey))
  const spots = targets.map((t) => items.value.findIndex((it) => itemKey(it) === itemKey(t)))
  items.value = items.value.filter((it) => !set.has(itemKey(it)))
  idx.value = Math.max(0, Math.min(idx.value, filteredItems.value.length - 1))
  const p: Pending = {
    id: ++pendingSeq, action, items: targets, spots, payload,
    timer: 0, deadline: Date.now() + UNDO_MS, label,
  }
  p.timer = window.setTimeout(() => { void commitPending(p) }, UNDO_MS)
  pendings.value.push(p)
  ensureTicker()
}

function undoLast() {
  const p = pendings.value.pop()
  if (!p) return
  clearTimeout(p.timer)
  restoreItems(p)
  stopTickerIfIdle()
}

/** 离开页签/卸载：未超时的裁决立即落库，不丢决定。 */
function flushPendings() {
  const list = [...pendings.value]
  pendings.value = []
  for (const p of list) {
    clearTimeout(p.timer)
    void commitPending(p)
  }
  stopTickerIfIdle()
}

function onBatch(action: ReviewAction, targets: QueueItem[], reason: string) {
  const label = `${action === 'verify' ? '整组确认' : '整组剔除'} · ${kindLabel(targets[0])}`
  scheduleCommit(action, targets, { reason }, label)
}
function onInspect(item: QueueItem) {
  viewMode.value = 'cards'
  const at = filteredItems.value.findIndex((it) => itemKey(it) === itemKey(item))
  if (at >= 0) idx.value = at
}

// —— 会话偏好持久化：上次审到哪、用什么视图/过滤，进来即恢复 ——
function loadPrefs() {
  try {
    const raw = localStorage.getItem(PREFS_KEY)
    if (!raw) return
    const p = JSON.parse(raw) as Record<string, unknown>
    if (p.viewMode === 'cards' || p.viewMode === 'groups') viewMode.value = p.viewMode
    if (typeof p.filterKind === 'string') filterKind.value = p.filterKind
    if (p.contentType === 'table' || p.contentType === 'text' || p.contentType === 'image') contentType.value = p.contentType
    const sel = p.sel as Selection | undefined
    if (sel && (sel.kind === 'staging' ? typeof sel.key === 'string' : typeof sel.id === 'number')) {
      selected.value = sel
    }
  } catch { /* 损坏的偏好直接忽略，用默认值 */ }
}
watch([selected, filterKind, viewMode, contentType], () => {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify({
      sel: selected.value, filterKind: filterKind.value,
      viewMode: viewMode.value, contentType: contentType.value,
    }))
  } catch { /* 隐私模式等写不进去也不影响审核 */ }
})

const currentItem = computed<QueueItem | undefined>(() => filteredItems.value[idx.value])
const upNext = computed(() => filteredItems.value.slice(idx.value + 1))
/** 卡片问题描述里的「」片段 → 源文双向高亮 */
const sourceHighlights = computed(() =>
  [...(currentItem.value?.human_reason ?? '').matchAll(/[「『]([^」』]+)[」』]/g)].map((m) => m[1]))

const filteredStaging = computed(() => {
  const kw = keyword.value.trim()
  return kw ? stagingDocs.value.filter((d) => d.title.includes(kw)) : stagingDocs.value
})
const filteredAssets = computed(() => {
  const kw = keyword.value.trim()
  return kw ? assets.value.filter((a) => a.title.includes(kw)) : assets.value
})

const presentKinds = computed(() => [...new Set(items.value.map((it) => it.kind))])
const kindFiltered = computed(() =>
  filterKind.value ? items.value.filter((it) => it.kind === filterKind.value) : items.value)
const filteredItems = computed(() =>
  contentType.value ? kindFiltered.value.filter((it) => (it.content_type ?? 'text') === contentType.value) : kindFiltered.value)

/** 内容类型计数：预备区取服务端 by_type；队列按项统计 */
const typeCounts = computed<Record<ContentType, number>>(() => {
  if (selected.value?.kind === 'staging') {
    return activeStaging.value?.by_type ?? { table: 0, text: 0, image: 0 }
  }
  const counts: Record<ContentType, number> = { table: 0, text: 0, image: 0 }
  for (const it of kindFiltered.value) counts[it.content_type ?? 'text'] += 1
  return counts
})
const typeTotal = computed(() =>
  selected.value?.kind === 'staging'
    ? (activeStaging.value?.pending ?? 0)
    : kindFiltered.value.length)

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

async function onDecide(
  action: ReviewAction,
  payload: { field?: string; value?: number | string; reason?: string; byContentHash?: boolean }
) {
  const item = currentItem.value
  if (!item) return
  // 确认/剔除走乐观移除 + 后悔窗；纠正是人工键入的明确动作，立即落库。
  if (action === 'verify' || action === 'reject') {
    scheduleCommit(action, [item], payload,
      `${action === 'verify' ? '已确认' : '已剔除'} · ${kindLabel(item)}`)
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
    window.alert(e instanceof Error ? e.message : '裁决失败')
    return
  }
  items.value = items.value.filter((it) => it !== item)
  sessionReviewed.value += 1
  loadOverview()
}

async function submitCorrect() {
  const card = tableCard.value
  if (!card || !card.correctOpen) return
  if (!card.newValue && card.newValue !== '0') {
    window.alert('纠正需要人工键入新值（程序不预填）')
    return
  }
  await onDecide('correct', {
    field: card.currentField,
    value: card.newValue,
    reason: card.reason,
    byContentHash: card.batch,
  })
}

// —— 键盘动线（输入框聚焦时不劫持；预备区块裁决有自己的按钮）
function onKey(e: KeyboardEvent) {
  const tag = (document.activeElement?.tagName ?? '').toLowerCase()
  if (tag === 'input' || tag === 'textarea' || tag === 'select') return
  if (!selected.value || selected.value.kind === 'staging') return
  if (e.key === 'j') goto(idx.value - 1)
  else if (e.key === 'k') goto(idx.value + 1)
  else if (e.key === '1') onDecide('verify', {})
  else if (e.key === '3') onDecide('reject', { reason: '' })
  else if (e.key === '2' || e.key === 'e') tableCard.value?.toggleCorrect()
  else if (e.key === 'Enter') submitCorrect()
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
onUnmounted(() => { window.removeEventListener('keydown', onKey); flushPendings(); barRO?.disconnect() })

// 缓存态下从总览/知识库再次跳转进来：响应新的目标方案。
watch(() => props.initialPlanId, id => { if (id) selectEntry({ kind: 'plan', id }) })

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
.audit-grid { flex: 1; min-height: 0; display: grid; grid-template-columns: 252px minmax(430px, 1fr) minmax(300px, 380px); }
.asset-picker { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px; }
.asset-picker .chip.on { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent-ink); font-weight: 500; }
.muted { font-size: 12px; color: var(--text-faint); }

.plans { border-right: 1px solid var(--border); overflow-y: auto; padding: 12px 10px; }
.search { display: flex; align-items: center; gap: 8px; height: 34px; padding: 0 12px; background: var(--surface); border: 1px solid var(--border-strong); border-radius: 8px; margin-bottom: 10px; color: var(--text-faint); }
.search input { border: none; outline: none; background: transparent; font-size: 13px; flex: 1; color: var(--text); font-family: var(--font); }
.file-group { margin-bottom: 12px; }
.fg-head { display: flex; align-items: center; gap: 6px; font-size: 11px; font-weight: 700; letter-spacing: 0.05em; color: var(--text-faint); padding: 4px 10px 6px; }
.fg-empty { font-size: 11.5px; color: var(--text-faint); padding: 4px 10px 8px; }
.plan-row { width: 100%; display: flex; align-items: center; gap: 7px; padding: 7px 10px; border-radius: 8px; font-size: 12.5px; color: var(--text-muted); text-align: left; border: 1px solid transparent; }
.plan-row:hover { background: var(--surface-2); color: var(--text); }
.plan-row.active { background: var(--surface); color: var(--text); font-weight: 500; box-shadow: var(--shadow-md); border-color: var(--border); }
.pname { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: left; }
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
.viewseg button.on { background: var(--brand-navy); color: #fff; font-weight: 600; box-shadow: var(--shadow-md); }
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

.kbd-bar {
  position: fixed; bottom: 0; left: 236px; right: 0; z-index: 30;
  display: flex; align-items: center; gap: 14px;
  padding: 7px 16px;
  border-top: 1px solid var(--border-strong);
  background: var(--surface);
  box-shadow: 0 -6px 20px -8px rgba(26, 52, 89, 0.14);
  font-size: 11px; color: var(--text-faint);
}
.kbd-bar span { display: inline-flex; gap: 5px; align-items: center; }
@media (max-width: 820px) {
  .kbd-bar { left: 0; flex-wrap: wrap; gap: 6px 12px; }
}
/* 固定底栏让位：内容可滚到栏上方，不被遮挡 */
.wb:has(.kbd-bar) { padding-bottom: calc(var(--kbd-h, 38px) + 14px); }

/* ── 后悔窗 toast：视口固定（不随内容滚走），navy 实底 + 倒计时进度条 ── */
.undo-toast {
  position: fixed; left: 50%; bottom: calc(var(--kbd-h, 38px) + 14px); transform: translateX(-50%);
  display: flex; align-items: center; gap: 9px;
  background: var(--brand-navy); color: #fff;
  border-radius: 10px; padding: 8px 12px;
  box-shadow: var(--shadow-lg);
  font-size: 12.5px; max-width: calc(100vw - 40px);
  z-index: 40;
}
.ut-label { font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ut-count { font-size: 11.5px; opacity: 0.85; white-space: nowrap; }
.ut-more { font-size: 10.5px; background: rgba(255, 255, 255, 0.18); border-radius: 4px; padding: 0 5px; }
.ut-bar { width: 64px; height: 3px; border-radius: 2px; background: rgba(255, 255, 255, 0.25); overflow: hidden; flex-shrink: 0; }
.ut-bar i { display: block; height: 100%; background: var(--data-fill); border-radius: 2px; transition: width 200ms linear; }
.ut-undo { display: inline-flex; align-items: center; gap: 5px; height: 26px; padding: 0 10px; border-radius: 6px; background: rgba(255, 255, 255, 0.14); color: #fff; font-size: 12px; font-family: var(--font); flex-shrink: 0; }
.ut-undo:hover { background: rgba(255, 255, 255, 0.26); }
.ut-undo kbd { background: rgba(255, 255, 255, 0.16); color: #fff; border-color: transparent; }
.toast-enter-active, .toast-leave-active { transition: opacity var(--base) var(--ease), transform var(--base) var(--ease); }
.toast-enter-from, .toast-leave-to { opacity: 0; transform: translateX(-50%) translateY(10px); }

/* ── 审核台滚动条：沿用面板调色，不用浏览器默认灰 ── */
.cards::-webkit-scrollbar, .plans::-webkit-scrollbar, .page-full::-webkit-scrollbar,
.staging-wrap::-webkit-scrollbar { width: 8px; }
.cards::-webkit-scrollbar-track, .plans::-webkit-scrollbar-track, .page-full::-webkit-scrollbar-track,
.staging-wrap::-webkit-scrollbar-track { background: transparent; }
.cards::-webkit-scrollbar-thumb, .plans::-webkit-scrollbar-thumb, .page-full::-webkit-scrollbar-thumb,
.staging-wrap::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 4px; }
.cards::-webkit-scrollbar-thumb:hover, .plans::-webkit-scrollbar-thumb:hover, .page-full::-webkit-scrollbar-thumb:hover,
.staging-wrap::-webkit-scrollbar-thumb:hover { background: var(--accent-border); }

/* ── 顶部跳转区块按钮：图形化入口（大图标 + 居中标题），当前步骤 navy 实底 ── */
.steps {
  flex-shrink: 0;
  display: flex; gap: 12px;
  padding: 14px 24px;
  background: var(--bg);
  border-bottom: 1px solid var(--border);
}
.step-btn {
  position: relative;
  flex: 1;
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
  color: #fff;
  box-shadow: var(--shadow-md);
}
.step-ic { position: relative; display: inline-flex; color: currentColor; }
.step-name { font-size: 14.5px; font-weight: 600; letter-spacing: 0.01em; }
.step-badge {
  position: absolute; top: -7px; right: -9px;
  min-width: 18px; height: 18px; line-height: 16px;
  font-size: 11px; font-weight: 600; font-variant-numeric: tabular-nums;
  color: var(--data); background: var(--surface);
  border: 1px solid var(--data-fill); border-radius: 9px; padding: 0 4px;
  text-align: center;
}
.step-btn.on .step-badge { color: #fff; background: var(--data-fill); border-color: var(--data-fill); }
.ic-check {
  position: absolute; top: -6px; right: -8px;
  width: 18px; height: 18px; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 11px; font-weight: 700;
  background: var(--success); color: #fff;
}

.tab-hint { font-size: 12px; color: var(--text-faint); margin-top: 10px; }
.ing-card { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; margin-bottom: 12px; }
.ing-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.ing-head b { font-size: 14px; }
.chip.ok { color: var(--text-faint); background: var(--surface-2); }
.chip.bad { color: var(--seal); background: var(--seal-soft); border-color: var(--seal); }
.chip.warn { color: var(--data); background: var(--data-soft); border-color: var(--data-fill); }
.chip.ready-ing { color: var(--accent-ink); background: var(--accent-soft); border-color: var(--accent-border); }
.ing-nums { font-size: 12px; color: var(--text-muted); margin-top: 6px; font-variant-numeric: tabular-nums; }
.ing-hint { font-size: 12px; color: var(--text-faint); margin-top: 4px; }
.btn-ing { margin-top: 10px; height: 34px; padding: 0 16px; border-radius: 8px; background: var(--brand-navy); color: #fff; font-size: 13px; font-family: var(--font); border: none; cursor: pointer; }
.btn-ing:hover:not(:disabled) { background: var(--brand-navy-hover); }
.btn-ing:disabled { opacity: 0.5; }
</style>