<template>
  <div class="course-card">
    <p v-if="campus.tableHint" class="course-hint">{{ campus.tableHint }}</p>

    <template v-if="table">
      <CourseTableToolbar
        :week="viewWeek"
        :max-week="maxWeek"
        :current-week="currentWeek"
        :show-weekend="showWeekend"
        :syncing="campus.tableSyncing"
        :semester-id="table.semester?.id"
        :semesters="table.semesters"
        @shift="shiftWeek"
        @reset="backToThis"
        @toggle-weekend="showWeekend = !showWeekend"
        @sync="campus.syncTable(table.semester?.id)"
        @change-semester="changeSemester"
      />

      <!-- 点选任意课程格原地展开详细课程卡片（grid-template-rows 0fr -> 1fr 平滑折叠） -->
      <div class="collapse-grid" :class="{ 'is-open': !!selectedAct }">
        <div class="collapse-grid__inner">
          <div v-if="selectedAct" class="inspector">
            <div class="inspector__head">
              <span class="inspector__dot" :style="{ background: courseColor(selectedAct) }" />
              <strong class="inspector__title">{{ selectedAct.courseName }}</strong>
              <button
                type="button"
                class="inspector__close"
                :aria-label="$t('common.action.close')"
                @click="selectedAct = null"
              >
                <Icon name="close" :size="13" />
              </button>
            </div>
            <p class="inspector__meta tabular">
              <span>{{ $t(`campus.table.w${selectedAct.weekday}`) }}</span>
              <span v-if="courseTime(selectedAct)"> · {{ courseTime(selectedAct) }}</span>
              <span v-if="selectedRange(selectedAct)"> ({{ selectedRange(selectedAct) }})</span>
              <span v-if="courseLocation(selectedAct)" class="inspector__room"> · {{ courseLocation(selectedAct) }}</span>
            </p>
            <p v-if="selectedAct.teachers?.length || selectedAct.weeksStr" class="inspector__sub tabular">
              <span v-if="selectedAct.teachers?.length">{{ selectedAct.teachers.join($t('campus.table.teacherSep')) }}</span>
              <span v-if="selectedAct.teachers?.length && selectedAct.weeksStr"> · </span>
              <span v-if="selectedAct.weeksStr">{{ formatWeeks(selectedAct.weeksStr) }}</span>
            </p>
          </div>
        </div>
      </div>

      <CourseTableGrid
        :rows="rows"
        :days="days"
        :grid="grid"
        :selected-key="selectedKey"
        :helpers="gridHelpers"
        @select="onSelectCourse"
      />

      <p v-if="!selectedAct && hasAnyCourse" class="tap-hint">{{ $t('campus.table.tapHint') }}</p>
      <p v-if="!hasAnyCourse && !hiddenPeriodCourses.length" class="course-empty">
        {{ $t('campus.table.noCourse', { week: viewWeek }) }}
      </p>

      <details v-if="extraCount > 0" class="more-notes">
        <summary class="more-notes__summary tabular">{{ $t('campus.desk.moreNotes', { n: extraCount }) }}</summary>
        <div class="more-notes__body">
          <p v-for="(act, i) in hiddenPeriodCourses" :key="`hp-${i}`">
            {{ act.courseName }}
            <template v-if="courseTime(act)"> · {{ courseTime(act) }}</template>
            <template v-if="courseLocation(act)"> · {{ courseLocation(act) }}</template>
          </p>
          <p v-for="(item, i) in table.courseRemarks || []" :key="`rm-${i}`">
            {{ $t('campus.table.remarkLine', { name: item.courseName, text: item.remark }) }}
          </p>
          <p v-for="item in table.unplaced || []" :key="item.lessonId" class="tabular">
            {{ item.name }}<template v-if="item.code"> · {{ item.code }}</template>
          </p>
        </div>
      </details>
    </template>

    <div v-else class="course-empty-box">
      <p>{{ $t('campus.desk.emptySyncHint') }}</p>
      <p class="course-empty-hint">{{ $t('campus.table.hint') }}</p>
    </div>
  </div>
