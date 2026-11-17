<template>
  <div class="course-card">
    <div class="course-head">
      <div class="course-title">
        <Icon name="table" :size="16" />
        <strong>我的课表</strong>
        <select v-if="table?.semesters?.length" class="course-sem" :value="table.semester.id"
                :disabled="campus.tableSyncing" aria-label="选择学期" @change="changeSemester">
          <option v-for="semester in table.semesters" :key="semester.id" :value="semester.id">{{ semester.nameZh }}</option>
        </select>
        <span v-else-if="table?.semester?.nameZh" class="course-sem">{{ table.semester.nameZh }}</span>
      </div>
      <button class="course-sync" type="button" :disabled="campus.tableSyncing" @click="campus.syncTable(table?.semester?.id)">
        <Icon name="refresh" :size="14" :class="{ spinning: campus.tableSyncing }" />
        <span>{{ campus.tableSyncing ? '同步中…' : '同步' }}</span>
      </button>
    </div>
    <p v-if="campus.tableHint" class="course-hint">{{ campus.tableHint }}</p>
    <p class="course-meta">
      {{ table?.student?.name }}<template v-if="table?.student?.major"> · {{ table.student.major }}</template><template v-if="table?.student?.adminclass"> {{ table.student.adminclass }}</template>
      <template v-if="table?.synced_at"> · 同步于 {{ shortTime(table.synced_at) }}</template>
    </p>

    <!-- 周次切换：与官网一致，只看所选周的课程 -->
    <div class="week-nav" v-if="table">
      <button class="week-btn" type="button" :disabled="viewWeek <= 1" @click="shiftWeek(-1)">上一周</button>
      <span class="week-now">第 {{ viewWeek }} 周<template v-if="maxWeek"> / 共 {{ maxWeek }} 周</template></span>
      <button class="week-btn" type="button" :disabled="viewWeek >= maxWeek" @click="shiftWeek(1)">下一周</button>
      <button v-if="viewWeek !== currentWeek" class="week-btn week-btn--now" type="button" @click="backToThis">回到本周</button>
    </div>

    <div class="course-scroll">
      <div class="course-grid" :style="{ gridTemplateRows: `auto repeat(${rows.length}, minmax(84px, auto))` }">
        <div class="grid-corner" :style="{ gridColumn: 1, gridRow: 1 }">节</div>
        <div v-for="d in 7" :key="`head-${d}`" class="grid-head" :class="{ today: d === todayDow }"
             :style="{ gridColumn: d + 1, gridRow: 1 }">{{ WEEK[d] }}</div>
        <template v-for="(row, rowIndex) in rows" :key="row.unit">
          <div class="unit-col" :style="{ gridColumn: 1, gridRow: rowIndex + 2 }">
            <span class="unit-name">{{ row.label }}</span>
            <span v-if="periodTime(row.label)" class="unit-time">{{ periodTime(row.label) }}</span>
          </div>
          <div v-for="d in 7" :key="d" class="empty-cell"
               :style="{ gridColumn: d + 1, gridRow: rowIndex + 2 }"></div>
        </template>
        <template v-for="d in 7" :key="`courses-${d}`">
          <div v-for="(item, i) in [...(sizingGrid[d] || []), ...(grid[d] || [])]" :key="i" class="course-cell"
               :class="{ 'sizing-cell': item.sizing }" :aria-hidden="item.sizing ? 'true' : undefined"
               :style="{ '--c': colorOf(item.act), gridColumn: d + 1, gridRow: `${item.start + 2} / span ${item.span}`, marginLeft: item.sizing ? '0' : `${item.lane / item.lanes * 100}%`, width: `${100 / item.lanes}%` }">
            <p class="c-name">{{ item.act.courseName }}</p>
            <p v-if="item.act.courseCode" class="c-extra">{{ item.act.courseCode }}</p>
            <p v-if="item.act.weeksStr" class="c-extra">{{ formatWeeks(item.act.weeksStr) }}</p>
            <p class="c-room">{{ courseLocation(item.act) || '地点待定' }}</p>
            <p v-if="item.act.teachers?.length" class="c-extra">{{ item.act.teachers.join('、') }}</p>
          </div>
        </template>
      </div>
    </div>
    <p v-if="table && !hasAnyCourse && !hiddenPeriodCourses.length" class="course-empty">第 {{ viewWeek }} 周没有排课。</p>
    <div v-if="hiddenPeriodCourses.length" class="course-remarks">
      <p v-for="(act, i) in hiddenPeriodCourses" :key="i">{{ act.courseName }}<template v-if="courseTime(act)"> · {{ courseTime(act) }}</template><template v-if="courseLocation(act)"> · {{ courseLocation(act) }}</template></p>
    </div>
    <div v-if="table?.courseRemarks?.length" class="course-remarks">
      <p v-for="(item, i) in table.courseRemarks" :key="i">{{ item.courseName }}：{{ item.remark }}</p>
    </div>
    <div v-if="table?.unplaced?.length" class="course-unplaced">
      <span class="up-label">备注</span>
      <ol class="up-list">
        <li v-for="item in table.unplaced" :key="item.lessonId" class="up-item">
          <span class="up-name">{{ item.name }}</span>
          <span v-if="item.code" class="up-code">{{ item.code }}</span>
        </li>
      </ol>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import Icon from '../common/Icon.vue'
