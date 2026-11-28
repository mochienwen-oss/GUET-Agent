<template>
  <section class="sched" :aria-label="$t('campus.desk.scheduleTitle')">
    <div class="sched__bar">
      <div class="sched__status">
        <span v-if="table" class="week-pill tabular">
          {{ currentWeek ? $t('campus.table.weekOnly', { week: currentWeek }) : $t('campus.desk.nonTeachingWeek') }}
        </span>
        <span v-if="table && timeline.summary.status === 'ongoing'" class="state-chip is-live">
          {{ $t('campus.desk.ongoing') }}
        </span>
        <span v-else-if="table && timeline.summary.status === 'next' && timeline.summary.focus" class="state-chip">
          {{ isViewingToday ? $t('campus.desk.nextClass') : $t(`campus.table.w${selectedDay}`) }} · {{ timeline.summary.focus.start }}
        </span>
        <span v-else-if="table && timeline.summary.status === 'done'" class="state-muted">
          {{ $t('campus.desk.doneToday', { n: timeline.summary.count }) }}
        </span>
        <span v-else-if="table" class="state-muted">{{ $t('campus.desk.freeDay') }}</span>
      </div>

      <div class="sched__actions">
        <button v-if="table && !isViewingToday" type="button" class="mini-link" @click="selectedDay = todayDow">
          {{ $t('campus.desk.backToday') }}
        </button>
        <button
          v-else-if="table && (timeline.summary.status === 'done' || timeline.summary.status === 'free')"
          type="button"
          class="mini-link"
          @click="selectedDay = tomorrowDow"
        >
          {{ $t('campus.desk.peekTomorrow') }} →
        </button>
        <button
          type="button"
          class="icon-btn"
          :title="campus.tableSyncing ? $t('campus.table.syncing') : $t('campus.table.sync')"
          :aria-label="campus.tableSyncing ? $t('campus.table.syncing') : $t('campus.table.sync')"
          :disabled="campus.tableSyncing"
          @click="campus.syncTable(table?.semester?.id)"
        >
          <Icon name="refresh" :size="14" :class="{ spinning: campus.tableSyncing }" />
        </button>
      </div>
    </div>

    <p v-if="campus.tableHint" class="sched__hint">
      <span>{{ campus.tableHint }}</span>
      <button type="button" class="mini-link" @click="emit('schoolLogin')">
        {{ $t('campus.desk.loginToSync') }}
      </button>
    </p>

    <template v-if="table">
      <!-- 7 日滑动分段条：真实滑块平滑位移 + 琥珀微点提示有课日 -->
      <div class="days" role="tablist" :aria-label="$t('campus.desk.scheduleTitle')" :style="{ '--day-idx': selectedDay - 1 }">
        <span class="days__thumb" aria-hidden="true" />
        <button
          v-for="d in 7"
          :key="d"
          type="button"
          role="tab"
          class="day"
          :class="{ 'is-selected': selectedDay === d, 'is-today': d === todayDow, 'has-class': weekdayHasCourses(table, viewWeek, d) }"
          :aria-selected="selectedDay === d"
          @click="selectedDay = d"
        >
          <span class="day__label">{{ $t(`campus.table.shortW${d}`) }}</span>
          <span class="day__dot" aria-hidden="true" />
        </button>
      </div>

      <!-- 紧致课程列表：切换星期触发错位淡入，无多余留白 -->
      <ol v-if="timeline.items.length" :key="selectedDay" class="tl">
        <li
          v-for="(item, idx) in timeline.items"
          :key="`${item.act.courseCode}-${item.act.startUnit}-${idx}`"
          class="tl__row"
          :class="'is-' + item.state"
          :style="{ '--i': idx }"
        >
          <div class="tl__time tabular">
            <span class="tl__start">{{ item.start || periodRange(item) }}</span>
            <span v-if="item.end" class="tl__end">{{ item.end }}</span>
          </div>
          <span class="tl__bar" :style="{ background: courseColor(item.act) }" aria-hidden="true" />
          <div class="tl__main">
            <strong class="tl__name">{{ item.act.courseName }}</strong>
            <p class="tl__sub">
              <span v-if="periodRange(item)" class="tabular">{{ periodRange(item) }}</span>
              <span v-if="item.act.teachers?.length"> · {{ item.act.teachers.join($t('campus.table.teacherSep')) }}</span>
            </p>
          </div>
          <span v-if="item.shortLocation || item.location" class="tl__room tabular">
            {{ item.shortLocation || item.location }}
          </span>
        </li>
      </ol>

      <button v-if="table.unplaced?.length" type="button" class="sched__foot-btn" @click="emit('openFull')">
        <span>{{ $t('campus.desk.unplacedNote', { n: table.unplaced.length }) }}</span>
        <Icon name="chevronRight" :size="13" />
      </button>
    </template>

    <div v-else class="sched__empty">
      <p>{{ $t('campus.desk.emptySyncHint') }}</p>
      <div class="sched__empty-actions">
        <button type="button" class="sched__btn" :disabled="campus.tableSyncing" @click="campus.syncTable()">
          {{ campus.tableSyncing ? $t('campus.table.syncing') : $t('campus.table.sync') }}
        </button>
        <button type="button" class="mini-link" @click="emit('schoolLogin')">
          {{ $t('campus.desk.loginToSync') }}
        </button>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
