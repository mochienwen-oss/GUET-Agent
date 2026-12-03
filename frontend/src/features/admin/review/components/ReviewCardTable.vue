<template>
  <article class="card current">
    <div class="card-head">
      <span class="kind" :class="{ mid: item.severity === 'mid' }">{{ kindLabelText(item.kind) }}</span>
      <span class="loc">
        {{ item.table }} #{{ item.pk }} · {{ item.extracted?.course_code || item.anchor?.row_id || '' }}
        <template v-if="item.anchor?.table_id">{{ $t('adminReview.card.tableRef', { id: item.anchor.table_id }) }}</template>
        <template v-if="item.anchor?.page">{{ $t('adminReview.card.pageRef', { n: item.anchor.page }) }}</template>
      </span>
      <span class="sha-ok">{{ $t('adminReview.card.shaOk') }}</span>
    </div>

    <!-- 原文快照 vs 提取值（铁律：人不对照原文无法裁决） -->
    <div class="compare">
      <div class="col col-l">
        <div class="clabel">{{ $t('adminReview.card.rawSnapshot') }} · <b>raw_cells</b></div>
        <table class="minitable">
          <tbody>
            <tr v-for="(cell, i) in rawCells" :key="i">
              <td :class="{ badcell: isBadCell(cell) }">{{ cell }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!rawCells.length" class="muted">{{ $t('adminReview.card.noRawCells') }}</p>
      </div>
      <div class="col">
        <div class="clabel">{{ $t('adminReview.card.extracted') }} · <b>{{ $t('adminReview.card.schemaMapping') }}</b></div>
        <table class="schema-t">
          <tr v-for="[key, val] in extractedPairs" :key="key">
            <td class="zh">{{ fieldLabel(key) }}</td>
            <td class="key">{{ key }}</td>
            <td class="val" :class="{ bad: isBadValue(key, val) }">
              {{ formatValue(val) }}
              <span v-if="key === 'credits' && item.kind === 'course_null_credit'" class="st">null</span>
            </td>
          </tr>
        </table>
      </div>
    </div>

    <!-- 为什么待审：确定性模板插值，仅供参考 -->
    <div class="whybar">
      <span class="wtag">{{ $t('adminReview.card.why') }}</span>
      <span>
        {{ item.human_reason }}
        <span class="sub">{{ $t('adminReview.card.whyHint') }}</span>
      </span>
    </div>

    <!-- 完整结构化参数（裁决前必读；review_reason/verification_source/issues 已上移到人话条） -->
    <div class="jsonwrap">
      <div class="jsonhead">
        <b>{{ item.table }} · row {{ item.pk }}</b>
        <span>{{ $t('adminReview.card.jsonTitle') }}</span>
        <span class="tag">JSON</span><span class="tag">{{ $t('adminReview.card.readonly') }}</span>
      </div>
      <pre class="jsonview">{{ schemaJson }}</pre>
    </div>

    <!-- 同文批量（仅限归一化后逐字一致的项；correct 批量仍需人工键入一次新值） -->
    <label v-if="item.content_hash" class="samebar">
      <input v-model="batch" type="checkbox" />
      {{ $t('adminReview.card.batchLabel') }}
    </label>

    <!-- 纠正表单（e 展开；新值人工键入，程序不预填） -->
    <div v-if="correctOpen" class="correct-form open">
      {{ $t('adminReview.card.correctTitle', { field: fieldLabel(currentField) }) }}
      <b>{{ formatValue(item.extracted?.[currentField]) }}</b>{{ $t('adminReview.card.correctTail') }}
      <div class="row">
        <select v-model="currentField" class="fld">
          <option v-for="f in fields" :key="f.key" :value="f.key">{{ fieldLabel(f.key) }}</option>
        </select>
      </div>
      <div class="row">
        <label class="value-field floating-field">
          <input v-model="newValue" class="floating-field__control" placeholder=" " />
          <span class="floating-field__label">{{ $t('adminReview.card.newValueLabel') }}</span>
        </label>
        <label class="reason-field floating-field" :title="$t('adminReview.card.reasonPlaceholder')">
          <input v-model="reason" class="floating-field__control" placeholder=" " />
          <span class="floating-field__label">{{ $t('adminReview.card.reasonLabel') }}</span>
        </label>
      </div>
    </div>

    <div class="actions">
      <button class="btn btn-primary" @click="emit('decide', 'verify', {})">
        <kbd>1</kbd> {{ $t('adminReview.card.verify') }}
      </button>
      <button class="btn btn-line" @click="toggleCorrect">
        <kbd>2</kbd> {{ $t('adminReview.card.correct') }}
      </button>
      <button class="btn btn-danger" @click="emit('decide', 'reject', { reason })">
        <kbd>3</kbd> {{ $t('adminReview.card.reject') }}
      </button>
      <span class="spacer"></span>
      <span class="hint-keys"><kbd>k</kbd><kbd>j</kbd> {{ $t('adminReview.card.switch') }}</span>
    </div>
  </article>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { CORRECTABLE_FIELDS, type QueueItem } from '@/features/admin/review/api'

const props = defineProps<{ item: QueueItem }>()
const emit = defineEmits<{
  decide: [action: 'verify' | 'correct' | 'reject', payload: {
    field?: string
    value?: number | string
    reason?: string
    byContentHash?: boolean
  }]
}>()

const { t, te } = useI18n()

/** 信号 kind → 本地化标签（缺失时回退原始 kind） */
const kindLabelText = (kind: string) => {
  const key = `adminReview.kind.${kind.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase())}`
  return te(key) ? t(key) : kind
}

/** 字段 key（snake_case）→ 本地化标签（缺失时回退原始 key） */
const fieldLabel = (key: string) => {
  const k = `adminReview.card.field.${key.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase())}`
  return te(k) ? t(k) : key
}

const rawCells = computed<string[]>(() => {
  const rc = (props.item.extracted as { raw_cells?: unknown } | undefined)?.raw_cells
  return Array.isArray(rc) ? (rc as string[]) : []
})

const EXTRACT_KEYS = [
  'course_name', 'course_code', 'credits', 'total_hours',
  'semester_raw', 'reported_credits',
]
const extractedPairs = computed(() => {
  const ex = props.item.extracted ?? {}
  const keys = EXTRACT_KEYS.filter((k) => ex[k] !== undefined)
  return keys.map((k) => [k, ex[k]] as const)
})

const fields = computed(() => CORRECTABLE_FIELDS[props.item.table ?? 'plan_courses'] ?? [])
const currentField = ref('credits')

const correctOpen = ref(false)
const newValue = ref('')
const reason = ref('')
const batch = ref(false)

function toggleCorrect() {
  correctOpen.value = !correctOpen.value
  if (correctOpen.value && fields.value.length && !fields.value.some((f) => f.key === currentField.value)) {
    currentField.value = fields.value[0].key
  }
}
defineExpose({ toggleCorrect, correctOpen, newValue, reason, batch, currentField })

const BAD_KEYS = new Set(['credits', 'total_hours', 'reported_credits'])
function isBadValue(key: string, val: unknown): boolean {
  if (!BAD_KEYS.has(key)) return false
  const v = val ?? props.item.extracted?.[key]
  return v === null || v === undefined || v === 0
}
function isBadCell(cell: string): boolean {
  const v = String(cell).trim()
  return v === '' || v === '0'
}
function formatValue(v: unknown): string {
  return v === null || v === undefined ? '—' : String(v)
}

const schemaJson = computed(() => {
  const ex = props.item.extracted ?? {}
  const lines: string[] = []
  for (const [k, v] of Object.entries(ex)) {
    const rendered = typeof v === 'object' && v !== null ? JSON.stringify(v, null, 0) : String(v)
    lines.push(`  ${k}: ${rendered},`)
  }
  lines.push(`  review_status: "pending"`)
  return `{\n${lines.join('\n')}\n}`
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

.compare { display: grid; grid-template-columns: 1fr 1fr; margin: 0 16px; padding: 10px 0 12px; border-top: 1px solid var(--border-strong); position: relative; }
.compare::after { content: ''; position: absolute; left: 0; right: 0; top: 3px; height: 1px; background: var(--border); }
.compare .col + .col { border-left: 1px dashed var(--border-strong); padding-left: 16px; }
.compare .col-l { padding-right: 16px; }
.clabel { font-size: 11px; letter-spacing: 0.04em; color: var(--text-faint); margin-bottom: 6px; }
.clabel b { color: var(--text-muted); }
.muted { font-size: 12px; color: var(--text-faint); }
.minitable { border-collapse: collapse; font-size: 12px; font-variant-numeric: tabular-nums; width: 100%; }
.minitable td { padding: 3px 8px 3px 0; border-bottom: 1px dashed var(--border); color: var(--text); white-space: nowrap; }
.minitable .badcell { color: var(--seal); font-weight: 600; background: var(--seal-soft); border-radius: 3px; padding: 0 4px; }
.schema-t { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.schema-t td { padding: 3px 0; vertical-align: baseline; }
.schema-t .zh { color: var(--text); white-space: nowrap; }
.schema-t .key { font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace; font-size: 11px; color: var(--text-faint); padding-left: 6px; }
.schema-t .val { text-align: right; font-variant-numeric: tabular-nums; color: var(--text); padding-left: 12px; white-space: nowrap; }
.schema-t .val.bad { color: var(--seal); font-weight: 600; }
.schema-t .val .st { font-family: ui-monospace, Consolas, monospace; font-size: 10px; color: var(--data); background: var(--data-soft); border-radius: 3px; padding: 0 4px; margin-left: 6px; }

.whybar { display: flex; align-items: flex-start; gap: 10px; margin: 0 16px 10px; padding: 9px 12px; background: var(--tint-orange); border: 1px solid var(--data-fill); border-radius: 8px; font-size: 12.5px; line-height: 1.75; color: var(--text); }
.whybar .wtag { flex-shrink: 0; font-size: 10.5px; font-weight: 600; color: var(--data); border: 1px solid var(--data-fill); border-radius: 4px; padding: 0 6px; margin-top: 2px; }
.whybar .sub { display: block; font-size: 11px; color: var(--text-faint); margin-top: 1px; }

.jsonwrap { margin: 0 16px 12px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface-2); overflow: hidden; }
.jsonhead { display: flex; align-items: center; gap: 8px; padding: 6px 12px; border-bottom: 1px solid var(--border); background: var(--surface); font-size: 11px; color: var(--text-faint); }
.jsonhead b { color: var(--text-muted); font-weight: 600; font-family: ui-monospace, Consolas, monospace; font-size: 11px; }
.jsonhead .tag { font-size: 10px; border: 1px solid var(--border-strong); border-radius: 4px; padding: 0 5px; }
.jsonview { padding: 8px 12px; font-family: ui-monospace, 'Cascadia Mono', Consolas, monospace; font-size: 10.8px; line-height: 1.8; color: var(--text); overflow: auto; max-height: 196px; white-space: pre; margin: 0; }

.samebar { display: flex; align-items: center; gap: 8px; margin: 0 16px 10px; padding: 8px 12px; background: var(--accent-soft); border: 1px solid var(--accent-border); border-radius: 8px; font-size: 12px; color: var(--accent-ink); }
.samebar input { accent-color: var(--accent); width: 14px; height: 14px; }

.correct-form { margin: 0 16px 10px; border: 1px solid var(--accent-border); background: var(--accent-soft); border-radius: 8px; padding: 10px 12px; font-size: 12px; color: var(--accent-ink); }
.correct-form .row { display: flex; gap: 8px; margin-top: 8px; }
.correct-form .fld, .correct-form .floating-field__control { height: 30px; border: 1px solid var(--accent-border); border-radius: 6px; background: var(--surface); padding: 0 8px; font-size: 13px; font-variant-numeric: tabular-nums; }
.correct-form .fld { flex: 0 0 220px; }
.correct-form .floating-field { --floating-inset: 9px; --floating-font: 13px; }
.correct-form .floating-field__control { display: block; width: 100%; }
.value-field { flex: 0 0 min(130px, 40%); }
.reason-field { flex: 1; }

.actions { display: flex; align-items: center; gap: 8px; padding: 10px 16px 14px; border-top: 1px solid var(--border); }
.btn { height: 34px; padding: 0 14px; border-radius: 8px; font-size: 13px; display: inline-flex; align-items: center; gap: 7px; }
.btn kbd { background: var(--surface-2); }
.btn-primary { background: var(--brand-navy); color: var(--text-on-accent); }
.btn-primary:hover { background: var(--brand-navy-hover); }
.btn-primary kbd { background: color-mix(in srgb, var(--text-on-accent) 16%, transparent); color: var(--text-on-accent); border-color: transparent; }
.btn-line { border: 1px solid var(--border-strong); color: var(--text); background: var(--surface); }
.btn-line:hover { background: var(--surface-2); }
.btn-danger { border: 1px solid var(--border-strong); color: var(--seal); background: var(--surface); }
.btn-danger:hover { background: var(--seal-soft); border-color: var(--seal); }
.actions .spacer { flex: 1; }
.hint-keys { font-size: 11px; color: var(--text-faint); display: flex; gap: 8px; align-items: center; }
kbd { display: inline-block; min-width: 20px; text-align: center; padding: 0 5px; font: 600 11px/20px var(--font); font-variant-numeric: tabular-nums; color: var(--text-muted); background: var(--surface); border: 1px solid var(--border-strong); border-bottom-width: 2px; border-radius: 5px; }
</style>