import { useCampusStore } from '../../store/campus'
import type { CourseActivity } from '../../api/campus'

const campus = useCampusStore()
const table = computed(() => campus.courseTable)

const WEEK = ['', '周一', '周二', '周三', '周四', '周五', '周六', '周日']
// JS getDay(): 0=周日 … 6=周六；课表 weekday: 1=周一 … 7=周日
const todayDow = new Date().getDay() === 0 ? 7 : new Date().getDay()

/** 表格行：优先用学校 time-table-layout 的节次定义（同步时一并抓取）；
 * 缓存里没有 layout 时回退到内置映射 —— unit5=中午，unit6 起 = 学校显示的"第5节"起。 */
const rows = computed(() => {
  const layout = table.value?.layout
  if (layout?.length) {
    return layout.map(l => ({ unit: l.indexNo, label: l.nameZh || String(l.indexNo) }))
      .filter(row => !row.label.includes('中午') && !/^(?:第\s*)?11(?:\s*节)?$/.test(row.label.trim()))
  }
  return Array.from({ length: 11 }, (_, i) => {
    const unit = i + 1
    const label = unit <= 4 ? String(unit) : unit === 5 ? '中午' : String(unit - 1)
    return { unit, label }
  }).filter(row => row.label !== '中午')
})

/** 当前教学周与学期总周数（按学期起止日期推算，19 周 ≈ 官网 weekIndices）。 */
const currentWeek = computed(() => {
  const start = table.value?.semester?.startDate
  if (!start) return 0
  const begin = new Date(`${start}T00:00:00`).getTime()
  if (!Number.isFinite(begin)) return 0
  const week = Math.floor((Date.now() - begin) / 86400000 / 7) + 1
  return week >= 1 && week <= maxWeek.value ? week : 0
})
const maxWeek = computed(() => {
  const start = table.value?.semester?.startDate
  const end = table.value?.semester?.endDate
  if (!start || !end) return 19
  const days = (new Date(`${end}T00:00:00`).getTime() - new Date(`${start}T00:00:00`).getTime()) / 86400000
  return Number.isFinite(days) && days > 0 ? Math.max(1, Math.ceil(days / 7)) : 19
})

/** 当前查看的周：默认本周；随同步结果复位。 */
const viewWeek = ref(1)
watch(currentWeek, week => { if (week) viewWeek.value = week }, { immediate: true })
watch(() => table.value?.semester?.id, () => { viewWeek.value = currentWeek.value || 1 })
function shiftWeek(delta: number) {
  viewWeek.value = Math.min(maxWeek.value, Math.max(1, viewWeek.value + delta))
}
function backToThis() { if (currentWeek.value) viewWeek.value = currentWeek.value }

/** 某门课是否在所选周上课；无周次数据的课视为每周都有。 */
function inWeek(act: CourseActivity, week: number) {
  return !act.weekIndexes?.length || act.weekIndexes.includes(week)
}
function inViewWeek(act: CourseActivity) { return inWeek(act, viewWeek.value) }

interface GridItem { act: CourseActivity; start: number; span: number; lane: number; lanes: number; sizing?: boolean }

