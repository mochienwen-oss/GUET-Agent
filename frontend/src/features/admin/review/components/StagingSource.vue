<template>
  <section class="ssource">
    <div class="ss-head">
      <div class="ss-tabs">
        <button :class="{ on: view === 'source' }" @click="view = 'source'">{{ $t('adminStaging.source.tabSource') }}</button>
        <button :class="{ on: view === 'info' }" @click="view = 'info'">{{ $t('adminStaging.source.tabInfo') }}</button>
      </div>
      <div class="ss-file" :title="doc.source_filename">{{ doc.source_filename || doc.title }}</div>
    </div>

    <!-- 原文对照：md 转写按块 span 高亮 / PDF 原页按块页码跳转 -->
    <template v-if="view === 'source'">
      <div class="ss-toolbar">
        <button class="chip" :class="{ on: mode === 'md' }" @click="mode = 'md'">{{ $t('adminStaging.source.modeMd') }}</button>
        <button class="chip" :class="{ on: mode === 'pdf' }" :disabled="!hasPdf" @click="mode = 'pdf'">{{ $t('adminStaging.source.modePdf') }}</button>
        <template v-if="mode === 'pdf' && hasPdf">
          <button class="pgbtn" :disabled="page <= 1" @click="page--">‹</button>
          <span class="pgnum num">{{ $t('adminStaging.source.pageNum', { page }) }}</span>
          <button class="pgbtn" @click="page++">›</button>
        </template>
        <span v-if="block" class="ss-loc">{{ $t('adminStaging.source.blockLoc', { index: block.chunk_index + 1, page: block.page }) }}</span>
      </div>

      <div v-if="mode === 'md'" ref="mdBody" class="ss-md">
        <template v-for="(seg, i) in mdSegments" :key="i">
          <mark v-if="seg.mark" class="ss-mark">{{ seg.text }}</mark>
          <template v-else>{{ seg.text }}</template>
        </template>
      </div>
      <div v-else class="ss-pdf">
        <PdfPage v-if="pdfUrl" :url="pdfUrl" :focus-fraction="focusFraction" />
        <p v-else-if="pdfError" class="ss-err">{{ pdfError }}</p>
        <p v-else class="ss-err">{{ $t('adminStaging.source.loadingPage') }}</p>
      </div>
    </template>

    <!-- 文件信息 -->
    <div v-else class="ss-info">
      <div class="fi-row"><span>{{ $t('adminStaging.source.fileName') }}</span><b>{{ doc.source_filename || '—' }}</b></div>
      <div class="fi-row"><span>{{ $t('adminStaging.source.sourceType') }}</span><b>{{ doc.source_type.toUpperCase() }}</b></div>
      <div class="fi-row"><span>{{ $t('adminStaging.source.createdAt') }}</span><b>{{ doc.created_at.replace('T', ' ').slice(0, 16) }}</b></div>
      <div class="fi-row"><span>{{ $t('admin.document.category') }}</span><b>{{ doc.category || $t('adminStaging.source.uncategorized') }}</b></div>
      <div class="fi-row"><span>{{ $t('adminStaging.source.status') }}</span><b>{{ doc.ingested ? $t('adminStaging.source.ingested') : $t('adminStaging.source.staging') }}</b></div>
      <div class="fi-comp">
        <div class="fi-comp-title">{{ $t('adminStaging.source.breakdown') }}</div>
        <div v-for="t in CONTENT_TYPES" :key="t" class="fi-bar-row">
          <span class="fi-bar-label">{{ typeLabel(t) }}</span>
          <span class="fi-bar" :class="t" :style="{ width: barWidth(doc.by_type[t]) }" />
          <span class="fi-bar-num num">{{ doc.by_type[t] }}</span>
        </div>
      </div>
      <div v-if="warnings.length" class="fi-warns">
        <div class="fi-comp-title">{{ $t('adminStaging.source.parseIssues') }}</div>
        <p v-for="(w, i) in warnings" :key="i" class="fi-warn">⚠ {{ w }}</p>
      </div>
      <p class="fi-note">{{ $t('adminStaging.source.note') }}</p>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { fetchStagingPageImage, type ContentType, type StagingDocMeta } from '@/features/admin/review/api'
import type { Block } from '@/features/admin/review/components/StagingReview.vue'
import PdfPage from '@/features/admin/review/components/PdfPage.vue'

const props = defineProps<{ doc: StagingDocMeta; block: Block | null; scrollFraction?: number }>()

const { t } = useI18n()

const CONTENT_TYPES: ContentType[] = ['table', 'text', 'image']

