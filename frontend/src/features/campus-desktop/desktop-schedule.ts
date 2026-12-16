const DAY = 86400000
const clock = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})
function dayStamp(label: unknown): number | null {
  if (typeof label !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(label)) return null
  const stamp = Date.parse(label + 'T00:00:00Z')
  return Number.isFinite(stamp) && new Date(stamp).toISOString().slice(0, 10) === label ? stamp : null
}
const weekday = (stamp: number) => new Date(stamp).getUTCDay() || 7
export function campusClock(now: Date) {
  const p = Object.fromEntries(clock.formatToParts(now).map(({type,value}) => [type,value]))
  const date = p.year+'-'+p.month+'-'+p.day
  return { date, weekday: weekday(dayStamp(date)!), minutes: Number(p.hour)*60+Number(p.minute) }
}
export function teachingCalendar(start: unknown, end: unknown, date: string) {
  const first = dayStamp(start), last = dayStamp(end), today = dayStamp(date)
  if (first === null || last === null || last < first || today === null) return null
  const monday = first - (weekday(first) - 1) * DAY
  const weekAt = (stamp: number) => Math.floor((stamp-monday)/(7*DAY))+1
  const total = weekAt(last)
  if (total < 1 || total > 40) return null
  return { total, current: today >= first && today <= last ? weekAt(today) : null }
}
export type ScheduledCourse = {
  courseName: string; weekday: number; startTime?: string; endTime?: string
  startUnit?: number; endUnit?: number; room?: string; weeksStr?: string; weekIndexes: number[]; isExam: boolean
}
export function timeAsMinutes(value?: string) {
  if (!value || !/^(?:[01]?\d|2[0-3]):[0-5]\d$/.test(value)) return null
  const [h,m]=value.split(':').map(Number)
  return h*60+m
}
export function compareCourses(a: ScheduledCourse,b: ScheduledCourse) {
  return a.weekday-b.weekday
    || (timeAsMinutes(a.startTime)??1440)-(timeAsMinutes(b.startTime)??1440)
    || (a.startUnit??99)-(b.startUnit??99)
    || (timeAsMinutes(a.endTime)??1440)-(timeAsMinutes(b.endTime)??1440)
    || (a.endUnit??99)-(b.endUnit??99)
    || a.courseName.localeCompare(b.courseName,'zh-CN')
}
export function layoutCourses<T extends ScheduledCourse>(courses: readonly T[]) {
  type Cell = { act:T; start:number; span:number; lane:number; lanes:number }
  const grid: Record<number,Cell[]> = {}
  for (const act of [...courses].sort(compareCourses)) {
    if (!act.startUnit || !act.endUnit || act.endUnit < act.startUnit) continue
    ;(grid[act.weekday] ??= []).push({act,start:act.startUnit-1,span:act.endUnit-act.startUnit+1,lane:0,lanes:1})
  }
  for (const cells of Object.values(grid)) {
    cells.sort((a,b)=>a.start-b.start||a.span-b.span)
    let group:Cell[] = [], ends:number[] = []
    const finish = () => { for(const item of group)item.lanes=ends.length; group=[]; ends=[] }
    for (const item of cells) {
      if (ends.length&&Math.max(...ends)<=item.start)finish()
      const free=ends.findIndex(end=>end<=item.start)
      item.lane=free===-1?ends.length:free
      ends[item.lane]=item.start+item.span
      group.push(item)
    }
    finish()
  }
  return grid
}

export function formatPeriodRange(start:number|undefined,end:number|undefined,lookup:(unit:number)=>string|undefined){
  const label=(unit:number)=>{const verified=lookup(unit)?.trim();return !verified||/^\d+$/.test(verified)?'第 '+(verified||unit)+' 节':verified}
  if(start&&end&&start!==end)return label(start)+'–'+label(end)
  const single=start??end
  return single?label(single):''
}
