<template>
  <div class="pdv">
    <!-- 预备区文件：审核中即可看程序切块形态 -->
    <template v-if="stagingDoc">
      <p v-if="loading" class="empty">加载中…</p>
      <section v-else class="tbl-sec">
        <h3>检索分块（预备） <span class="chip">{{ stagingBlocks.length }} 块</span> <span class="muted">（程序按块检索并引用）</span></h3>
        <div v-for="c in stagingBlocks" :key="c.chunk_index" class="chunk-row">
          <span class="mono cidx">#{{ c.chunk_index + 1 }}</span>
          <span class="chead">{{ c.heading }}</span>
          <p class="ctext">{{ c.text }}</p>
        </div>
        <p v-if="!stagingBlocks.length" class="muted">无分块。</p>
      </section>
    </template>

    <p v-else-if="!asset" class="empty">从左侧选择一份文档，查看预处理完成后程序实际读取的数据形态。</p>

    <!-- 培养方案：结构化表格（7 表核心） -->
    <template v-else-if="asset.kind === 'plan'">
      <p v-if="loading" class="empty">加载中…</p>
      <template v-else-if="rows">
        <section class="tbl-sec">
          <h3>课程明细 <span class="chip">{{ rows.courses.length }} 行</span></h3>
          <table class="data-t">
            <thead><tr><th>课程代码</th><th>课程名称</th><th>学分</th><th>总学时</th><th>学期</th><th>页</th><th>状态</th></tr></thead>
            <tbody>
              <tr v-for="(c, i) in rows.courses" :key="i">
                <td class="mono">{{ c.course_code }}</td>
                <td>{{ c.course_name }}</td>
                <td class="num" :class="{ bad: c.credits === null || c.credits === 0 }">{{ c.credits ?? '—' }}</td>
                <td class="num">{{ c.total_hours ?? '—' }}</td>
                <td>{{ c.semester_raw || '—' }}</td>
                <td class="num">{{ c.source_page ?? '—' }}</td>
                <td><span class="st" :class="c.review_status">{{ statusText(c.review_status) }}</span></td>
              </tr>
            </tbody>
          </table>
        </section>

        <section class="tbl-sec">
          <h3>规则原文 <span class="chip">{{ rows.rules.length }} 条</span></h3>
          <div v-for="(r, i) in rows.rules" :key="i" class="rule-row">
            <span class="st" :class="r.review_status">{{ statusText(r.review_status) }}</span>
            <b>{{ r.title || r.rule_type }}</b>
            <span class="rule-text">{{ r.raw_text }}</span>
          </div>
          <p v-if="!rows.rules.length" class="muted">无规则。</p>
        </section>

        <section class="tbl-sec">
          <h3>统计行 <span class="chip">{{ rows.statistics.length }} 行</span></h3>
          <table class="data-t">
            <thead><tr><th>类别路径</th><th>学分</th><th>状态</th></tr></thead>
            <tbody>
              <tr v-for="(s, i) in rows.statistics" :key="i">
                <td>{{ (s.category_path || []).join(' / ') || '—' }}</td>
                <td class="num">{{ s.reported_credits ?? '—' }}</td>
                <td><span class="st" :class="s.review_status">{{ statusText(s.review_status) }}</span></td>
              </tr>
            </tbody>
          </table>
        </section>

        <section class="tbl-sec">
          <h3>事实单元 <span class="chip">{{ facts.length }} 条</span> <span class="muted">（verify 节点只信已核事实）</span></h3>
          <table class="data-t">
            <thead><tr><th>类型</th><th>主体</th><th>数值</th><th>状态</th><th>操作</th></tr></thead>
            <tbody>
              <tr v-for="f in facts" :key="f.id">
                <td>{{ f.fact_type }}</td>
                <td>{{ f.subject }}</td>
                <td class="num">{{ f.value ?? '—' }}{{ f.unit || '' }}</td>
                <td><span class="st" :class="f.verification_status">{{ statusText(f.verification_status) }}</span></td>
                <td class="ops">
                  <button class="mini" @click="decideFact(f, 'verified')">核</button>
                  <button class="mini bad" @click="decideFact(f, 'rejected')">剔</button>
                </td>
              </tr>
            </tbody>
          </table>
          <p v-if="!facts.length" class="muted">无事实单元。</p>
        </section>
      </template>
    </template>

    <!-- 规章文档：分块表 -->
    <template v-else>
      <p v-if="loading" class="empty">加载中…</p>
      <template v-else-if="chunks.length">
        <section class="tbl-sec">
          <h3>检索分块 <span class="chip">{{ chunks.length }} 块</span> <span class="muted">（程序按块检索并引用）</span></h3>
          <div v-for="c in chunks" :key="c.chunk_idx" class="chunk-row">
            <span class="mono cidx">#{{ c.chunk_idx }}</span>
            <span class="chead">{{ (c.heading_path || []).join(' / ') }}</span>
            <button class="mini" @click="toggleParent(c)">{{ parentKey === c.chunk_idx ? '收起父集' : '父集' }}</button>
            <p class="ctext">{{ c.text }}</p>
            <pre v-if="parentKey === c.chunk_idx" class="parent-text">{{ parentText }}</pre>
          </div>
        </section>
      </template>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import api from '../../api'
import { decideFacts, fetchParent, fetchPlanFacts, type AssetRow, type FactCellRow, type StagingDocMeta } from '../../api/review'

const props = defineProps<{ asset: AssetRow | null; stagingDoc?: StagingDocMeta | null }>()