/** 内容类型标签：语言包列全三种，未知值走兜底键。 */
function typeLabel(ct: string): string {
  return ['table', 'text', 'image'].includes(ct) ? t(`adminStaging.type.${ct}`) : t('adminStaging.type.other')
}
const view = ref<'source' | 'info'>('source')
const mode = ref<'md' | 'pdf'>('md')
const page = ref(1)
const pdfUrl = ref('')
const pdfError = ref('')
const mdBody = ref<HTMLElement>()

const hasPdf = computed(() => !!props.doc.asset_id && props.doc.source_type === 'pdf')

/** 块在其所在页内的纵向相对位置（0~1），供 PDF 原页跟随滚动。 */
const focusFraction = computed(() => {
  const b = props.block
  const md = props.doc.markdown ?? ''
  if (!b || !b.source_span || !md) return 0
  const marks = [...md.matchAll(/<!-- page (\d+) kind=[^>]*-->/g)]
  let start = 0, end = md.length
  for (let i = 0; i < marks.length; i++) {
    if (+marks[i][1] === (b.page || 1)) {
      start = marks[i].index ?? 0
      end = i + 1 < marks.length ? (marks[i + 1].index ?? md.length) : md.length
      break
    }
  }
  const len = end - start
  const blockFrac = len > 0 ? Math.min(1, Math.max(0, (b.source_span[0] - start) / len)) : 0
  // 优先用块队列的实时滚动比例（跟随滑动），无滚动信号时回退到块位置。
  return props.scrollFraction ?? blockFrac
})

/** md 全文按当前块的 source_span 切三段，命中段标红 */
const mdSegments = computed(() => {
  const c = props.doc.markdown ?? ''
  if (!c) return [{ text: t('adminStaging.source.noTranscript'), mark: false }]
  const span = props.block?.source_span
  if (!span || (span[0] === 0 && span[1] === 0)) return [{ text: c, mark: false }]
  const [s, e] = [Math.max(0, span[0]), Math.min(c.length, span[1])]
  if (e <= s) return [{ text: c, mark: false }]
  return [
    { text: c.slice(0, s), mark: false },
    { text: c.slice(s, e), mark: true },
    { text: c.slice(e), mark: false },
  ].filter((x) => x.text.length)
})

const warnings = computed(() => {
  const out: string[] = []
  const p = props.doc.parse_issues
  if (!p) return out
  const sep = t('adminStaging.source.pageSeparator')
  if (p.failed_pages.length) out.push(t('adminStaging.source.warnFailedPages', { pages: p.failed_pages.join(sep) }))
  if (p.empty_pages.length) out.push(t('adminStaging.source.warnEmptyPages', { pages: p.empty_pages.join(sep) }))
  if (p.layout_degraded) out.push(t('adminStaging.source.warnLayout'))
  return out
})

function barWidth(n: number): string {
  const max = Math.max(...CONTENT_TYPES.map((t) => props.doc.by_type[t] ?? 0), 1)
  return Math.max(n ? 8 : 0, Math.round(n / max * 120)) + 'px'
}

// 块切换：md 高亮滚到视野中央；PDF 跳到块所在页
watch(() => props.block?.chunk_sha256, async () => {
  const b = props.block
  if (!b) return
  if (mode.value === 'pdf' && hasPdf.value) page.value = b.page || 1
  await nextTick()
  mdBody.value?.querySelector('.ss-mark')?.scrollIntoView({ block: 'center' })
})

// 切到 PDF 时跳到当前块所在页（而非停留第 1 页），保证原文对照跟随当前块。
watch(mode, (m) => { if (m === 'pdf' && hasPdf.value) page.value = props.block?.page || 1 })

watch(() => props.doc.key, () => {
  if (pdfUrl.value) {
    URL.revokeObjectURL(pdfUrl.value)
    pdfUrl.value = ''
  }
  pdfError.value = ''
  page.value = props.block?.page || 1
})

onBeforeUnmount(() => {
  if (pdfUrl.value) URL.revokeObjectURL(pdfUrl.value)
})

// PDF 页加载（blob URL 随换页释放）
watch([mode, page, () => props.doc.key], async ([m, p]) => {
  if (m !== 'pdf' || !hasPdf.value) return
  pdfError.value = ''
  const old = pdfUrl.value
  pdfUrl.value = ''
  try {
    const { url } = await fetchStagingPageImage(props.doc.key, p)
    pdfUrl.value = url
    if (old) URL.revokeObjectURL(old)
  } catch (e: any) {
    pdfError.value = e?.response?.status === 404
      ? t('adminStaging.source.pdfMissing')
      : (e?.message || t('adminStaging.source.pdfLoadFailed'))
    if (old) URL.revokeObjectURL(old)
  }
}, { immediate: true })
</script>

