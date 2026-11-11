<template>
  <div class="wb">
    <nav class="steps">
      <button v-for="(st, i) in STEPS" :key="st.key" class="step"
              :class="{ on: tab === st.key, done: stepDone(st.key) && tab !== st.key }"
              @click="tab = st.key">
        <span class="step-circle" :class="{ on: tab === st.key, done: stepDone(st.key) && tab !== st.key }">
          <template v-if="stepDone(st.key) && tab !== st.key">✓</template>
          <template v-else>{{ i + 1 }}</template>
        </span>
        <span class="step-text">
          <span class="step-title">{{ st.label }}
            <span v-if="stepBadge(st.key)" class="step-badge num">{{ stepBadge(st.key) }}</span>
          </span>
          <span class="step-desc">{{ st.desc }}</span>
        </span>
      </button>
    </nav>

    <div class="page-body">
      <!-- ① 上传解析（全宽） -->
      <div v-if="tab === 'upload'" class="page-full">
        <UploadFlow @ready="onStagingReady" @changed="loadOverview" />
        <p class="tab-hint">解析完成的文件进入「数据审核」做块级裁决——核过的块才允许入库。</p>
      </div>

      <!-- ② 数据审核（三栏工作台：列表 | 卡片流 | 源文件对照） -->
      <div v-else-if="tab === 'audit'" class="audit-grid">
        <aside class="plans">
      <div class="seg">
        <button :class="{ on: scope === 'plan' }" @click="switchScope('plan')">
          培养方案 {{ filteredPlans.length }}
        </button>
        <button :class="{ on: scope === 'corpus' }" @click="switchScope('corpus')">
          规章制度 {{ filteredCorpus.length }}
        </button>
      </div>
      <div class="search"><Icon name="search" :size="14" /><input v-model="keyword" placeholder="搜索…" /></div>

      <template v-if="scope === 'plan'">
        <button
          v-for="row in filteredPlans"
          :key="row.id"
          class="plan-row"
          :class="{ active: row.id === activePlanId }"
          @click="activatePlan(row.id)"
        >
          <span class="pname">{{ row.title }}</span>
          <span class="cnt" :class="{ zero: !row.pending }">{{ row.pending }}</span>
        </button>
      </template>
      <template v-else>
        <button
          v-for="row in filteredCorpus"
          :key="row.id"
          class="plan-row"
          :class="{ active: row.id === activeDocId }"
          @click="activateDoc(row.id)"
        >
          <span class="pname">{{ row.title }}</span>
          <span class="cnt" :class="{ zero: !row.pending }">{{ row.pending }}</span>
        </button>
      </template>

      <div class="legend">
        徽章 = 待审条数 · 信号只是提示，裁决权在人<br />
        <template v-if="scope === 'corpus'">块身份 = document_id + content_sha256</template>
      </div>
        </aside>
        <section class="queue">
      <div v-if="scope === 'corpus'" class="staging-wrap">
        <div v-if="stagingDocs.length" class="staging-picker">
          <button v-for="d in stagingDocs" :key="d.key" class="chip"
                  :class="{ on: activeStaging?.key === d.key }"
                  @click="activeStagingKey = d.key">{{ d.title }}</button>
        </div>
        <p v-else class="empty">预备区为空——先在「上传解析」添加文件。</p>
        <StagingReview v-if="activeStaging" :doc="activeStaging" @decided="loadOverview" />
      </div>
      <template v-else>
      <div class="qhead">
        <h2>待审 {{ items.length }} 项</h2>
        <div class="kind-filter">
          <button class="chip" :class="{ on: !filterKind }" @click="filterKind = ''">全部</button>
          <button
            v-for="k in presentKinds"
            :key="k"
            class="chip"
            :class="{ on: filterKind === k }"
            @click="filterKind = filterKind === k ? '' : k"
          >{{ kindLabel({ scope, kind: k } as QueueItem) }}</button>
        </div>
      </div>

      <div class="cards">
        <p v-if="loading" class="empty">加载中…</p>
        <p v-else-if="!filteredItems.length" class="empty">
          {{ activePlanId || activeDocId ? '该选择下没有待审项 —— 全部处理完毕。' : '从左侧选择一份文档开始审核。' }}
        </p>

        <ReviewCardTable
          v-else-if="scope === 'plan' && currentItem"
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
      </div>

      <!-- 队列剩余（本方案/本文档内） -->
      <div v-if="upNext.length" class="upnext">
        <div class="uhead">本{{ scope === 'plan' ? '方案' : '文档' }}队列剩余 <span class="chip">{{ upNext.length }} 项</span></div>
        <button v-for="(it, i) in upNext.slice(0, 4)" :key="i" class="urow" @click="goto(idx + 1 + i)">
          <span class="kind" :class="{ mid: it.severity === 'mid' }">{{ kindLabel(it) }}</span>
          <span class="uq">{{ it.human_reason.slice(0, 42) }}…</span>
          <kbd>k</kbd>
        </button>
      </div>

      <footer class="kbd-bar">
        <span><kbd>j</kbd> 上一张 · <kbd>k</kbd> 下一张</span>
        <span><kbd>1</kbd> 确认</span>
        <span v-if="scope === 'plan'"><kbd>2</kbd> 纠正</span>
        <span><kbd>3</kbd> 剔除</span>
        <span v-if="scope === 'plan'"><kbd>Enter</kbd> 提交纠正</span>
      </footer>
      </template>

        </section>
        <SourcePanel
      v-if="tab === 'audit' || tab === 'data'"
      :scope="scope"
      :source-title="sourceTitle"
      :md-content="sourceContent"
      :md-offset="sourceOffset"
      :plan-id="scope === 'plan' ? (activePlanId ?? undefined) : undefined"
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
            <span class="chip" :class="d.ingested ? 'ok' : d.pending ? 'warn' : 'ready-ing'">
              {{ d.ingested ? '已入库' : d.pending ? `待裁 ${d.pending}` : '可入库' }}
            </span>
          </div>
          <p class="ing-nums num">已核 {{ d.verified }} 块 · 剔除 {{ d.rejected }} 块 · 待裁 {{ d.pending }} 块</p>
          <p class="ing-hint" v-if="!d.ingested">
            {{ d.pending ? '还有未裁决的块——全部裁决后才可入库。' : '将只把已确认的块写入检索索引，未通过审核的内容不会进入程序。' }}
          </p>
          <button
            v-if="!d.ingested"
            class="btn-ing" :disabled="d.pending > 0"
            @click="confirmIngest(d)"
          >确认入库（{{ d.verified }} 块）</button>
        </div>
      </div>

      <!-- ④ 程序数据视图（全宽 + 资产选择） -->
      <div v-else-if="tab === 'data'" class="page-full">
        <div class="asset-picker">
          <button v-for="a in assets" :key="a.kind + a.id" class="chip"
                  :class="{ on: dataAsset?.kind === a.kind && dataAsset?.id === a.id }"
                  @click="dataAsset = a">{{ a.title }}</button>
          <span v-if="!assets.length" class="muted">还没有已入库文档。</span>
        </div>
        <ProgramDataView :asset="dataAsset" />
      </div>

      <!-- ⑤ 处理进度（全宽） -->
      <div v-else-if="tab === 'progress'" class="page-full">
        <ProgressView :assets="assets" :staging-docs="stagingDocs" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import Icon from '../common/Icon.vue'
