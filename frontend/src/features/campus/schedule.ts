// features/campus/schedule.ts —— 课表节次映射、周次推算与当日时间轴纯函数
// 供全周微矩阵（CourseTableCard）、今日时间条（TodaySchedulePanel）及顶栏灵动胶囊（CampusCapsule）共用。
import type { CourseActivity, CourseTableData } from '@/features/campus/api'

export interface GridRow {
  unit: number
  label: string
}

export const NOON_UNIT = 5

export const PERIOD_TIMES: Record<string, [string, string]> = {
  '1': ['08:25', '09:10'],
  '2': ['09:15', '10:00'],
  '3': ['10:25', '11:10'],
  '4': ['11:15', '12:00'],
  '5': ['14:30', '15:15'],
  '6': ['15:20', '16:05'],
  '7': ['16:30', '17:15'],
  '8': ['17:20', '18:05'],
  '9': ['19:30', '20:15'],
  '10': ['20:20', '21:10'],
}

export const COURSE_PALETTE = [
  'var(--p-navy-600)',
  'var(--p-amber-700)',
  'var(--p-green-700)',
  'var(--p-rose-800)',
]

export function courseColor(act: CourseActivity): string {
  let hash = 0
  for (const ch of act.courseName) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0
  return COURSE_PALETTE[hash % COURSE_PALETTE.length]
}

export function resolveRows(layout?: { indexNo: number; nameZh: string }[]): GridRow[] {
  if (layout?.length) {
    // 过滤午休行与晚间保留的 11 节标记行（正则含待匹配中文，已登记 i18n 白名单）。
    return layout
      .map((l) => ({ unit: l.indexNo, label: l.nameZh || String(l.indexNo) }))
      .filter((row) => !/中午|noon/i.test(row.label) && !/^(?:第\s*)?11(?:\s*节)?$/.test(row.label.trim()))
  }
  return Array.from({ length: 11 }, (_, i) => ({ unit: i + 1, label: String(i + 1) }))
    .filter((row) => row.unit !== NOON_UNIT)
    .map((row) => ({ unit: row.unit, label: row.unit <= 4 ? String(row.unit) : String(row.unit - 1) }))
}

export function computeMaxWeek(startDate?: string, endDate?: string): number {
  if (!startDate || !endDate) return 19
  const days =
    (new Date(`${endDate}T00:00:00`).getTime() - new Date(`${startDate}T00:00:00`).getTime()) / 86400000
  return Number.isFinite(days) && days > 0 ? Math.max(1, Math.ceil(days / 7)) : 19
}

export function computeCurrentWeek(startDate?: string, endDate?: string): number {
  if (!startDate) return 0
  const begin = new Date(`${startDate}T00:00:00`).getTime()
  if (!Number.isFinite(begin)) return 0
  const max = computeMaxWeek(startDate, endDate)
  const week = Math.floor((Date.now() - begin) / 86400000 / 7) + 1
  return week >= 1 && week <= max ? week : 0
}

export function isActivityInWeek(act: CourseActivity, week: number): boolean {
  return !act.weekIndexes?.length || act.weekIndexes.includes(week)
}

export function periodTime(label: string): string {
  const times = PERIOD_TIMES[label.replace(/[^0-9]/g, '')]
  return times ? `${times[0]}–${times[1]}` : ''
}

export function normalizedTime(value?: string): string {
  const match = String(value || '').match(/^(\d{1,2}):(\d{2})/)
  return match ? `${match[1].padStart(2, '0')}:${match[2]}` : ''
}

function toMinutes(hhmm: string): number {
  const match = hhmm.match(/^(\d{2}):(\d{2})$/)
  return match ? Number(match[1]) * 60 + Number(match[2]) : -1
}

export function courseTimeInfo(act: CourseActivity, rows: GridRow[]) {
  const firstLabel = rows.find((row) => row.unit === act.startUnit)?.label.replace(/[^0-9]/g, '') || ''
  const lastLabel = rows.find((row) => row.unit === act.endUnit)?.label.replace(/[^0-9]/g, '') || ''
  const start = normalizedTime(act.startTime) || PERIOD_TIMES[firstLabel]?.[0] || ''
  const end = normalizedTime(act.endTime) || PERIOD_TIMES[lastLabel]?.[1] || ''
  const rangeText = start && end ? `${start}–${end}` : start || end
  return {
    start,
    end,
    rangeText,
    startMin: toMinutes(start),
    endMin: toMinutes(end),
    firstLabel,
    lastLabel,
  }
}