</template>

<script setup lang="ts">
// CourseTableCard —— 一屏微缩课表容器：工具条 + 零抖动点选详情条 + 零横滑周矩阵 + 折叠补充备注。
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import CourseTableToolbar from '@/features/campus/components/CourseTableToolbar.vue'
import CourseTableGrid from '@/features/campus/components/CourseTableGrid.vue'
import { useCampusStore } from '@/features/campus/store'
import type { CourseActivity } from '@/features/campus/api'
import {
  computeCurrentWeek,
  computeMaxWeek,
  courseColor,
  courseLocation,
  courseTimeInfo,
  hasWeekendCourses,
  isActivityInWeek,
  resolveRows,
  shortCourseLocation,
} from '@/features/campus/schedule'

const { t } = useI18n()
const campus = useCampusStore()
const table = computed(() => campus.courseTable)

const rows = computed(() => resolveRows(table.value?.layout))
const maxWeek = computed(() => computeMaxWeek(table.value?.semester?.startDate, table.value?.semester?.endDate))
const currentWeek = computed(() => computeCurrentWeek(table.value?.semester?.startDate, table.value?.semester?.endDate))

const viewWeek = ref(1)
const showWeekend = ref(false)
const selectedAct = ref<CourseActivity | null>(null)

watch(currentWeek, (week) => { if (week) viewWeek.value = week }, { immediate: true })
watch(() => table.value?.semester?.id, () => { viewWeek.value = currentWeek.value || 1; selectedAct.value = null })
watch([viewWeek, table], () => {
  showWeekend.value = hasWeekendCourses(table.value, viewWeek.value)
  selectedAct.value = null
}, { immediate: true })

const days = computed(() => (showWeekend.value ? [1, 2, 3, 4, 5, 6, 7] : [1, 2, 3, 4, 5]))
function shiftWeek(delta: number) {
  viewWeek.value = Math.min(maxWeek.value, Math.max(1, viewWeek.value + delta))
}
function backToThis() { if (currentWeek.value) viewWeek.value = currentWeek.value }

interface GridItem { act: CourseActivity; start: number; span: number; lane: number; lanes: number }

const grid = computed(() => {
  const result: Record<number, GridItem[]> = {}
  for (const act of (table.value?.activities ?? []).filter((a) => isActivityInWeek(a, viewWeek.value))) {
    const start = rows.value.findIndex((row) => row.unit >= act.startUnit && row.unit <= act.endUnit)
    let end = rows.value.length - 1
    while (end >= 0 && (rows.value[end].unit < act.startUnit || rows.value[end].unit > act.endUnit)) end--
    if (act.weekday < 1 || act.weekday > 7 || start < 0 || end < start) continue
    ;(result[act.weekday] ||= []).push({ act, start, span: end - start + 1, lane: 0, lanes: 1 })
  }
  for (const items of Object.values(result)) {
    items.sort((a, b) => a.start - b.start || b.span - a.span)
    let group: GridItem[] = []
    let groupEnd = -1
    const finishGroup = () => {
      const laneEnds: number[] = []
      for (const item of group) {
        let lane = laneEnds.findIndex((end) => end <= item.start)
        if (lane < 0) lane = laneEnds.length
        laneEnds[lane] = item.start + item.span
        item.lane = lane
      }
      for (const item of group) item.lanes = laneEnds.length
    }
    for (const item of items) {
      if (group.length && item.start >= groupEnd) { finishGroup(); group = []; groupEnd = -1 }
      group.push(item)
      groupEnd = Math.max(groupEnd, item.start + item.span)
    }
    finishGroup()
  }
  return result
})

const hiddenPeriodCourses = computed(() => (table.value?.activities ?? []).filter((act) =>
  isActivityInWeek(act, viewWeek.value) && !rows.value.some((row) => row.unit >= act.startUnit && row.unit <= act.endUnit)))