import SourcePanel from './SourcePanel.vue'
import ReviewCardTable from './ReviewCardTable.vue'
import ReviewCardText from './ReviewCardText.vue'
import {
  CORPUS_KIND_LABELS,
  PLAN_KIND_LABELS,
  decide as apiDecide,
  fetchAssets,
  fetchCorpusReport,
  fetchPlanSource,
  fetchQueue,
  kindLabel,
  type AssetRow,
  type CorpusReport,
  type QueueItem,
  type ReviewAction,
  type ReviewScope,
} from '../../api/review'
import api from '../../api'
import UploadFlow, { type QItem as UploadQItem } from './UploadFlow.vue'
import StagingReview, { type StagingDoc } from './StagingReview.vue'
import ProgramDataView from './ProgramDataView.vue'
import ProgressView from './ProgressView.vue'

const props = defineProps<{ initialPlanId?: number | null }>()
const scope = ref<ReviewScope>('plan')
const tab = ref<'upload' | 'audit' | 'ingest' | 'data' | 'progress'>('upload')

const STEPS = [
  { key: 'upload', no: '1', label: '上传解析', desc: '文件解析为可编辑文本' },
  { key: 'audit', no: '2', label: '数据审核', desc: '逐块 / 逐行人工裁决' },
  { key: 'ingest', no: '3', label: '确认入库', desc: '已核内容写入检索索引' },
  { key: 'data', no: '4', label: '程序数据视图', desc: '程序读取的最终数据形态' },
  { key: 'progress', no: '5', label: '处理进度', desc: '全库审核进度总览' },
] as const