<style scoped>
.ssource { display: flex; flex-direction: column; min-width: 0; background: var(--surface); border-left: 1px solid var(--border); }
.ss-head { padding: 10px 16px 8px; border-bottom: 1px solid var(--border); }
.ss-tabs { display: flex; background: var(--surface-2); border: 1px solid var(--border); border-radius: 7px; padding: 2px; }
.ss-tabs button { flex: 1; height: 26px; border-radius: 5px; font-size: 12px; color: var(--text-muted); font-family: var(--font); cursor: pointer; }
.ss-tabs button.on { background: var(--brand-navy); color: var(--text-on-accent); font-weight: 600; }
.ss-file { font-size: 11px; color: var(--text-faint); margin-top: 6px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.ss-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 6px; row-gap: 6px; padding: 8px 16px; border-bottom: 1px solid var(--border); }
.ss-toolbar .chip, .ss-toolbar .pgnum, .ss-toolbar .pgbtn { white-space: nowrap; }
.chip { font-size: 11px; padding: 1px 9px; border-radius: 5px; border: 1px solid var(--border-strong); color: var(--text-muted); background: var(--surface); cursor: pointer; }
.chip.on { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent-ink); font-weight: 500; }
.chip:disabled { opacity: 0.45; cursor: default; }
.pgbtn { width: 24px; height: 24px; border-radius: 6px; border: 1px solid var(--border-strong); background: var(--surface); color: var(--text-muted); cursor: pointer; font-size: 14px; line-height: 1; }
.pgbtn:hover:not(:disabled) { background: var(--surface-2); }
.pgbtn:disabled { opacity: 0.4; cursor: default; }
.pgnum { font-size: 11.5px; color: var(--text-muted); }
.ss-loc { margin-left: auto; font-size: 11px; color: var(--accent-ink); background: var(--accent-soft); border-radius: 5px; padding: 1px 8px; }

.ss-md { flex: 1; overflow-y: auto; padding: 12px 16px; font-size: 12px; line-height: 1.9; color: var(--text-muted); white-space: pre-wrap; word-break: break-all; }
.ss-mark { background: var(--seal-soft); color: var(--seal); border-bottom: 2px solid var(--seal); border-radius: 3px 3px 0 0; padding: 0 2px; }
.ss-pdf { flex: 1; min-height: 0; display: flex; flex-direction: column; background: var(--surface-2); }
.ss-err { font-size: 12px; color: var(--text-faint); padding: 24px; text-align: center; }

.ss-info { flex: 1; overflow-y: auto; padding: 12px 16px; }
.fi-row { display: flex; justify-content: space-between; gap: 10px; padding: 5px 0; font-size: 12px; border-bottom: 1px dashed var(--border); }
.fi-row span { color: var(--text-faint); flex-shrink: 0; }
.fi-row b { color: var(--text); font-weight: 500; text-align: right; word-break: break-all; }
.fi-comp { margin-top: 14px; }
.fi-comp-title { font-size: 11px; font-weight: 700; letter-spacing: 0.05em; color: var(--text-faint); margin-bottom: 8px; }
.fi-bar-row { display: flex; align-items: center; gap: 8px; padding: 3px 0; font-size: 11.5px; }
.fi-bar-label { width: 32px; color: var(--text-muted); flex-shrink: 0; }
.fi-bar { height: 7px; border-radius: 4px; transition: width var(--base) var(--ease); }
.fi-bar.table { background: var(--accent); }
.fi-bar.text { background: var(--border-strong); }
.fi-bar.image { background: var(--data-fill); }
.fi-bar-num { margin-left: auto; font-variant-numeric: tabular-nums; color: var(--text); }
.fi-warns { margin-top: 14px; }
.fi-warn { font-size: 11.5px; color: var(--data); background: var(--tint-orange); border: 1px solid var(--data-fill); border-radius: 6px; padding: 5px 9px; margin-top: 5px; line-height: 1.6; }
.fi-note { margin-top: 14px; font-size: 11px; color: var(--text-faint); line-height: 1.8; border-top: 1px dashed var(--border-strong); padding-top: 10px; }

.ss-md::-webkit-scrollbar, .ss-pdf::-webkit-scrollbar, .ss-info::-webkit-scrollbar { width: 8px; height: 8px; }
.ss-md::-webkit-scrollbar-track, .ss-pdf::-webkit-scrollbar-track, .ss-info::-webkit-scrollbar-track { background: transparent; }
.ss-md::-webkit-scrollbar-thumb, .ss-pdf::-webkit-scrollbar-thumb, .ss-info::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 4px; }
.ss-md::-webkit-scrollbar-thumb:hover, .ss-pdf::-webkit-scrollbar-thumb:hover, .ss-info::-webkit-scrollbar-thumb:hover { background: var(--accent-border); }
</style>