<template>
  <div class="micro-wrap">
    <div
      class="micro-grid"
      :style="{
        gridTemplateColumns: `var(--course-grid-unit-width, 22px) repeat(${days.length}, minmax(0, 1fr))`,
        gridTemplateRows: `24px repeat(${rows.length}, minmax(31px, auto))`,
      }"
    >
      <div class="grid-corner" :style="{ gridColumn: 1, gridRow: 1 }">{{ $t('campus.table.periodHeader') }}</div>

      <div
        v-for="(d, idx) in days"
        :key="`head-${d}`"
        class="grid-head"
        :class="{ 'is-today': d === todayDow, 'is-last-col': idx === days.length - 1 }"
        :style="{ gridColumn: idx + 2, gridRow: 1 }"
      >
        {{ shortWeekdays[d] }}
      </div>

      <template v-for="(row, rowIndex) in rows" :key="row.unit">
        <div
          class="unit-col tabular"
          :class="{ 'is-last-row': rowIndex === rows.length - 1 }"
          :title="row.label"
          :style="{ gridColumn: 1, gridRow: rowIndex + 2 }"
        >
          {{ row.label }}
        </div>
        <div
          v-for="(d, idx) in days"
          :key="`${row.unit}-${d}`"
          class="empty-cell"
          :class="{
            'is-today': d === todayDow,
            'is-last-col': idx === days.length - 1,
            'is-last-row': rowIndex === rows.length - 1,
          }"
          :style="{ gridColumn: idx + 2, gridRow: rowIndex + 2 }"
        />
      </template>

      <template v-for="(d, idx) in days" :key="`courses-${d}`">
        <button
          v-for="(item, i) in grid[d] || []"
          :key="`${d}-${item.act.courseCode}-${i}`"
          type="button"
          class="course-cell"
          :class="{ 'is-selected': actKey(item.act) === selectedKey }"
          :style="{
            '--c': helpers.colorOf(item.act),
            gridColumn: idx + 2,
            gridRow: `${item.start + 2} / span ${item.span}`,
            marginLeft: `${(item.lane / item.lanes) * 100}%`,
            width: `${100 / item.lanes}%`,
          }"
          :aria-pressed="actKey(item.act) === selectedKey"
          :aria-label="[item.act.courseName, helpers.shortLocation(item.act)].filter(Boolean).join(', ')"
          @click="emit('select', item.act)"
        >
          <span class="course-tile">
            <span class="c-name">{{ item.act.courseName }}</span>
            <span v-if="helpers.shortLocation(item.act)" class="c-room tabular">
              {{ helpers.shortLocation(item.act) }}
            </span>
          </span>
        </button>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
// CourseTableGrid —— 零横滑一屏微缩课程矩阵（22px 节次列 + 5/7 周日等分列，31px 节高）。
// 每格仅显示「2行课名 + 短教室」，点击任意课程格原地展开完整详情。
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import type { CourseActivity } from '@/features/campus/api'

interface GridRow { unit: number; label: string }
interface GridItem { act: CourseActivity; start: number; span: number; lane: number; lanes: number }

const { t } = useI18n()
const shortWeekdays = computed(() => ['', ...[1, 2, 3, 4, 5, 6, 7].map((day) => t(`campus.table.shortW${day}`))])
const browserWeekday = new Date().getDay() || 7
const todayDow = computed(() => props.campusWeekday ?? browserWeekday)

const props = defineProps<{
  campusWeekday?: number
  rows: GridRow[]
  days: number[]
  grid: Record<number, GridItem[]>
  selectedKey: string
  helpers: {
    colorOf: (act: CourseActivity) => string
    shortLocation: (act: CourseActivity) => string
  }
}>()

const emit = defineEmits<{ select: [act: CourseActivity] }>()

function actKey(act: CourseActivity) {
  return `${act.courseCode}-${act.weekday}-${act.startUnit}-${act.endUnit}`
}
</script>

<style scoped>
.micro-wrap {
  width: 100%;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
}
.micro-grid { display: grid; width: 100%; }

.grid-corner,
.grid-head {
  display: flex;
  align-items: center;
  justify-content: center;
  border-right: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text-faint);
  font-size: var(--fs-caption);
  font-weight: 600;
}
.grid-head.is-last-col,
.empty-cell.is-last-col { border-right: 0; }
.grid-head.is-today { color: var(--accent-ink); background: var(--accent-soft); }

.unit-col {
  display: flex;
  align-items: center;
  justify-content: center;
  border-right: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text-faint);
  font-size: 10px;
  font-weight: 600;
}
.empty-cell { min-width: 0; border-right: 1px solid var(--border); border-bottom: 1px solid var(--border); }
.unit-col.is-last-row,
.empty-cell.is-last-row { border-bottom: 0; }
.empty-cell.is-today { background: color-mix(in srgb, var(--accent-soft) 36%, transparent); }

.course-cell {
  position: relative;
  z-index: 1;
  display: flex;
  min-width: 0;
  padding: 1.5px;
  text-align: left;
}
.course-cell:active .course-tile { transform: scale(0.95); }

.course-tile {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 2px;
  width: 100%;
  min-width: 0;
  overflow: hidden;
  padding: 3px 4px;
  border: 1px solid color-mix(in srgb, var(--c, var(--accent)) 28%, var(--border));
  border-radius: var(--radius-chip);
  background: color-mix(in srgb, var(--c, var(--accent)) 10%, var(--surface));
  transition:
    transform var(--fast) var(--ease),
    background-color var(--fast) var(--ease),
    border-color var(--fast) var(--ease),
    box-shadow var(--fast) var(--ease);
}
.course-cell:hover .course-tile { background: color-mix(in srgb, var(--c, var(--accent)) 16%, var(--surface)); }
.course-cell.is-selected .course-tile {
  border-color: var(--c, var(--accent));
  background: color-mix(in srgb, var(--c, var(--accent)) 18%, var(--surface));
  box-shadow: 0 0 0 1px var(--c, var(--accent));
}

.c-name {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1.2;
  color: var(--text);
  overflow-wrap: anywhere;
}
.c-room {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 9px;
  font-weight: 600;
  letter-spacing: -0.02em;
  line-height: 1.2;
  color: var(--data);
}
</style>