// TodaySchedulePanel —— 紧凑型今日课表小组件：7 日滑动指示器 + 单行 46px 高度节次卡。
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import { useCampusStore } from '@/features/campus/store'
import {
  buildDayTimeline,
  computeCurrentWeek,
  courseColor,
  dayActivities,
  resolveRows,
  todayWeekday,
  weekdayHasCourses,
  type TimelineItem,
} from '@/features/campus/schedule'

const emit = defineEmits<{ openFull: []; schoolLogin: [] }>()
const { t } = useI18n()
const campus = useCampusStore()
const table = computed(() => campus.courseTable)
const rows = computed(() => resolveRows(table.value?.layout))

const todayDow = todayWeekday()
const tomorrowDow = (todayDow % 7) + 1
const selectedDay = ref(todayDow)

const currentMinutes = () => {
  const d = new Date()
  return d.getHours() * 60 + d.getMinutes()
}
const nowMinutes = ref(currentMinutes())
let timer: ReturnType<typeof setInterval> | undefined

onMounted(() => {
  timer = setInterval(() => {
    nowMinutes.value = currentMinutes()
  }, 60000)
})
onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
})

const currentWeek = computed(() => computeCurrentWeek(table.value?.semester?.startDate, table.value?.semester?.endDate))
const viewWeek = computed(() => currentWeek.value || 1)
const isViewingToday = computed(() => selectedDay.value === todayDow)

const timeline = computed(() => {
  const acts = dayActivities(table.value, viewWeek.value, selectedDay.value)
  return buildDayTimeline(acts, rows.value, isViewingToday.value && currentWeek.value > 0, nowMinutes.value)
})

function periodRange(item: TimelineItem): string {
  const a = item.firstLabel || String(item.act.startUnit)
  const b = item.lastLabel || String(item.act.endUnit)
  return a === b ? t('campus.table.unitSingle', { n: a }) : t('campus.table.unitRange', { a, b })
}
</script>

<style scoped>
.sched { display: flex; flex-direction: column; gap: 10px; }
.sched__bar { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); min-height: 28px; }
.sched__status { display: flex; align-items: center; gap: 6px; min-width: 0; flex-wrap: wrap; }
.week-pill { padding: 2px 7px; border-radius: var(--radius-chip); background: var(--data-soft); color: var(--data); font-size: var(--fs-caption); font-weight: 600; }
.state-chip { font-size: var(--fs-footnote); font-weight: 600; color: var(--text); }
.state-chip.is-live { color: var(--seal); }
.state-muted { font-size: var(--fs-footnote); color: var(--text-faint); }