/** corpus 预备区文档（解析完成、待块级裁决与确认入库） */
const stagingDocs = ref<StagingDoc[]>([])
const activeStagingKey = ref<number | null>(null)
const activeStaging = computed(() =>
  stagingDocs.value.find((d) => d.key === activeStagingKey.value) ?? stagingDocs.value[0] ?? null)
/** ④ 程序数据视图的选中资产（本页签内独立选择） */
const dataAsset = ref<AssetRow | null>(null)

const auditPendingCount = computed(() =>
  stagingDocs.value.reduce((n, d) => n + d.pending, 0)
  + assets.value.filter((a) => a.kind === 'plan').reduce((n, a) => n + a.pending, 0))
const ingestReadyCount = computed(() =>
  stagingDocs.value.filter((d) => !d.ingested && d.pending === 0).length)

function stepBadge(key: string): number | null {
  if (key === 'audit') return auditPendingCount.value || null
  if (key === 'ingest') return ingestReadyCount.value || null
  if (key === 'upload') return stagingDocs.value.length || null
  return null
}
function stepDone(key: string): boolean {
  if (key === 'upload') return stagingDocs.value.length > 0
  if (key === 'ingest') return stagingDocs.value.some((d) => d.ingested)
  if (key === 'data') return !!dataAsset.value
  if (key === 'progress') return false
  return auditPendingCount.value === 0 && stagingDocs.value.length > 0
}

/** UploadFlow 人工核对完成 → 进预备区，切到②开始块级裁决 */
function onStagingReady(item: UploadQItem) {
  const doc: StagingDoc = {
    key: Date.now(),
    title: item.title,
    markdown: item.markdown,
    category: item.category,
    source_type: item.source_type,
    source_filename: item.filename,
    asset_id: item.asset_id,
    parse_issues: item.parse_issues,
    blocks: [], pending: 0, verified: 0, rejected: 0,
  }
  stagingDocs.value.push(doc)
  activeStagingKey.value = doc.key
  scope.value = 'corpus'
  tab.value = 'audit'
}

/** ③ 确认入库：只收 verify 块 */
async function confirmIngest(d: StagingDoc) {
  try {
    await api.post('/admin/review/staging/ingest', {
      title: d.title, markdown: d.markdown, category: d.category,
      source_type: d.source_type, source_filename: d.source_filename,
      asset_id: d.asset_id, parse_issues: d.parse_issues,
    })
    d.ingested = true
    await loadOverview()
  } catch (e) {
    window.alert(e instanceof Error ? e.message : '入库失败')
  }
}
const assets = ref<AssetRow[]>([])
const keyword = ref('')
const activePlanId = ref<number | null>(null)
const activeDocId = ref<number | null>(null)

const items = ref<QueueItem[]>([])
const idx = ref(0)
const filterKind = ref('')
const loading = ref(false)

const sourceContent = ref('')
const sourceOffset = ref(0)
const sourceTitle = ref('')
const corpusReport = ref<CorpusReport | null>(null)

const tableCard = ref<InstanceType<typeof ReviewCardTable> | null>(null)



const currentItem = computed<QueueItem | undefined>(() => filteredItems.value[idx.value])
const upNext = computed(() => filteredItems.value.slice(idx.value + 1))