// 同一天相交的课程分列显示，并按学校实际节次的行号定位。
function gridForWeek(week: number) {
  const result: Record<number, GridItem[]> = {}
  for (const act of (table.value?.activities ?? []).filter(act => inWeek(act, week))) {
    const start = rows.value.findIndex(row => row.unit >= act.startUnit && row.unit <= act.endUnit)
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
        let lane = laneEnds.findIndex(end => end <= item.start)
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
}
const grid = computed(() => gridForWeek(viewWeek.value))

// 每门课使用各周中最窄的显示宽度参与行高计算，不随查看周次变化。
const sizingGrid = computed(() => {
  const narrowest = new Map<CourseActivity, GridItem>()
  for (let week = 1; week <= maxWeek.value; week++) {
    for (const items of Object.values(gridForWeek(week))) {
      for (const item of items) {
        const previous = narrowest.get(item.act)
        if (!previous || item.lanes > previous.lanes) narrowest.set(item.act, { ...item, sizing: true })
      }
    }
  }
  const result: Record<number, GridItem[]> = {}
  for (const item of narrowest.values()) (result[item.act.weekday] ||= []).push(item)
  return result
})

// 没有可见节次的课程仍以文字展示，避免隐藏中午行后漏掉排课。
const hiddenPeriodCourses = computed(() => (table.value?.activities ?? []).filter(act =>
  inViewWeek(act) && !rows.value.some(row => row.unit >= act.startUnit && row.unit <= act.endUnit)))
const hasAnyCourse = computed(() => Object.values(grid.value).some(items => items.length > 0))

const PERIOD_TIMES: Record<string, [string, string]> = {
  '1': ['08:25', '09:10'], '2': ['09:15', '10:00'],
  '3': ['10:25', '11:10'], '4': ['11:15', '12:00'],
  '5': ['14:30', '15:15'], '6': ['15:20', '16:05'],
  '7': ['16:30', '17:15'], '8': ['17:20', '18:05'],
  '9': ['19:30', '20:15'], '10': ['20:20', '21:10'],
}
function formatWeeks(value: string) {
  const text = value.trim()
  if (!text || text.includes('周')) return text
  return /[)）]$/.test(text) ? text.replace(/([)）])$/, '周$1') : `${text}周`
}
function periodTime(label: string) {
  const times = PERIOD_TIMES[label.replace(/[^0-9]/g, '')]
  return times ? `${times[0]}–${times[1]}` : ''
}
function normalizedTime(value: string) {
  const match = String(value || '').match(/^(\d{1,2}):(\d{2})/)
  return match ? `${match[1].padStart(2, '0')}:${match[2]}` : ''
}
function courseTime(act: CourseActivity) {
  const first = rows.value.find(row => row.unit === act.startUnit)?.label.replace(/[^0-9]/g, '') || ''
  const last = rows.value.find(row => row.unit === act.endUnit)?.label.replace(/[^0-9]/g, '') || ''
  const start = normalizedTime(act.startTime) || PERIOD_TIMES[first]?.[0] || ''
  const end = normalizedTime(act.endTime) || PERIOD_TIMES[last]?.[1] || ''
  return start && end ? `${start}–${end}` : start || end
}
function courseLocation(act: CourseActivity) {
  const parts = [...new Set([act.campus, act.building, act.room, act.roomDescribe].map(part => String(part || '').trim()).filter(Boolean))]
  return parts.filter(part => !parts.some(other => other !== part && other.includes(part))).join(' ')
}
async function changeSemester(event: Event) {
  const select = event.target as HTMLSelectElement
  const selected = Number(select.value)
  if (Number.isFinite(selected) && selected !== table.value?.semester.id) {
    await campus.syncTable(selected)
    select.value = String(table.value?.semester.id ?? '')
  }
}

// 课程配色：按课程名稳定取色，深海蓝同族的四个色相
const COLORS = ['#254b7d', '#9a5f00', '#0f6e56', '#993556']
function colorOf(act: CourseActivity) {
  let hash = 0
  for (const ch of act.courseName) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0
  return COLORS[hash % COLORS.length]
}

function shortTime(iso: string) {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}
</script>

