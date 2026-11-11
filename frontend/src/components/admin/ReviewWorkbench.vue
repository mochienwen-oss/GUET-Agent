<template>
  <div class="wb">
    <!-- 左栏：两组列表 + 搜索 -->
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

    <!-- 中栏：待审卡流 -->
    <section class="queue">
      <div class="upload-strip">
        <UploadFlow @changed="onUploaded" />
      </div>
      <div class="qhead">
        <h2>待审 {{ items.length }} 项</h2>
        <button
          v-if="activeDocId || activePlanId"
          class="chip chip-danger"
          :disabled="removing"
          title="从知识库移除该文档（含全部向量），其待审项一并消失"
          @click="removeActiveDoc"
        >移除该文档</button>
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
        <span><kbd>u</kbd> 添加待审文件</span>
      </footer>
    </section>

    <!-- 右栏：源文件对照 / 质量报告 -->
    <SourcePanel
      :scope="scope"
      :source-title="sourceTitle"
      :md-content="sourceContent"
      :md-offset="sourceOffset"
      :plan-id="scope === 'plan' ? (activePlanId ?? undefined) : undefined"
      :anchor-code="String(currentItem?.extracted?.course_code ?? '')"
      :report="corpusReport"
    />

    <!-- 添加待审文件：复用 知识库 的 解析→入库 管线，入库即自动进入待审队列 -->
    <input ref="fileInput" type="file" accept=".md,.txt,.pdf,.docx,.html" hidden @change="onFile" />
    <p v-if="uploadMsg" class="upload-msg">{{ uploadMsg }}</p>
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
import UploadFlow from './UploadFlow.vue'

const props = defineProps<{ initialPlanId?: number | null }>()
const scope = ref<ReviewScope>('plan')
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
const fileInput = ref<HTMLInputElement | null>(null)
const uploadMsg = ref('')
const removing = ref(false)

/** 上传入库成功 → 刷新徽章/列表（新文档出现在左栏，待审信号自动入队） */
function onUploaded() {
  loadOverview()
  if (scope.value === 'corpus') loadQueue()
}

/**
 * 移除当前选择。两种数据来源的删除语义不同（审核台 404 教训）：
 * - corpus（规章制度）：上传入库的文档 → DELETE /admin/documents/{id}（文档+向量）
 * - plan（培养方案）：离线管道灌库、documents 表无对应行 → DELETE /admin/review/plan/{id}
 *   （级联删 7 表数据 + 清理规则向量点）
 */
async function removeActiveDoc() {
  if (scope.value === 'corpus') {
    if (!activeDocId.value) return
    if (!window.confirm('移除该文档？将同步删除其全部向量，其待审项一并消失。')) return
    removing.value = true
    try {
      await api.delete(`/admin/documents/${activeDocId.value}`)
    } catch (e) {
      uploadMsg.value = e instanceof Error ? e.message : '移除失败'
      return
    } finally {
      removing.value = false
    }
  } else {
    if (!activePlanId.value) return
    if (!window.confirm('移除该培养方案？将级联删除其全部结构化数据与规则向量。')) return
    removing.value = true
    try {
      await api.delete(`/admin/review/plan/${activePlanId.value}`)
    } catch (e) {
      uploadMsg.value = e instanceof Error ? e.message : '移除失败'
      return
    } finally {
      removing.value = false
    }
  }
  items.value = []
  activeDocId.value = null
  activePlanId.value = null
  await loadOverview()
}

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
    uploadMsg.value = e instanceof Error ? e.message : '裁决失败'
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
    uploadMsg.value = '纠正需要人工键入新值（程序不预填）'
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
  else if (e.key === 'u') fileInput.value?.click()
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

async function onFile(ev: Event) {
  const file = (ev.target as HTMLInputElement).files?.[0]
  if (!file) return
  uploadMsg.value = '解析中…'
  try {
    const form = new FormData()
    form.append('file', file)
    const parsed = await api.post('/admin/documents/parse', form).then((r) => r.data)
    await api.post('/admin/documents', {
      title: parsed.filename.replace(/\.[^.]+$/, ''),
      content: parsed.markdown,
      source_type: parsed.source_type,
      source_filename: parsed.filename,
      category: scope.value === 'corpus' ? '规章制度' : '培养方案',
    })
    uploadMsg.value = `「${parsed.filename}」已入库并进入待审队列`
    loadOverview()
  } catch (e) {
    uploadMsg.value = e instanceof Error ? e.message : '上传失败'
  } finally {
    if (fileInput.value) fileInput.value.value = ''
  }
}
</script>

<style scoped>
.wb { flex: 1; min-height: 0; display: grid; grid-template-columns: 240px minmax(430px, 1fr) minmax(300px, 380px); }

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
.upload-strip { border-bottom: 1px solid var(--border); background: var(--surface); padding: 10px 20px 0; }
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

.upload-msg { position: fixed; bottom: 18px; left: 50%; transform: translateX(-50%); background: var(--brand-navy); color: #fff; font-size: 13px; padding: 8px 16px; border-radius: 8px; box-shadow: var(--shadow-lg); z-index: 10; }
</style>
