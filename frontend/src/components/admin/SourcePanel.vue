<template>
  <section class="source">
    <!-- plan 模式：md 转写 / PDF 原页 -->
    <template v-if="scope === 'plan'">
      <div class="shead">
        <h3>源文件对照 <span class="chip">{{ mode === 'pdf' ? 'PDF' : 'md' }}</span></h3>
        <div class="file">{{ sourceTitle }}</div>
      </div>
      <div class="src-toolbar">
        <button class="chip" :class="{ on: mode === 'pdf' }" @click="mode = 'pdf'">PDF 原页</button>
        <button class="chip" :class="{ on: mode === 'md' }" @click="mode = 'md'">md 转写</button>
        <span class="pg" v-if="mode === 'pdf'">第 {{ page }} 页 · 缩放 100%</span>
      </div>

      <div v-if="mode === 'md'" ref="mdBody" class="src-body">
        <template v-for="(seg, i) in mdSegments" :key="i">
          <mark v-if="seg.flag" class="src-flag">{{ seg.text }}</mark>
          <span v-else-if="seg.anchor" class="src-anchor">{{ seg.text }}</span>
          <template v-else>{{ seg.text }}</template>
        </template>
      </div>

      <div v-else class="pdf-wrap">
        <img v-if="pdfUrl" :src="pdfUrl" class="pdfpage" alt="PDF 页" />
        <div
          v-if="pdfUrl && bbox"
          class="hl"
          :style="hlStyle"
        ><span class="hl-tag">{{ bboxCode }}</span></div>
        <p v-if="!pdfUrl && pdfError" class="pdf-err">{{ pdfError }}</p>
        <p v-else-if="!pdfUrl" class="pdf-err">选择左侧方案后加载 PDF 原页…</p>
      </div>
    </template>

    <!-- corpus 模式：切块质量报告 -->
    <template v-else>
      <div class="shead">
        <h3>切块质量报告 <span class="chip">{{ report?.chunk_count ?? '…' }} 块</span></h3>
        <div class="file">{{ sourceTitle }}</div>
      </div>
      <div class="src-body">
        <template v-if="report">
          <div v-for="(count, kind) in report.signals" :key="kind" class="sig-row">
            <span class="sname">{{ kindName(kind) }}</span>
            <div class="bar" :class="{ mid: count < 3 }" :style="{ width: Math.min(count * 24, 160) + 'px' }"></div>
            <span class="sv">{{ count }}</span>
          </div>
          <p v-if="!Object.keys(report.signals).length" class="muted">本篇无信号命中。</p>
          <div class="sig-row len">
            <span class="sname">块长分布</span>
            <span class="sv mono">
              min {{ report.length_stats.min ?? '—' }} · 中位 {{ report.length_stats.median ?? '—' }} · max {{ report.length_stats.max ?? '—' }}
            </span>
          </div>
          <div v-if="report.rejected.length" class="sig-row">
            <span class="sname">已剔除</span><span class="sv">{{ report.rejected.length }} 块（重建时生效）</span>
          </div>
        </template>
        <p v-else class="muted">选择左侧文档后加载质量报告…</p>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import {
  CORPUS_KIND_LABELS,
  fetchPageBbox,
  fetchPageImage,
  type CorpusReport,
  type ReviewScope,
} from '../../api/review'

const props = defineProps<{
  scope: ReviewScope
  sourceTitle: string
  /** md 全文（plan 模式） */
  mdContent: string
  mdOffset: number
  /** PDF 模式入参 */
  planId?: number
  anchorCode?: string
  report?: CorpusReport | null
  /** 当前卡片问题描述里的「」片段：在 md 转写里标红，与卡片双向对照 */
  highlight?: string[]
}>()

const kindName = (kind: string) => CORPUS_KIND_LABELS[kind] ?? kind

const mode = ref<'pdf' | 'md'>('pdf')
const page = ref(1)
const pdfUrl = ref('')
const pdfError = ref('')
const bbox = ref<[number, number, number, number] | null>(null)
const bboxCode = ref('')
const mdBody = ref<HTMLElement>()

watch(
  () => [props.planId, props.anchorCode] as const,
  async ([planId, code]) => {
    pdfUrl.value = ''
    bbox.value = null
    pdfError.value = ''
    if (props.scope !== 'plan' || !planId) return
    try {
      const { url } = await fetchPageImage(planId, page.value)
      pdfUrl.value = url
      if (code) {
        const r = await fetchPageBbox(planId, page.value, code)
        bbox.value = r.bbox
        bboxCode.value = code
      }
    } catch (e) {
      pdfError.value = e instanceof Error ? e.message : 'PDF 加载失败'
    }
  },
  { immediate: true }
)