const filteredPlans = computed(() => {
  const kw = keyword.value.trim()
  const rows = assets.value.filter((a) => a.kind === 'plan')
  return kw ? rows.filter((r) => r.title.includes(kw)) : rows
})
const filteredCorpus = computed(() => {
  const kw = keyword.value.trim()
  const rows = assets.value.filter((a) => a.kind === 'corpus')
  return kw ? rows.filter((r) => r.title.includes(kw)) : rows
})

const presentKinds = computed(() => [...new Set(items.value.map((it) => it.kind))])
const filteredItems = computed(() =>
  filterKind.value ? items.value.filter((it) => it.kind === filterKind.value) : items.value
)

async function loadOverview() {
  const { assets: rows } = await fetchAssets()
  assets.value = rows
  // 首次自动聚焦待审数最多的选择
  if (scope.value === 'plan' && !activePlanId.value) {
    const top = rows.filter((r) => r.kind === 'plan').sort((a, b) => b.pending - a.pending)[0]
    if (top?.pending) activePlanId.value = top.id
  }
  if (scope.value === 'corpus' && !activeDocId.value) {
    const top = rows.filter((r) => r.kind === 'corpus').sort((a, b) => b.pending - a.pending)[0]
    if (top?.pending) activeDocId.value = top.id
  }
}