<style scoped>
.course-card {
  margin-top: 14px;
  padding: 14px 16px;
  border: 1px solid var(--border);
  border-radius: 14px;
  background: var(--surface);
}
.course-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.course-title {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  color: var(--text);
}
.course-title strong { font-size: 14px; font-weight: 600; }
.course-sem {
  font-size: 12px;
  color: var(--accent-ink);
  padding: 1px 8px;
  border: 1px solid var(--accent-border);
  border-radius: 999px;
  background: var(--accent-soft);
  white-space: nowrap;
}
.course-sync {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border: 1px solid var(--border);
  border-radius: 9px;
  background: var(--surface);
  color: var(--accent-ink);
  font-size: 12px;
  cursor: pointer;
  flex: none;
}
.course-sync:hover:not(:disabled) { border-color: var(--accent-border); background: var(--accent-soft); }
.course-sync:disabled { opacity: 0.55; cursor: default; }
.spinning { animation: c-spin 0.9s linear infinite; }
@keyframes c-spin { to { transform: rotate(360deg); } }
.course-hint { margin: 8px 0 0; font-size: 12px; color: var(--danger, #c93b3b); }
.course-meta { margin: 6px 0 0; font-size: 12px; color: var(--text-muted); }
/* 周次切换行 */
.week-nav {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin: 10px 0;
}
.week-btn {
  padding: 4px 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface);
  color: var(--text);
  font-size: 12px;
  cursor: pointer;
}
.week-btn:hover:not(:disabled) { border-color: var(--accent-border); color: var(--accent-ink); background: var(--accent-soft); }
.week-btn:disabled { opacity: 0.45; cursor: default; }
.week-btn--now { color: var(--accent-ink); border-color: var(--accent-border); background: var(--accent-soft); }
.week-now {
  font-size: 13px;
  font-weight: 500;
  color: var(--data, #9a5f00);
  background: var(--data-soft, rgba(245, 166, 35, 0.15));
  padding: 3px 12px;
  border-radius: 999px;
  white-space: nowrap;
}
.course-scroll { overflow-x: auto; margin-top: 2px; }
.course-grid {
  display: grid;
  grid-template-columns: 88px repeat(7, minmax(0, 1fr));
  min-width: 618px;
  border-top: 1px solid var(--border);
  border-left: 1px solid var(--border);
}
.grid-corner, .grid-head {
  padding: 6px 4px;
  border-right: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text-muted);
  text-align: center;
  font-size: 12px;
}
.grid-head.today { color: var(--accent-ink); background: var(--accent-soft); }
.unit-col {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  box-sizing: border-box;
  padding: 4px 2px;
  border-right: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text-faint);
  text-align: center;
  font-size: 11px;
}
.unit-name { color: var(--text-muted); }
.unit-time { font-size: 10px; white-space: nowrap; font-variant-numeric: tabular-nums; }
.empty-cell {
  min-width: 0;
  border-right: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
}
.course-cell {
  position: relative;
  z-index: 1;
  min-width: 0;
  box-sizing: border-box;
  padding: 5px 7px;
  border: 3px solid transparent;
  border-left: 3px solid var(--c, var(--accent));
  border-radius: 4px;
  background: var(--surface-2);
  background-clip: padding-box;
  overflow-wrap: anywhere;
}
.sizing-cell { visibility: hidden; pointer-events: none; }
.c-name { margin: 0; font-size: 12px; font-weight: 500; color: var(--text); line-height: 1.35; }
.c-room { margin: 1px 0 0; font-size: 11px; color: var(--accent-ink); }
.c-extra { margin: 1px 0 0; font-size: 10px; color: var(--text-faint); display: flex; gap: 6px; flex-wrap: wrap; }
.course-empty { margin: 8px 0 0; font-size: 12px; color: var(--text-faint); }
.course-remarks { margin-top: 10px; color: var(--text-muted); font-size: 12px; line-height: 1.8; }
.course-remarks p { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.course-unplaced {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  margin-top: 12px;
  padding: 12px 14px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface-2);
  font-size: 12px;
  line-height: 1.7;
  color: var(--text-muted);
}
.up-label {
  flex: none;
  font-weight: 600;
  color: var(--text);
}
.up-list {
  display: flex;
  flex-wrap: wrap;
  column-gap: 24px;
  row-gap: 4px;
  min-width: 0;
  margin: 0;
  padding-left: 20px;
}
.up-item { padding-left: 2px; }
.up-item::marker { color: var(--text-faint); }
.up-name { color: var(--text); overflow-wrap: anywhere; }
.up-code { margin-left: 7px; color: var(--text-faint); font-variant-numeric: tabular-nums; white-space: nowrap; }
</style>