/** md 全文按 offset 切成 [前文, 锚点段, 后文]，再叠加问题片段标红 */
const mdSegments = computed(() => {
  const c = props.mdContent ?? ''
  if (!c) return [{ text: '（无转写文本）', anchor: false, flag: false }]
  const off = props.mdOffset || 0
  const anchorLen = 80
  const parts = [
    { text: c.slice(Math.max(off - 400, 0), off), anchor: false },
    { text: c.slice(off, off + anchorLen), anchor: true },
    { text: c.slice(off + anchorLen), anchor: false },
  ].filter((s) => s.text.length)
  const flags = (props.highlight ?? []).filter((q) => q.length >= 2)
  if (!flags.length) return parts.map((p) => ({ ...p, flag: false }))
  const out: Array<{ text: string; anchor: boolean; flag: boolean }> = []
  for (const p of parts) {
    const marks: Array<{ start: number; end: number }> = []
    for (const q of flags) {
      const at = p.text.indexOf(q)
      if (at >= 0) marks.push({ start: at, end: at + q.length })
    }
    marks.sort((a, b) => a.start - b.start)
    let pos = 0
    for (const m of marks) {
      if (m.start < pos) continue
      if (m.start > pos) out.push({ text: p.text.slice(pos, m.start), anchor: p.anchor, flag: false })
      out.push({ text: p.text.slice(m.start, m.end), anchor: p.anchor, flag: true })
      pos = m.end
    }
    if (pos < p.text.length) out.push({ text: p.text.slice(pos), anchor: p.anchor, flag: false })
  }
  return out
})

// 切卡时把锚点段滚到视野中央，省掉手动找行
watch(() => [props.mdOffset, props.mdContent, mode.value] as const, async () => {
  if (mode.value !== 'md') return
  await nextTick()
  mdBody.value?.querySelector('.src-anchor')?.scrollIntoView({ block: 'center' })
})

/** PDF 词级 bbox（PDF 坐标）→ 页图缩放坐标（渲染 2x） */
const hlStyle = computed(() => {
  if (!bbox.value) return {}
  const [x0, y0, x1, y1] = bbox.value
  const scale = 2
  return {
    left: x0 * scale - 12 + 'px',
    top: y0 * scale - 4 + 'px',
    width: (x1 - x0) * scale + 16 + 'px',
    height: (y1 - y0) * scale + 8 + 'px',
  }
})
</script>

<style scoped>
.source { display: flex; flex-direction: column; min-width: 0; background: var(--surface); border-left: 1px solid var(--border); }
.shead { padding: 14px 18px 10px; border-bottom: 1px solid var(--border); }
.shead h3 { font-size: 13px; font-weight: 600; display: flex; align-items: center; gap: 6px; }
.shead .file { font-size: 11px; color: var(--text-faint); word-break: break-all; margin-top: 2px; }
.chip { font-size: 11px; padding: 1px 8px; border-radius: 5px; border: 1px solid var(--border-strong); color: var(--text-muted); background: var(--surface); }
.chip.on { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent-ink); font-weight: 500; }
.chip.mono { font-family: ui-monospace, Consolas, monospace; font-size: 10px; }
.src-toolbar { display: flex; align-items: center; gap: 6px; padding: 8px 18px; border-bottom: 1px solid var(--border); font-size: 11px; color: var(--text-faint); }
.src-toolbar .pg { margin-left: auto; font-variant-numeric: tabular-nums; }

.src-body { flex: 1; overflow-y: auto; padding: 14px 18px; font-size: 12.5px; line-height: 1.95; color: var(--text-muted); white-space: pre-wrap; }
.src-anchor { background: var(--accent-soft); color: var(--accent-ink); border-radius: 4px; padding: 2px 8px; }
.src-flag { background: var(--seal-soft); color: var(--seal); border-bottom: 2px solid var(--seal); border-radius: 3px 3px 0 0; padding: 0 2px; }
.muted { font-size: 12px; color: var(--text-faint); }

.src-body::-webkit-scrollbar, .pdf-wrap::-webkit-scrollbar { width: 8px; height: 8px; }
.src-body::-webkit-scrollbar-track, .pdf-wrap::-webkit-scrollbar-track { background: transparent; }
.src-body::-webkit-scrollbar-thumb, .pdf-wrap::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 4px; }
.src-body::-webkit-scrollbar-thumb:hover, .pdf-wrap::-webkit-scrollbar-thumb:hover { background: var(--accent-border); }

.pdf-wrap { flex: 1; overflow: auto; padding: 16px; background: var(--surface-2); position: relative; }
.pdfpage { width: 100%; border: 1px solid var(--border-strong); box-shadow: var(--shadow-md); display: block; background: #fff; }
.hl { position: absolute; border: 1.5px solid var(--data-fill); background: rgba(245, 166, 35, 0.22); border-radius: 2px; pointer-events: none; }
.hl-tag { position: absolute; top: -16px; left: 0; font-size: 8.5px; color: var(--data); background: #fff; border: 1px solid var(--data-fill); border-radius: 3px; padding: 0 4px; white-space: nowrap; }
.pdf-err { font-size: 12px; color: var(--text-faint); padding: 24px; text-align: center; }

.sig-row { display: flex; align-items: center; gap: 8px; padding: 6px 0; font-size: 12px; color: var(--text-muted); border-bottom: 1px dashed var(--border); white-space: nowrap; }
.sig-row .sname { width: 128px; flex-shrink: 0; }
.sig-row .bar { height: 6px; border-radius: 3px; background: var(--seal); }
.sig-row .bar.mid { background: var(--data-fill); }
.sig-row .sv { margin-left: auto; font-variant-numeric: tabular-nums; color: var(--text); }
.sig-row .sv.mono { font-family: ui-monospace, Consolas, monospace; font-size: 10.5px; margin-left: 0; }
</style>