const loading = ref(false)
interface PlanCourseRow {
  course_code: string; course_name: string
  credits: number | null; total_hours: number | null
  semester_raw: string | null; review_status: string; source_page: number | null
}
interface PlanRuleRow { rule_type: string; title: string; raw_text: string; review_status: string }
interface PlanStatRow { category_path: string[]; reported_credits: number | null; review_status: string }

const rows = ref<null | {
  courses: PlanCourseRow[]; rules: PlanRuleRow[]; statistics: PlanStatRow[]
}>(null)
const chunks = ref<Array<{ chunk_idx: number; heading_path?: string[]; text: string; block_type?: string; parent_id?: string; section_span?: number[] }>>([])
const facts = ref<FactCellRow[]>([])
const parentText = ref('')
const parentKey = ref<number | null>(null)

const statusText = (s: string) =>
  s === 'verified' ? '已核' : s === 'corrected' ? '已纠正' : s === 'rejected' ? '已剔除' : '待审'

const stagingBlocks = ref<Array<{ chunk_index: number; block_type: string; content_type: string; heading: string; text: string; char_count: number }>>([])

watch(() => props.asset?.kind + '/' + props.asset?.id, load, { immediate: true })
watch(() => props.stagingDoc?.key, load, { immediate: true })

async function loadStagingBlocks() {
  const d = props.stagingDoc
  if (!d) return
  loading.value = true
  stagingBlocks.value = []
  try {
    const res = await api.post('/admin/review/staging/scan', { markdown: d.markdown, category: d.category, staging_key: d.key })
    stagingBlocks.value = res.data.blocks || []
  } finally { loading.value = false }
}

async function load() {
  if (props.stagingDoc) { await loadStagingBlocks(); return }
  const a = props.asset
  if (!a) return
  loading.value = true
  rows.value = null
  chunks.value = []
  facts.value = []
  parentKey.value = null
  try {
    if (a.kind === 'plan') {
      rows.value = (await api.get(`/admin/review/plan/${a.id}/rows`)).data as { courses: PlanCourseRow[]; rules: PlanRuleRow[]; statistics: PlanStatRow[] }
      facts.value = (await fetchPlanFacts(a.id)).facts
    } else {
      chunks.value = (await api.get(`/admin/documents/${a.id}/chunks`)).data.chunks || []
    }
  } finally {
    loading.value = false
  }
}

async function decideFact(f: FactCellRow, status: 'verified' | 'rejected') {
  await decideFacts([f.id], status === 'verified' ? 'verify' : 'reject')
  f.verification_status = status
}

async function toggleParent(c: { chunk_idx: number; block_type?: string; parent_id?: string; section_span?: number[] }) {
  if (parentKey.value === c.chunk_idx) { parentKey.value = null; return }
  const a = props.asset
  if (!a) return
  const res = await fetchParent({
    document_id: a.document_id, block_type: c.block_type || 'text',
    parent_id: c.parent_id || '', section_span: (c.section_span || []).join(','),
  })
  parentText.value = res.text || '（无父集内容）'
  parentKey.value = c.chunk_idx
}
</script>

<style scoped>
.pdv { display: flex; flex-direction: column; gap: 14px; }
.empty { font-size: 13px; color: var(--text-faint); padding: 24px; text-align: center; }
.muted { font-size: 12px; color: var(--text-faint); }
.tbl-sec { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; }
.tbl-sec h3 { font-size: 13px; font-weight: 600; display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
.chip { font-size: 11px; padding: 1px 8px; border-radius: 5px; border: 1px solid var(--border-strong); color: var(--text-muted); background: var(--surface-2); }
.data-t { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.data-t th { text-align: left; font-weight: 500; color: var(--text-faint); border-bottom: 1px solid var(--border-strong); padding: 4px 8px; white-space: nowrap; }
.data-t td { padding: 5px 8px; border-bottom: 1px dashed var(--border); color: var(--text); }
.data-t .num { font-variant-numeric: tabular-nums; }
.data-t .num.bad { color: var(--seal); font-weight: 600; }
.mono { font-family: ui-monospace, Consolas, monospace; font-size: 11.5px; }
.st { font-size: 11px; border-radius: 5px; padding: 0 6px; }
.st.pending { color: var(--data); background: var(--data-soft); }
.st.verified, .st.corrected { color: var(--text-faint); background: var(--surface-2); }
.st.rejected { color: var(--seal); background: var(--seal-soft); }
.rule-row { display: flex; align-items: baseline; gap: 8px; padding: 6px 0; border-bottom: 1px dashed var(--border); font-size: 12.5px; }
.rule-row b { flex-shrink: 0; }
.rule-text { color: var(--text-muted); }
.chunk-row { padding: 8px 0; border-bottom: 1px dashed var(--border); }
.cidx { font-size: 11px; color: var(--text-faint); }
.chead { font-size: 11px; color: var(--text-faint); margin-left: 8px; }
.ctext { margin: 4px 0 0; font-size: 12.5px; line-height: 1.8; color: var(--text); white-space: pre-wrap; }
.ops { white-space: nowrap; }
.mini { height: 22px; padding: 0 8px; margin-right: 4px; border-radius: 6px; border: 1px solid var(--border-strong); background: var(--surface); color: var(--text); font-size: 11px; cursor: pointer; }
.mini:hover { background: var(--surface-2); }
.mini.bad { color: var(--seal); }
.parent-text { margin: 6px 0 0; padding: 8px 10px; background: var(--surface-2); border: 1px dashed var(--border-strong); border-radius: 8px; font-size: 12px; line-height: 1.7; color: var(--text-muted); white-space: pre-wrap; max-height: 240px; overflow-y: auto; }
</style>
