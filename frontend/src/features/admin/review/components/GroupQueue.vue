<template>
  <div class="gq">
    <p v-if="!groups.length" class="gq-empty">{{ $t('adminReview.queue.empty') }}</p>

    <article
      v-for="(g, gi) in groups"
      :key="g.kind"
      class="gcard"
      :class="{ high: g.high > 0 }"
      :style="{ animationDelay: Math.min(gi, 8) * 35 + 'ms' }"
    >
      <header class="ghead" @click="toggle(g.kind)">
        <span class="gkind" :class="{ mid: !g.high }">{{ label(g.kind) }}</span>
        <span class="gcount num">{{ g.items.length }}</span>
        <span class="gsev">
          <template v-if="g.high"><i class="dot high" />{{ $t('adminReview.group.high', { n: g.high }) }}</template>
          <template v-if="g.mid"><i class="dot mid" />{{ $t('adminReview.group.mid', { n: g.mid }) }}</template>
        </span>
        <span class="gsample">{{ g.sample }}</span>
        <Icon class="gcaret" :class="{ open: opened.has(g.kind) }" name="chevronDown" :size="15" />
      </header>

      <div v-if="opened.has(g.kind)" class="glist">
        <button v-for="it in g.items" :key="keyOf(it)" class="grow" @click="$emit('inspect', it)">
          <span class="gsevtag" :class="it.severity">{{ it.severity === 'high' ? $t('adminReview.severity.high') : $t('adminReview.severity.mid') }}</span>
          <span class="gid">{{ ident(it) }}</span>
          <span class="greason">{{ it.human_reason }}</span>
          <span class="ggo">{{ $t('adminReview.group.inspectOne') }}<Icon name="chevronRight" :size="13" /></span>
        </button>
      </div>

      <footer class="gactions">
        <button class="gbtn verify" @click="ask('verify', g)">
          <Icon name="check" :size="14" />{{ $t('adminReview.group.verifyAllCount', { n: g.items.length }) }}
        </button>
        <button class="gbtn reject" @click="ask('reject', g)">
          <Icon name="trash" :size="14" />{{ $t('adminReview.group.rejectAll') }}
        </button>
        <span v-if="g.high" class="ghint">{{ $t('adminReview.group.highHint', { n: g.high }) }}</span>
        <span v-else class="ghint ok">{{ $t('adminReview.group.safeHint') }}</span>
      </footer>
    </article>

    <!-- 批量裁决确认：数量 + 高危警示 + 剔除理由，落子无悔前先看清楚 -->
    <div v-if="asking" class="gq-overlay" @click.self="asking = null">
      <div class="gq-modal" :class="asking.action" role="dialog" aria-modal="true">
        <h3>{{ asking.action === 'verify' ? $t('adminReview.group.verifyAll') : $t('adminReview.group.rejectAll') }} · {{ label(asking.group.kind) }}</h3>
        <p class="gm-num">
          {{ $t('adminReview.group.total', { n: asking.group.items.length }) }}<template v-if="asking.group.high">{{ $t('adminReview.group.ofWhichHigh', { n: asking.group.high }) }}</template>

        </p>
        <p v-if="asking.action === 'verify'" class="gm-warn">
          {{ $t('adminReview.group.verifyWarn') }}
        </p>
        <p v-else class="gm-warn danger">{{ $t('adminReview.group.rejectWarn') }}</p>
        <label v-if="asking.action === 'reject'" class="gm-reason-field floating-field floating-field--multiline">
          <textarea v-model="asking.reason" class="gm-reason floating-field__control" rows="2" placeholder=" " />
          <span class="floating-field__label">{{ $t('adminReview.group.reasonPlaceholder') }}</span>
        </label>
        <div class="gm-actions">
          <button class="gbtn cancel" @click="asking = null">{{ $t('common.action.cancel') }}</button>
          <button class="gbtn" :class="asking.action === 'verify' ? 'verify' : 'reject-solid'" @click="confirmAsk">
            {{ asking.action === 'verify' ? $t('adminReview.group.confirmCount', { n: asking.group.items.length }) : $t('adminReview.group.rejectItems', { n: asking.group.items.length }) }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import Icon from '@/components/common/Icon.vue'
import { useI18n } from 'vue-i18n'
import { type QueueItem, type ReviewAction } from '@/features/admin/review/api'

const props = defineProps<{ items: QueueItem[] }>()
const emit = defineEmits<{
  'decide-batch': [action: ReviewAction, items: QueueItem[], reason: string]
  inspect: [item: QueueItem]
}>()

const { t, te } = useI18n()

/** 信号 kind → 本地化标签（缺失时回退原始 kind） */
const kindLabelText = (kind: string) => {
  const key = `adminReview.kind.${kind.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase())}`
  return te(key) ? t(key) : kind
}

interface Group {
  kind: string
  items: QueueItem[]
  high: number
  mid: number
  sample: string
}

const opened = reactive(new Set<string>())
const asking = ref<{ action: ReviewAction; group: Group; reason: string } | null>(null)

/** 高危多的组排前；同危按数量降序 —— 先处理最需要注意的。 */
const groups = computed<Group[]>(() => {
  const map = new Map<string, Group>()
  for (const it of props.items) {
    let g = map.get(it.kind)
    if (!g) {
      g = { kind: it.kind, items: [], high: 0, mid: 0, sample: it.human_reason }
      map.set(it.kind, g)
    }
    g.items.push(it)
    if (it.severity === 'high') g.high += 1
    else g.mid += 1
  }
  return [...map.values()].sort((a, b) => (b.high - a.high) || (b.items.length - a.items.length))
})

const label = (kind: string) => kindLabelText(kind)
const keyOf = (it: QueueItem) => it.pk != null ? `pk:${it.pk}` : `sha:${it.chunk_sha256}`
function ident(it: QueueItem): string {
  if (it.pk != null) return `${it.table ?? 'row'} #${it.pk}`
  return t('adminReview.ident.chunk', { n: (it.chunk_index ?? 0) + 1 })
}
function toggle(kind: string) {
  if (opened.has(kind)) opened.delete(kind)
  else opened.add(kind)
}
function ask(action: ReviewAction, group: Group) {
  asking.value = { action, group, reason: '' }
}
function confirmAsk() {
  const a = asking.value
  if (!a) return
  emit('decide-batch', a.action, a.group.items, a.reason)
  asking.value = null
}
</script>

<style scoped>
.gq { display: flex; flex-direction: column; gap: 10px; }
.gq-empty { font-size: 13px; color: var(--text-faint); padding: 32px 16px; text-align: center; }

.gcard {
  background: var(--surface);
  border: 1px solid var(--border);
  border-left: 3px solid var(--data-fill);
  border-radius: 12px;
  overflow: hidden;
  animation: gq-in var(--base) var(--ease) both;
}
.gcard.high { border-left-color: var(--seal); }
@keyframes gq-in {
  from { opacity: 0; transform: translateY(6px); }
  to { opacity: 1; transform: none; }
}
@media (prefers-reduced-motion: reduce) {
  .gcard { animation: none; }
}

.ghead { display: flex; align-items: center; gap: 9px; padding: 11px 14px; cursor: pointer; }
.ghead:hover { background: var(--surface-2); }
.gkind { font-size: 12px; font-weight: 600; color: var(--seal); background: var(--seal-soft); border-radius: 5px; padding: 1px 9px; flex-shrink: 0; }
.gkind.mid { color: var(--data); background: var(--data-soft); }
.gcount { font-size: 15px; font-weight: 700; color: var(--text); font-variant-numeric: tabular-nums; }
.gsev { display: inline-flex; align-items: center; gap: 5px; font-size: 11px; color: var(--text-faint); flex-shrink: 0; }
.dot { width: 6px; height: 6px; border-radius: 50%; display: inline-block; margin-left: 4px; }
.dot.high { background: var(--seal); }
.dot.mid { background: var(--data-fill); }
.gsample { flex: 1; min-width: 0; font-size: 12px; color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.gcaret { color: var(--text-faint); transition: transform var(--fast) var(--ease); flex-shrink: 0; }
.gcaret.open { transform: rotate(180deg); }

.glist { border-top: 1px dashed var(--border); max-height: 260px; overflow-y: auto; }
.grow { width: 100%; display: flex; align-items: center; gap: 8px; padding: 7px 14px; font-size: 12px; color: var(--text-muted); border-bottom: 1px dashed var(--border); text-align: left; }
.grow:last-child { border-bottom: none; }
.grow:hover { background: var(--surface-2); color: var(--text); }
.gsevtag { flex-shrink: 0; width: 20px; height: 20px; border-radius: 5px; display: inline-flex; align-items: center; justify-content: center; font-size: 10.5px; font-weight: 700; }
.gsevtag.high { color: var(--seal); background: var(--seal-soft); }
.gsevtag.mid { color: var(--data); background: var(--data-soft); }
.gid { flex-shrink: 0; font-family: ui-monospace, Consolas, monospace; font-size: 11px; color: var(--text-faint); }
.greason { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ggo { flex-shrink: 0; display: inline-flex; align-items: center; gap: 2px; font-size: 11px; color: var(--accent-ink); opacity: 0; transition: opacity var(--fast) var(--ease); }
.grow:hover .ggo { opacity: 1; }

.gactions { display: flex; align-items: center; gap: 8px; padding: 9px 14px; border-top: 1px solid var(--border); background: var(--surface-2); }
.gbtn { height: 30px; padding: 0 13px; border-radius: 7px; font-size: 12.5px; font-family: var(--font); display: inline-flex; align-items: center; gap: 6px; border: 1px solid transparent; transition: background var(--fast) var(--ease), border-color var(--fast) var(--ease); }
.gbtn.verify { background: var(--brand-navy); color: var(--text-on-accent); }
.gbtn.verify:hover { background: var(--brand-navy-hover); }
.gbtn.reject { border-color: var(--border-strong); color: var(--seal); background: var(--surface); }
.gbtn.reject:hover { background: var(--seal-soft); border-color: var(--seal); }
.gbtn.cancel { border-color: var(--border-strong); color: var(--text-muted); background: var(--surface); }
.gbtn.cancel:hover { background: var(--surface-2); }
.gbtn.reject-solid { background: var(--seal); color: var(--text-on-accent); }
.gbtn.reject-solid:hover { background: var(--danger); }
.ghint { margin-left: auto; font-size: 11px; color: var(--data); }
.ghint.ok { color: var(--text-faint); }

.gq-overlay { position: fixed; inset: 0; z-index: var(--z-modal); display: flex; align-items: center; justify-content: center; padding: 24px; background: rgb(15 23 42 / 30%); }
.gq-modal { width: min(440px, 100%); background: var(--surface); border: 1px solid var(--border-strong); border-radius: 14px; box-shadow: var(--shadow-lg); padding: 18px 20px; animation: gq-pop var(--fast) var(--ease); }
@keyframes gq-pop {
  from { opacity: 0; transform: translateY(8px) scale(0.98); }
  to { opacity: 1; transform: none; }
}
.gq-modal h3 { font-size: 15px; font-weight: 600; }
.gm-num { font-size: 13px; color: var(--text-muted); margin-top: 8px; }
.gm-num b { color: var(--text); font-size: 15px; }
.gm-num b.high { color: var(--seal); }
.gm-warn { font-size: 12px; line-height: 1.7; color: var(--data); background: var(--tint-orange); border: 1px solid var(--data-fill); border-radius: 8px; padding: 8px 11px; margin-top: 10px; }
.gm-warn.danger { color: var(--seal); background: var(--tint-red); border-color: var(--seal); }
.gm-reason-field { margin-top: 10px; --floating-bg: var(--surface-2); --floating-inset: 11px; --floating-font: 13px; }
.gm-reason { display: block; width: 100%; border: 1px solid var(--border-strong); border-radius: 8px; background: var(--surface-2); padding: 8px 10px; font-size: 12.5px; font-family: var(--font); color: var(--text); resize: vertical; }
.gm-reason:focus { outline: none; border-color: var(--accent-border); }
.gm-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 14px; }

.glist::-webkit-scrollbar { width: 8px; }
.glist::-webkit-scrollbar-track { background: transparent; }
.glist::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 4px; }
.glist::-webkit-scrollbar-thumb:hover { background: var(--accent-border); }
</style>