async function loadQueue() {
  loading.value = true
  try {
    if (scope.value === 'plan' && activePlanId.value) {
      const { items: rows } = await fetchQueue({ scope: 'plan', plan_id: activePlanId.value, limit: 200 })
      items.value = rows
    } else if (scope.value === 'corpus' && activeDocId.value) {
      const { items: rows } = await fetchQueue({ scope: 'corpus', document_id: activeDocId.value, limit: 200 })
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
  if (scope.value === 'plan' && activePlanId.value) {
    const anchor = String(currentItem.value?.extracted?.course_code ?? currentItem.value?.anchor?.row_id ?? '')
    const src = await fetchPlanSource(activePlanId.value, anchor)
    sourceContent.value = src.content
    sourceOffset.value = src.offset
    sourceTitle.value = src.title
  } else if (scope.value === 'corpus' && activeDocId.value) {
    corpusReport.value = await fetchCorpusReport(activeDocId.value)
    sourceTitle.value = assets.value.find((r) => r.kind === 'corpus' && r.id === activeDocId.value)?.title ?? ''
  }
}

function switchScope(s: ReviewScope) {
  scope.value = s
  items.value = []
  corpusReport.value = null
  loadOverview().then(loadQueue).then(loadContext)
}
function activatePlan(id: number) {
  activePlanId.value = id
  loadQueue().then(loadContext)
}
function activateDoc(id: number) {
  activeDocId.value = id
  loadQueue().then(loadContext)
}

function goto(i: number) {
  idx.value = Math.max(0, Math.min(i, filteredItems.value.length - 1))
}

async function onDecide(
  action: ReviewAction,
  payload: { field?: string; value?: number | string; reason?: string; byContentHash?: boolean }
) {
  const item = currentItem.value
  if (!item) return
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
  // 成功：滑出当前项，聚焦下一张；刷新徽章
  items.value = items.value.filter((it) => it !== item)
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

// —— 键盘动线（输入框聚焦时不劫持）
function onKey(e: KeyboardEvent) {
  const tag = (document.activeElement?.tagName ?? '').toLowerCase()
  if (tag === 'input' || tag === 'textarea' || tag === 'select') return
  if (e.key === 'j') goto(idx.value - 1)
  else if (e.key === 'k') goto(idx.value + 1)
  else if (e.key === '1') onDecide('verify', {})
  else if (e.key === '3') onDecide('reject', { reason: '' })
  else if (e.key === '2' || e.key === 'e') tableCard.value?.toggleCorrect()
  else if (e.key === 'Enter') submitCorrect()
  else return
  e.preventDefault()
}
onMounted(() => {
  window.addEventListener('keydown', onKey)
  loadOverview().then(() => {
    if (props.initialPlanId) activatePlan(props.initialPlanId)
    else { loadQueue(); loadContext() }
  })
})
onUnmounted(() => window.removeEventListener('keydown', onKey))

watch(idx, () => {
  if (scope.value === 'plan') loadContext()
})

</script>

<style scoped>
.wb { flex: 1; min-height: 0; display: flex; flex-direction: column; }

.page-body { flex: 1; min-height: 0; overflow: hidden; display: flex; flex-direction: column; }
.page-full { flex: 1; min-height: 0; overflow-y: auto; padding: 16px 24px 24px; }
.audit-grid { flex: 1; min-height: 0; display: grid; grid-template-columns: 240px minmax(430px, 1fr) minmax(300px, 380px); }
.asset-picker { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px; }
.asset-picker .chip.on { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent-ink); font-weight: 500; }
.muted { font-size: 12px; color: var(--text-faint); }

.plans { border-right: 1px solid var(--border); overflow-y: auto; padding: 14px 10px; }
.seg { display: flex; background: var(--surface-2); border: 1px solid var(--border); border-radius: 8px; padding: 2px; margin-bottom: 10px; }
.seg button { flex: 1; height: 28px; border-radius: 6px; font-size: 12px; color: var(--text-muted); }
.seg button.on { background: var(--surface); color: var(--accent-ink); font-weight: 600; box-shadow: var(--shadow-md); }
.search { display: flex; align-items: center; gap: 8px; height: 36px; padding: 0 12px; background: var(--surface); border: 1px solid var(--border-strong); border-radius: 8px; margin-bottom: 10px; color: var(--text-faint); }
.search input { border: none; outline: none; background: transparent; font-size: 13px; flex: 1; color: var(--text); font-family: var(--font); }
.plan-row { width: 100%; display: flex; align-items: center; gap: 8px; padding: 9px 10px; border-radius: 8px; font-size: 13px; color: var(--text-muted); text-align: left; border: 1px solid transparent; }
.plan-row:hover { background: var(--surface-2); color: var(--text); }
.plan-row.active { background: var(--surface); color: var(--text); font-weight: 500; box-shadow: var(--shadow-md); border-color: var(--border); }
.pname { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: left; }
.cnt { font-size: 11px; font-variant-numeric: tabular-nums; color: var(--data); background: var(--data-soft); border-radius: 5px; padding: 0 6px; line-height: 18px; }
.cnt.zero { color: var(--text-faint); background: var(--surface-2); }
.legend { margin-top: 14px; padding-top: 10px; border-top: 1px dashed var(--border-strong); font-size: 11px; color: var(--text-faint); line-height: 1.9; }

.queue { display: flex; flex-direction: column; min-width: 0; border-right: 1px solid var(--border); }
.chip-danger { color: var(--seal); border-color: var(--seal); background: var(--surface); }
.chip-danger:hover:not(:disabled) { background: var(--seal-soft); }
.qhead { display: flex; align-items: center; gap: 8px; padding: 14px 20px 10px; }
.qhead h2 { font-size: 15px; font-weight: 600; }
.kind-filter { margin-left: auto; display: flex; gap: 4px; flex-wrap: wrap; }
.chip { font-size: 11px; padding: 1px 8px; border-radius: 5px; border: 1px solid var(--border-strong); color: var(--text-muted); background: var(--surface); }
.chip.on { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent-ink); font-weight: 500; }

.cards { flex: 1; overflow-y: auto; padding: 4px 20px 12px; }
.empty { font-size: 13px; color: var(--text-faint); padding: 32px 16px; text-align: center; }

.upnext { margin: 0 20px 12px; border: 1px solid var(--border); border-radius: 14px; background: var(--surface); overflow: hidden; }
.uhead { padding: 10px 16px 8px; font-size: 12px; font-weight: 600; color: var(--text-muted); border-bottom: 1px solid var(--border); display: flex; align-items: center; }
.uhead .chip { margin-left: auto; }
.urow { width: 100%; display: flex; align-items: center; gap: 8px; padding: 9px 16px; font-size: 12.5px; color: var(--text-muted); border-bottom: 1px dashed var(--border); }
.urow:last-child { border-bottom: none; }
.urow:hover { background: var(--surface-2); color: var(--text); }
.urow .kind { flex-shrink: 0; font-size: 11px; font-weight: 600; color: var(--seal); background: var(--seal-soft); border-radius: 5px; padding: 1px 8px; }
.urow .kind.mid { color: var(--data); background: var(--data-soft); }
.urow .uq { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: left; }
kbd { display: inline-block; min-width: 20px; text-align: center; padding: 0 5px; font: 600 11px/20px var(--font); font-variant-numeric: tabular-nums; color: var(--text-muted); background: var(--surface); border: 1px solid var(--border-strong); border-bottom-width: 2px; border-radius: 5px; }

.kbd-bar { display: flex; align-items: center; gap: 14px; padding: 9px 20px; border-top: 1px solid var(--border); background: var(--surface); font-size: 11px; color: var(--text-faint); }
.kbd-bar span { display: inline-flex; gap: 5px; align-items: center; }

</style>


.tab-body { flex: 1; min-height: 0; padding: 14px 20px 20px; overflow-y: auto; }
.tab-hint { font-size: 12px; color: var(--text-faint); margin-top: 10px; }
.empty { font-size: 13px; color: var(--text-faint); padding: 24px; text-align: center; }
.staging-wrap { display: flex; flex-direction: column; gap: 10px; }
.staging-picker { display: flex; gap: 6px; flex-wrap: wrap; }
.staging-picker .chip.on { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent-ink); font-weight: 500; }
.ing-card { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; margin-bottom: 12px; }
.ing-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.ing-head b { font-size: 14px; }
.chip.ok { color: var(--text-faint); background: var(--surface-2); }
.chip.warn { color: var(--data); background: var(--data-soft); border-color: var(--data-fill); }
.chip.ready-ing { color: var(--accent-ink); background: var(--accent-soft); border-color: var(--accent-border); }
.ing-nums { font-size: 12px; color: var(--text-muted); margin-top: 6px; font-variant-numeric: tabular-nums; }
.ing-hint { font-size: 12px; color: var(--text-faint); margin-top: 4px; }
.btn-ing { margin-top: 10px; height: 34px; padding: 0 16px; border-radius: 8px; background: var(--brand-navy); color: #fff; font-size: 13px; font-family: var(--font); border: none; }
.btn-ing:hover:not(:disabled) { background: var(--brand-navy-hover); }
.btn-ing:disabled { opacity: 0.5; }

/* ── 顶部跳转区块按钮：卡片式大块，当前步骤高亮填充 ── */
.steps {
  flex-shrink: 0;
  display: flex; gap: 10px;
  padding: 12px 20px;
  background: var(--bg);
  border-bottom: 1px solid var(--border);
}
.step {
  flex: 1;
  display: flex; align-items: center; gap: 10px;
  padding: 11px 14px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  cursor: pointer; text-align: left; font-family: var(--font);
  color: var(--text-muted);
  transition: border-color var(--fast) var(--ease), background var(--fast) var(--ease),
              box-shadow var(--fast) var(--ease);
}
.step:hover { border-color: var(--accent-border); background: var(--surface-2); }
.step.on {
  border-color: var(--accent);
  background: var(--accent-soft);
  box-shadow: var(--shadow-md);
  color: var(--accent-ink);
}
.step-circle {
  flex-shrink: 0;
  width: 30px; height: 30px; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 13px; font-weight: 600; font-variant-numeric: tabular-nums;
  border: 1px solid var(--border-strong); color: var(--text-faint);
  background: var(--surface);
}
.step.on .step-circle { background: var(--brand-navy); border-color: var(--brand-navy); color: #fff; }
.step-circle.done { background: var(--success); border-color: var(--success); color: #fff; }
.step-text { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.step-title { font-size: 13.5px; font-weight: 600; color: var(--text); display: inline-flex; align-items: center; gap: 6px; }
.step.on .step-title { color: var(--accent-ink); }
.step-desc { font-size: 11px; color: var(--text-faint); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.step-badge {
  min-width: 17px; height: 17px; line-height: 15px;
  font-size: 10.5px; font-weight: 600; font-variant-numeric: tabular-nums;
  color: var(--data); background: var(--surface);
  border: 1px solid var(--data-fill); border-radius: 9px; padding: 0 4px;
  text-align: center;
}
.step.on .step-badge { background: var(--surface); }