export function courseLocation(act: CourseActivity): string {
  const parts = [
    ...new Set(
      [act.campus, act.building, act.room, act.roomDescribe]
        .map((part) => String(part || '').trim())
        .filter(Boolean),
    ),
  ]
  return parts.filter((part) => !parts.some((other) => other !== part && other.includes(part))).join(' ')
}

/** 紧致教室短名：省略冗余校区前导词，专用于胶囊与手机 micro-cell（如 11教A402）。 */
export function shortCourseLocation(act: CourseActivity): string {
  const building = String(act.building || '').trim()
  const room = String(act.room || '').trim()
  const desc = String(act.roomDescribe || '').trim()
  const campus = String(act.campus || '').trim()
  if (building && room) return room.includes(building) ? room : `${building}${room}`
  if (room) return room
  if (building) return building
  if (desc) return desc
  return campus
}

export function todayWeekday(): number {
  const dow = new Date().getDay()
  return dow === 0 ? 7 : dow
}

export function dayActivities(table: CourseTableData | null, week: number, weekday: number): CourseActivity[] {
  if (!table?.activities?.length) return []
  return table.activities
    .filter((act) => act.weekday === weekday && isActivityInWeek(act, week))
    .slice()
    .sort((a, b) => a.startUnit - b.startUnit || a.endUnit - b.endUnit)
}

export function weekdayHasCourses(table: CourseTableData | null, week: number, weekday: number): boolean {
  return dayActivities(table, week, weekday).length > 0
}

export function hasWeekendCourses(table: CourseTableData | null, week: number): boolean {
  return weekdayHasCourses(table, week, 6) || weekdayHasCourses(table, week, 7)
}

export type TimelineState = 'past' | 'ongoing' | 'next' | 'upcoming'

export interface TimelineItem {
  act: CourseActivity
  start: string
  end: string
  startMin: number
  endMin: number
  firstLabel: string
  lastLabel: string
  location: string
  shortLocation: string
  state: TimelineState
}

export interface DayTimelineSummary {
  status: 'ongoing' | 'next' | 'done' | 'free'
  focus?: TimelineItem
  count: number
}

export function buildDayTimeline(
  activities: CourseActivity[],
  rows: GridRow[],
  isToday: boolean,
  nowMinutes: number,
): { items: TimelineItem[]; summary: DayTimelineSummary } {
  let nextPicked = false
  const items: TimelineItem[] = activities.map((act) => {
    const info = courseTimeInfo(act, rows)
    let state: TimelineState = 'upcoming'
    if (isToday && info.startMin >= 0 && info.endMin >= 0) {
      if (nowMinutes > info.endMin) {
        state = 'past'
      } else if (nowMinutes >= info.startMin) {
        state = 'ongoing'
      } else if (!nextPicked) {
        state = 'next'
        nextPicked = true
      }
    } else if (!isToday && !nextPicked) {
      state = 'next'
      nextPicked = true
    }
    return {
      act,
      start: info.start,
      end: info.end,
      startMin: info.startMin,
      endMin: info.endMin,
      firstLabel: info.firstLabel,
      lastLabel: info.lastLabel,
      location: courseLocation(act),
      shortLocation: shortCourseLocation(act),
      state,
    }
  })

  if (!items.length) {
    return { items, summary: { status: 'free', count: 0 } }
  }
  const ongoing = items.find((item) => item.state === 'ongoing')
  if (ongoing) {
    return { items, summary: { status: 'ongoing', focus: ongoing, count: items.length } }
  }
  const next = items.find((item) => item.state === 'next')
  if (next) {
    return { items, summary: { status: 'next', focus: next, count: items.length } }
  }
  return { items, summary: { status: 'done', count: items.length } }
}

export function firstCourseOnDay(
  table: CourseTableData | null,
  rows: GridRow[],
  week: number,
  weekday: number,
): TimelineItem | null {
  const acts = dayActivities(table, week, weekday)
  if (!acts.length) return null
  return buildDayTimeline(acts, rows, false, 0).items[0] || null
}
