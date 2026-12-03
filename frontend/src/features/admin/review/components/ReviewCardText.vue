<template>
  <article class="card current">
    <div class="card-head">
      <span class="kind" :class="{ mid: item.severity === 'mid' }">{{ kindLabelText(item) }}</span>
      <span v-if="item.char_count != null" class="loc">
        {{ $t('adminReview.text.chunkInfo', { n: (item.chunk_index ?? 0) + 1, chars: item.char_count }) }}
      </span>
      <span class="sha-ok">{{ $t('adminReview.card.shaOk') }}</span>
    </div>

    <!-- 块全文（chunk_text 由队列接口返回；问题处由 human_reason 高亮） -->
    <div class="blocktext">
      <template v-for="(seg, i) in segments" :key="i">
        <mark v-if="seg.bad" :class="seg.kind === 'mid' ? 'flag-gap' : 'flag-cut'">{{ seg.text }}</mark>
        <template v-else>{{ seg.text }}</template>
      </template>
    </div>

    <!-- 块元数据 -->
    <div class="meta">
      <span v-if="heading" class="chip">heading: {{ heading }}</span>
      <span v-if="item.chunk_sha256" class="chip mono">chunk_sha {{ shortSha }}</span>
    </div>

    <!-- 铁律 §0.6：文本修订不在审核台内做 -->
    <div class="note-no-correct">
      {{ $t('adminReview.text.noCorrect') }}
    </div>

    <div class="actions">
      <button class="btn btn-primary" @click="$emit('decide', 'verify', {})">
        <kbd>1</kbd> {{ $t('adminReview.text.verify') }}
      </button>
      <button class="btn btn-danger" @click="$emit('decide', 'reject', { reason: '' })">
        <kbd>3</kbd> {{ $t('adminReview.text.reject') }}
      </button>
      <span class="spacer"></span>
      <span class="hint-keys"><kbd>k</kbd><kbd>j</kbd> {{ $t('adminReview.card.switch') }}</span>
    </div>
  </article>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { type QueueItem } from '@/features/admin/review/api'

const props = defineProps<{
  item: QueueItem
  /** 该块全文（Workbench 从 /admin/documents/{id}/chunks 或 source 内容取） */
  text?: string
}>()

defineEmits<{
  decide: [action: 'verify' | 'correct' | 'reject', payload: { reason?: string }]
}>()

const { t, te } = useI18n()

/** 信号 kind → 本地化标签（缺失时回退原始 kind） */
const kindLabelText = (item: QueueItem) => {
  const key = `adminReview.kind.${item.kind.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase())}`
  return te(key) ? t(key) : item.kind
}

const heading = computed(() => (props.item.anchor as { heading?: string } | undefined)?.heading)
const shortSha = computed(() => (props.item.chunk_sha256 ?? '').slice(0, 8) + '…')

/** 把 human_reason 里的「」引号片段在块文本中标红/标橙 */
const segments = computed(() => {
  const text = props.text ?? ''
  const quoted = [...props.item.human_reason.matchAll(/[「『]([^」』]+)[」』]/g)].map((m) => m[1])
  if (!text || !quoted.length) return [{ text: text || t('adminReview.text.noText'), bad: false }]
  const marks: Array<{ start: number; end: number; kind: string }> = []
  for (const q of quoted) {
    const at = text.indexOf(q)
    if (at >= 0) marks.push({ start: at, end: at + q.length, kind: 'high' })
  }
  marks.sort((a, b) => a.start - b.start)
  const out: Array<{ text: string; bad: boolean; kind?: string }> = []
  let pos = 0
  for (const m of marks) {
    if (m.start < pos) continue
    if (m.start > pos) out.push({ text: text.slice(pos, m.start), bad: false })
    out.push({ text: text.slice(m.start, m.end), bad: true, kind: 'mid' })
    pos = m.end
  }
  if (pos < text.length) out.push({ text: text.slice(pos), bad: false })
  return out
})
</script>

<style scoped>
.card { background: var(--surface); border: 1px solid var(--border); border-radius: 14px; }
.card.current { box-shadow: var(--shadow-lg); }
.card-head { display: flex; align-items: center; gap: 8px; padding: 12px 16px 10px; flex-wrap: wrap; }
.kind { font-size: 11px; font-weight: 600; color: var(--seal); background: var(--seal-soft); border-radius: 5px; padding: 1px 8px; }
.kind.mid { color: var(--data); background: var(--data-soft); }
.loc { font-size: 11px; color: var(--text-faint); font-variant-numeric: tabular-nums; }
.sha-ok { margin-left: auto; font-size: 11px; color: var(--text-faint); display: flex; align-items: center; gap: 4px; }
.sha-ok::before { content: ''; width: 6px; height: 6px; border-radius: 50%; background: var(--success); }

.blocktext { margin: 0 16px 10px; padding: 12px 14px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface-2); font-size: 13px; line-height: 2; color: var(--text); }
.blocktext mark { padding: 0 2px; border-radius: 3px 3px 0 0; }
.blocktext .flag-cut { background: var(--seal-soft); color: var(--seal); border-bottom: 2px solid var(--seal); }
.blocktext .flag-gap { background: var(--data-soft); color: var(--text); border-bottom: 2px solid var(--data-fill); }

.meta { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 16px 10px; }
.chip { font-size: 11px; padding: 1px 8px; border-radius: 5px; border: 1px solid var(--border-strong); color: var(--text-muted); background: var(--surface); }
.chip.mono { font-family: ui-monospace, Consolas, monospace; font-size: 10px; }

.note-no-correct { margin: 0 16px 10px; padding: 7px 12px; border: 1px dashed var(--border-strong); border-radius: 8px; font-size: 11.5px; color: var(--text-faint); }

.actions { display: flex; align-items: center; gap: 8px; padding: 10px 16px 14px; border-top: 1px solid var(--border); }
.btn { height: 34px; padding: 0 14px; border-radius: 8px; font-size: 13px; display: inline-flex; align-items: center; gap: 7px; }
.btn kbd { background: var(--surface-2); }
.btn-primary { background: var(--brand-navy); color: var(--text-on-accent); }
.btn-primary:hover { background: var(--brand-navy-hover); }
.btn-primary kbd { background: color-mix(in srgb, var(--text-on-accent) 16%, transparent); color: var(--text-on-accent); border-color: transparent; }
.btn-danger { border: 1px solid var(--border-strong); color: var(--seal); background: var(--surface); }
.btn-danger:hover { background: var(--seal-soft); border-color: var(--seal); }
.actions .spacer { flex: 1; }
.hint-keys { font-size: 11px; color: var(--text-faint); display: flex; gap: 8px; align-items: center; }
kbd { display: inline-block; min-width: 20px; text-align: center; padding: 0 5px; font: 600 11px/20px var(--font); font-variant-numeric: tabular-nums; color: var(--text-muted); background: var(--surface); border: 1px solid var(--border-strong); border-bottom-width: 2px; border-radius: 5px; }
</style>
