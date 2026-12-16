<template>
  <div class="tb">
    <div class="stepper">
      <button
        type="button"
        class="step-btn"
        :disabled="!maxWeek || week <= 1"
        :aria-label="$t('campus.table.weekPrev')"
        :title="$t('campus.table.weekPrev')"
        @click="emit('shift', -1)"
      >
        <Icon name="chevronLeft" :size="14" />
      </button>
      <slot name="week" :week="week" :max-week="maxWeek"><span class="week-label tabular">
        {{ maxWeek ? $t('campus.table.weekOf', { week, total: maxWeek }) : $t('campus.table.weekOnly', { week }) }}
      </span></slot>
      <button
        type="button"
        class="step-btn"
        :disabled="!maxWeek || week >= maxWeek"
        :aria-label="$t('campus.table.weekNext')"
        :title="$t('campus.table.weekNext')"
        @click="emit('shift', 1)"
      >
        <Icon name="chevronRight" :size="14" />
      </button>
    </div>

    <div class="tb__right">
      <button
        v-if="week !== currentWeek && currentWeek > 0"
        type="button"
        class="chip-btn chip-btn--active"
        @click="emit('reset')"
      >
        {{ $t('campus.table.weekNow') }}
      </button>

      <button
        type="button"
        class="chip-btn"
        :class="{ 'chip-btn--active': showWeekend }"
        :aria-pressed="showWeekend"
        @click="emit('toggleWeekend')"
      >
        {{ $t('campus.table.weekend') }}
      </button>

      <select
        v-if="semesters?.length"
        class="sem-select"
        :id="semesterSelectId"
        :value="semesterId"
        :disabled="syncing"
        :aria-label="$t('campus.table.semesterAria')"
        @change="onSelect"
      >
        <option v-for="s in semesters" :key="s.id" :value="s.id">{{ s.nameZh }}</option>
      </select>

      <button
        type="button"
        class="step-btn"
        :id="syncId"
        :disabled="syncing"
        :title="syncing ? $t('campus.table.syncing') : $t('campus.table.sync')"
        :aria-label="syncing ? $t('campus.table.syncing') : $t('campus.table.sync')"
        @click="emit('sync')"
      >
        <Icon name="refresh" :size="13" :class="{ spinning: syncing }" />
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
// CourseTableToolbar —— 紧凑单行周次控制器：周步进 + 回本周 + 周末开关 + 学期选择 + 同步。
import Icon from '@/components/common/Icon.vue'
import type { CourseSemester } from '@/features/campus/api'

const props = defineProps<{
  week: number
  maxWeek: number
  currentWeek: number
  showWeekend: boolean
  syncing: boolean
  syncId?: string
  semesterId?: number
  semesterSelectId?: string
  semesters?: CourseSemester[]
}>()

const emit = defineEmits<{
  shift: [delta: number]
  reset: []
  toggleWeekend: []
  sync: []
  changeSemester: [id: number]
}>()

function onSelect(e: Event) {
  const select = e.target as HTMLSelectElement
  const val = Number(select.value)
  if (props.semesterSelectId && props.semesterId !== undefined) select.value = String(props.semesterId)
  if (Number.isFinite(val) && val !== props.semesterId) emit('changeSemester', val)
}
</script>

<style scoped>
.tb { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px; }
.stepper { display: inline-flex; align-items: center; gap: 2px; padding: 2px; border-radius: var(--radius-md); background: var(--surface-2); }
.step-btn { display: inline-flex; align-items: center; justify-content: center; width: 28px; height: 28px; border-radius: var(--radius-sm); color: var(--text-muted); }
.step-btn:hover:not(:disabled) { background: var(--surface); color: var(--text); }
.step-btn:disabled { opacity: 0.4; }
.week-label { padding: 0 6px; font-size: var(--fs-footnote); font-weight: 600; color: var(--text); white-space: nowrap; }

.tb__right { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }
.chip-btn { height: 28px; padding: 0 8px; border: 1px solid var(--border); border-radius: var(--radius-sm); background: var(--surface); color: var(--text-muted); font-size: var(--fs-caption); font-weight: 500; white-space: nowrap; }
.chip-btn:hover { border-color: var(--border-strong); color: var(--text); }
.chip-btn--active { border-color: var(--accent-border); background: var(--accent-soft); color: var(--accent-ink); font-weight: 600; }

.sem-select {
  max-width: 100%;
  height: 28px;
  padding: 0 8px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface);
  color: var(--text-muted);
  font-size: var(--fs-caption);
  line-height: 26px;
  cursor: pointer;
}
.spinning { animation: ui-spin 0.9s cubic-bezier(0.2, 0.8, 0.2, 1) infinite; }
</style>
