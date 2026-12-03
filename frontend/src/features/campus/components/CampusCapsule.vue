<template>
  <div class="cap" :class="{ 'is-open': ui.campusSheetOpen }">
    <button
      type="button"
      class="cap__sched"
      :class="'is-' + capsule.tone"
      :aria-expanded="ui.campusSheetOpen && ui.campusSheetTab !== 'portal'"
      :aria-label="$t('campus.desk.openDesk')"
      @click="ui.toggleCampusSheet('today')"
    >
      <span class="cap__dot" :class="{ 'live-dot': capsule.tone === 'ongoing' }" aria-hidden="true" />
      <Transition name="cap-swap" mode="out-in">
        <span :key="capsule.key" class="cap__label">{{ capsule.label }}</span>
      </Transition>
      <span v-if="capsule.room" class="cap__room tabular">{{ capsule.room }}</span>
    </button>

    <span class="cap__sep" aria-hidden="true" />

    <button
      type="button"
      class="cap__bell"
      :class="{ 'is-active': ui.campusSheetOpen && ui.campusSheetTab === 'portal' }"
      :aria-label="$t('campus.desk.tabPortal')"
      :title="$t('portal.title')"
      @click="ui.toggleCampusSheet('portal')"
    >
      <Icon name="bell" :size="15" />
      <span v-if="portal.badge > 0" class="cap__badge tabular">
        {{ portal.badge > 99 ? '99+' : portal.badge }}
      </span>
    </button>
  </div>
</template>

<script setup lang="ts">
// CampusCapsule —— 顶栏右侧 34px 灵动课表/待办胶囊。
// 用极小占用实时显示「上课中 / 下一节 / 明日首节」+ 待办未读数，点击即出弹层。
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import { useCampusStore } from '@/features/campus/store'
import { usePortalStore } from '@/features/campus/portal/store'
import { useUiStore } from '@/stores/ui'
import {
  buildDayTimeline,
  computeCurrentWeek,
  dayActivities,
  firstCourseOnDay,
  resolveRows,
  todayWeekday,
} from '@/features/campus/schedule'

const { t } = useI18n()
const campus = useCampusStore()
const portal = usePortalStore()
const ui = useUiStore()

const nowMinutes = ref(0)
function updateNow() {
  const d = new Date()
  nowMinutes.value = d.getHours() * 60 + d.getMinutes()
}

let timer: ReturnType<typeof setInterval> | undefined
onMounted(() => {
  updateNow()
  timer = setInterval(updateNow, 60000)
})
onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
})

const capsule = computed(() => {
  const table = campus.courseTable
  if (!table) {
    return { tone: 'idle', key: 'empty', label: t('campus.desk.capsuleIdle'), room: '' }
  }
  const rows = resolveRows(table.layout)
  const currentWeek = computeCurrentWeek(table.semester?.startDate, table.semester?.endDate)
  const viewWeek = currentWeek || 1
  const dow = todayWeekday()
  const todayTl = buildDayTimeline(dayActivities(table, viewWeek, dow), rows, currentWeek > 0, nowMinutes.value)

  if (todayTl.summary.status === 'ongoing' && todayTl.summary.focus) {
    const f = todayTl.summary.focus
    return {
      tone: 'ongoing',
      key: `on-${f.act.courseName}-${f.start}`,
      label: `${t('campus.desk.ongoing')} · ${f.act.courseName}`,
      room: f.shortLocation,
    }
  }
  if (todayTl.summary.status === 'next' && todayTl.summary.focus) {
    const f = todayTl.summary.focus
    return {
      tone: 'next',
      key: `nx-${f.act.courseName}-${f.start}`,
      label: `${f.start} ${f.act.courseName}`,
      room: f.shortLocation,
    }
  }
  const tomorrowDow = (dow % 7) + 1
  const tomorrowWeek = dow === 7 ? Math.min(viewWeek + 1, 20) : viewWeek
  const tmr = firstCourseOnDay(table, rows, tomorrowWeek, tomorrowDow)
  if (tmr) {
    return {
      tone: 'idle',
      key: `tmr-${tmr.act.courseName}-${tmr.start}`,
      label: `${t('campus.desk.tomorrowShort')} ${tmr.start} ${tmr.act.courseName}`,
      room: tmr.shortLocation,
    }
  }
  if (currentWeek > 0) {
    return { tone: 'idle', key: `wk-${currentWeek}`, label: t('campus.table.weekOnly', { week: currentWeek }), room: '' }
  }
  return { tone: 'idle', key: 'idle', label: t('campus.desk.capsuleIdle'), room: '' }
})
</script>

<style scoped>
.cap {
  display: inline-flex;
  align-items: center;
  height: 34px;
  max-width: 100%;
  padding: 2px;
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  background: var(--surface-2);
  box-shadow: var(--shadow-xs);
  transition:
    border-color var(--fast) var(--ease),
    background-color var(--fast) var(--ease),
    box-shadow var(--fast) var(--ease);
}
.cap.is-open {
  border-color: var(--accent-border);
  background: var(--surface);
  box-shadow: var(--shadow-md);
}

.cap__sched {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 100%;
  min-width: 0;
  max-width: 240px;
  padding: 0 10px 0 9px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-footnote);
  color: var(--text);
}
.cap__sched:hover {
  background: var(--surface);
}

.cap__dot {
  width: 7px;
  height: 7px;
  flex-shrink: 0;
  border-radius: 50%;
  background: var(--text-faint);
}
.cap__sched.is-ongoing .cap__dot {
  background: var(--seal);
}
.cap__sched.is-next .cap__dot {
  background: var(--data-fill);
}

.cap__label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
}
.cap__room {
  flex-shrink: 0;
  font-size: var(--fs-caption);
  font-weight: 600;
  color: var(--data);
}

.cap__sep {
  width: 1px;
  height: 16px;
  flex-shrink: 0;
  background: var(--border-strong);
}

.cap__bell {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  flex-shrink: 0;
  border-radius: var(--radius-pill);
  color: var(--text-muted);
}
.cap__bell:hover,
.cap__bell.is-active {
  background: var(--surface);
  color: var(--accent-ink);
}

.cap__badge {
  position: absolute;
  top: 1px;
  right: 1px;
  min-width: 14px;
  height: 14px;
  padding: 0 3px;
  border-radius: var(--radius-pill);
  background: var(--seal);
  color: var(--text-on-accent);
  font-size: 9px;
  font-weight: 700;
  line-height: 14px;
  text-align: center;
}

.cap-swap-enter-active,
.cap-swap-leave-active {
  transition: opacity var(--fast) var(--ease), transform var(--fast) var(--ease);
}
.cap-swap-enter-from {
  opacity: 0;
  transform: translateY(4px);
}
.cap-swap-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}

@media (max-width: 600px) {
  .cap__sched {
    max-width: 156px;
    padding: 0 8px;
  }
  .cap__room {
    display: none;
  }
}
@media (max-width: 380px) {
  .cap__sched {
    max-width: 128px;
  }
}
</style>