.sched__actions { display: flex; align-items: center; gap: 4px; flex-shrink: 0; }
.mini-link { padding: 4px 6px; border-radius: var(--radius-chip); color: var(--accent-ink); font-size: var(--fs-footnote); font-weight: 500; white-space: nowrap; }
.mini-link:hover { background: var(--accent-soft); }
.icon-btn { display: inline-flex; align-items: center; justify-content: center; width: 30px; height: 30px; border-radius: var(--radius-sm); color: var(--text-faint); }
.icon-btn:hover:not(:disabled) { background: var(--surface-2); color: var(--text); }
.icon-btn:disabled { opacity: 0.5; }
.spinning { animation: ui-spin 0.9s cubic-bezier(0.2, 0.8, 0.2, 1) infinite; }

.sched__hint { display: flex; flex-wrap: wrap; align-items: center; gap: 4px var(--space-2); margin: 0; padding: 6px 10px; border: 1px solid var(--border); border-radius: var(--radius-sm); background: var(--tint-orange); font-size: var(--fs-caption); color: var(--text-muted); }

.days { position: relative; display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); padding: 3px; border-radius: var(--radius-md); background: var(--surface-2); }
.days__thumb { position: absolute; top: 3px; bottom: 3px; left: 3px; width: calc((100% - 6px) / 7); border-radius: var(--radius-sm); background: var(--surface); box-shadow: var(--shadow-xs); pointer-events: none; transform: translateX(calc(var(--day-idx, 0) * 100%)); transition: transform var(--base) var(--ease-sheet); }
.day { position: relative; z-index: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px; height: 34px; border-radius: var(--radius-sm); color: var(--text-faint); font-size: var(--fs-footnote); font-weight: 500; }
.day.is-today .day__label { color: var(--accent-ink); font-weight: 700; }
.day.is-selected { color: var(--text); font-weight: 600; }
.day__dot { width: 3px; height: 3px; border-radius: 50%; background: transparent; transition: background-color var(--fast) var(--ease); }
.day.has-class .day__dot { background: var(--data-fill); }

.tl { display: flex; flex-direction: column; gap: 6px; margin: 0; padding: 0; list-style: none; }
.tl__row { display: grid; grid-template-columns: 40px 3px minmax(0, 1fr) auto; align-items: center; gap: 8px; min-height: 46px; padding: 6px 10px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface); animation: ui-rise var(--base) var(--ease) both; animation-delay: calc(var(--i, 0) * 30ms); }
.tl__row.is-ongoing { border-color: color-mix(in srgb, var(--seal) 38%, var(--border)); background: var(--tint-red); }
.tl__row.is-past { opacity: 0.56; }
.tl__time { display: flex; flex-direction: column; align-items: flex-end; font-size: 11px; line-height: 1.25; }
.tl__start { font-weight: 600; color: var(--text); }
.tl__end { color: var(--text-faint); }
.tl__bar { width: 3px; height: 22px; border-radius: var(--radius-pill); }
.tl__main { min-width: 0; }
.tl__name { display: block; font-size: var(--fs-small); font-weight: 600; line-height: 1.3; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tl__sub { margin: 1px 0 0; font-size: 11px; color: var(--text-faint); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tl__room { flex-shrink: 0; max-width: 96px; overflow: hidden; text-overflow: ellipsis; padding: 2px 6px; border-radius: var(--radius-chip); background: var(--data-soft); color: var(--data); font-size: 11px; font-weight: 600; white-space: nowrap; }

.sched__foot-btn { display: inline-flex; align-items: center; justify-content: space-between; width: 100%; padding: 6px 8px; border-radius: var(--radius-sm); color: var(--text-faint); font-size: var(--fs-caption); }
.sched__foot-btn:hover { background: var(--surface-2); color: var(--accent-ink); }

.sched__empty { padding: var(--space-3); border: 1px dashed var(--border-strong); border-radius: var(--radius-md); background: var(--surface); }
.sched__empty p { margin: 0; font-size: var(--fs-footnote); line-height: 1.5; color: var(--text-muted); }
.sched__empty-actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin-top: var(--space-2); }
.sched__btn { padding: 5px 12px; border: 1px solid var(--border-strong); border-radius: var(--radius-sm); background: var(--surface); font-size: var(--fs-footnote); font-weight: 500; color: var(--text); }
.sched__btn:hover:not(:disabled) { border-color: var(--accent-border); background: var(--accent-soft); color: var(--accent-ink); }
</style>