const hasAnyCourse = computed(() => Object.values(grid.value).some((items) => items.length > 0))
const extraCount = computed(() =>
  hiddenPeriodCourses.value.length + (table.value?.courseRemarks?.length ?? 0) + (table.value?.unplaced?.length ?? 0))

const selectedKey = computed(() => (selectedAct.value ? actKey(selectedAct.value) : ''))
function actKey(act: CourseActivity) { return `${act.courseCode}-${act.weekday}-${act.startUnit}-${act.endUnit}` }
function onSelectCourse(act: CourseActivity) {
  selectedAct.value = selectedAct.value && actKey(selectedAct.value) === actKey(act) ? null : act
}
function selectedRange(act: CourseActivity) {
  const info = courseTimeInfo(act, rows.value)
  const a = info.firstLabel || String(act.startUnit)
  const b = info.lastLabel || String(act.endUnit)
  return a === b ? t('campus.table.unitSingle', { n: a }) : t('campus.table.unitRange', { a, b })
}
function formatWeeks(value: string) {
  const text = value.trim()
  const suffix = t('campus.table.weekSuffix')
  if (!text || text.includes(suffix)) return text
  return /[)）]$/.test(text) ? text.replace(/([)）])$/, `${suffix}$1`) : `${text}${suffix}`
}
function courseTime(act: CourseActivity) { return courseTimeInfo(act, rows.value).rangeText }
async function changeSemester(selected: number) {
  if (Number.isFinite(selected) && selected !== table.value?.semester.id) {
    await campus.syncTable(selected)
  }
}

const gridHelpers = { colorOf: courseColor, shortLocation: shortCourseLocation }
</script>

<style scoped>
.course-card { display: flex; flex-direction: column; gap: 8px; }
.course-hint { margin: 0; font-size: var(--fs-caption); color: var(--danger); }

.inspector { padding: 8px 10px; border: 1px solid var(--accent-border); border-radius: var(--radius-md); background: var(--accent-soft); }
.inspector__head { display: flex; align-items: center; gap: 6px; }
.inspector__dot { width: 8px; height: 8px; flex-shrink: 0; border-radius: 50%; }
.inspector__title { flex: 1; min-width: 0; font-size: var(--fs-small); font-weight: 600; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.inspector__close { display: inline-flex; align-items: center; justify-content: center; width: 24px; height: 24px; border-radius: var(--radius-chip); color: var(--text-muted); }
.inspector__close:hover { background: var(--surface); color: var(--text); }
.inspector__meta { margin: 3px 0 0 14px; font-size: var(--fs-caption); color: var(--text-muted); }
.inspector__room { color: var(--data); font-weight: 600; }
.inspector__sub { margin: 2px 0 0 14px; font-size: 11px; color: var(--text-faint); }

.tap-hint { margin: 0; text-align: center; font-size: 11px; color: var(--text-faint); }
.course-empty { margin: 4px 0 0; text-align: center; font-size: var(--fs-footnote); color: var(--text-faint); }

.more-notes { border: 1px solid var(--border); border-radius: var(--radius-sm); background: var(--surface-2); padding: 6px 10px; font-size: var(--fs-caption); color: var(--text-muted); }
.more-notes__summary { cursor: pointer; font-weight: 500; }
.more-notes__body { display: flex; flex-direction: column; gap: 4px; margin-top: 6px; padding-top: 6px; border-top: 1px solid var(--border); }
.more-notes__body p { margin: 0; line-height: 1.45; }

.course-empty-box { padding: var(--space-4); border: 1px dashed var(--border-strong); border-radius: var(--radius-md); background: var(--surface-2); text-align: center; }
.course-empty-box p { margin: 0; font-size: var(--fs-footnote); color: var(--text-muted); }
.course-empty-hint { margin-top: 4px; color: var(--text-faint); }
</style>
