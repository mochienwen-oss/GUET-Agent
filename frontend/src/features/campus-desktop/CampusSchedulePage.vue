<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import Icon from '@/components/common/Icon.vue'
import CourseTableToolbar from '@/features/campus/components/CourseTableToolbar.vue'
import CourseTableGrid from '@/features/campus/components/CourseTableGrid.vue'
import { courseColor, shortCourseLocation } from '@/features/campus/schedule'
import type { CourseActivity } from '@/features/campus/api'
import { campusClock, compareCourses, formatPeriodRange, layoutCourses, teachingCalendar, timeAsMinutes, type ScheduledCourse } from './desktop-schedule'
import { playDesktopMotion } from './desktop-motion'
import { campusEpoch, campusRequest, campusScope, campusStatus, isCampusSessionInvalid } from './runtime'

type Course = ScheduledCourse & { courseCode: string; teachers:string[]; courseType?:string; building?:string; campus?:string; roomDescribe?:string; credits?:number }
type Unit = {unit:number;label:string;startTime?:string;endTime?:string}
type GridCourse = CourseActivity & { isExam: boolean }
type SemesterOption = {id:number;nameZh:string;startDate:string;endDate:string}
type Schedule = {
  table: null|{semester?:string;syncedAt?:string;termStartDate?:string;termEndDate?:string;semesterId?:number;semesters:SemesterOption[];units:Unit[];activities:Course[]}
  warnings:string[]
  unplaced:{name:string;code?:string}[]
  courseRemarks:{courseName:string;remark:string}[]
}
const dayNames=['周一','周二','周三','周四','周五','周六','周日']
const heading=ref<HTMLHeadingElement|null>(null), payload=ref<Schedule>()
const issue=ref(''), busy=ref<'reading'|'syncing'>(), week=ref(0)
const school=computed(()=>campusScope.value==='school'&&campusStatus.value.authenticated&&!!campusStatus.value.serviceMode)
let serial=0, alive=true
const now=ref(campusClock(new Date()))
const narrow=ref(false)
const gridExpanded=ref(false)
let compact:MediaQueryList|undefined
function updateLayout(){narrow.value=!!compact?.matches}
let timer: ReturnType<typeof setInterval>|undefined
const calendar=computed(()=>teachingCalendar(payload.value?.table?.termStartDate,payload.value?.table?.termEndDate,now.value.date))
const currentWeek=computed(()=>calendar.value?.current??0)
const weeks=computed(()=>{
  const known=payload.value?.table?.activities.flatMap(row=>row.weekIndexes)??[]
  const max=Math.max(calendar.value?.total??0, ...known, 0)
  return Array.from({length:max},(_,i)=>i+1)
})
const viewDay=ref<number|null>(null), selectedCourse=ref<string|null>(null)
const filtered=computed(()=>(payload.value?.table?.activities??[]).filter(row=>!week.value||row.weekIndexes.includes(week.value)).sort(compareCourses))
const weekdays=[1,2,3,4,5,6,7]
const previewDay=computed(()=>viewDay.value??now.value.weekday)
const dayCourses=computed(()=>filtered.value.filter(course=>course.weekday===previewDay.value))
const days=computed(()=>dayNames.map((name,i)=>({name,day:i+1,courses:filtered.value.filter(course=>course.weekday===i+1)})).filter(day=>day.courses.length))
const adaptGrid=(item:Course):GridCourse=>({
  courseCode:item.courseCode,courseName:item.courseName,weekday:item.weekday,courseType:item.courseType??'',
  startUnit:item.startUnit??0,endUnit:item.endUnit??0,startTime:item.startTime??'',endTime:item.endTime??'',
  weeksStr:item.weeksStr??'',weekIndexes:item.weekIndexes,room:item.room??'',building:item.building??'',campus:item.campus??'',teachers:item.teachers,roomDescribe:item.roomDescribe,credits:item.credits,isExam:item.isExam,
})
const grid=computed(()=>layoutCourses(filtered.value.map(adaptGrid)))
const rows=computed(()=>{
  const official=new Map(payload.value?.table?.units.map(row=>[row.unit,row]))
  const count = Math.max(...Object.values(grid.value).flat().map(item=>item.start+item.span),Math.min(10,Math.max(...official.keys(),0)),0)
  return Array.from({length:count},(_,i)=>official.get(i+1)??{unit:i+1,label:String(i+1)})
})
const selected=computed(()=>filtered.value.find(item=>item.courseCode===selectedCourse.value))
const selectedKey=computed(()=>selected.value?`${selected.value.courseCode}-${selected.value.weekday}-${selected.value.startUnit}-${selected.value.endUnit}`:'')
const gridHelpers={colorOf:courseColor,shortLocation:shortCourseLocation}
function selectCourse(id:string){selectedCourse.value=selectedCourse.value===id?null:id}
function setWeek(value:number){week.value=value;selectedCourse.value=null;viewDay.value=null}
const scheduleSurface=ref<HTMLElement>()
let weekMotionTicket=0
function navigateWeek(value:number,home=false){
  if(!Number.isInteger(value)||value<0||value>weeks.value.length||(!home&&value===week.value))return
  const direction=Math.sign(value-week.value)||1
  const ticket=++weekMotionTicket
  setWeek(value)
  void nextTick(()=>{
    if(ticket!==weekMotionTicket)return
    const blocks=scheduleSurface.value?.querySelectorAll('.day-preview,.desktop-grid,.campus-schedule-grid')
    for(const block of blocks||[])playDesktopMotion(block,home?[
      {translate:'0 13px',scale:'.965',opacity:.60},{translate:'0 -2px',scale:'1.006',opacity:1,offset:.73},{translate:'0 0',scale:'1',opacity:1},
    ]:[{translate:(direction*24)+'px 0',opacity:.55},{translate:'0 0',opacity:1}],home?390:340,'schedule-week')
  })
}
function shiftWeek(delta:number){navigateWeek(Math.max(1,Math.min(weeks.value.length,week.value+delta)))}
function setWeekFromEvent(event:Event){navigateWeek(Number((event.currentTarget as HTMLSelectElement).value))}
watch(currentWeek,(next,previous)=>{
  if(previous>0&&week.value===previous&&viewDay.value===null)setWeek(next)
})
const todayMeaningful=computed(()=>currentWeek.value>0&&week.value===currentWeek.value)
function ongoing(row:Course){
  if(!todayMeaningful.value||row.weekday!==now.value.weekday)return false
  const start=timeAsMinutes(row.startTime),end=timeAsMinutes(row.endTime),minutes=now.value.minutes
  return start!==null&&end!==null&&start<=minutes&&minutes<end
}
const renderedAt=computed(()=>{
  const value=payload.value?.table?.syncedAt
  if(!value)return ''
  const timestamp=Date.parse(value)
  return Number.isFinite(timestamp)?new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',dateStyle:'medium',timeStyle:'short'}).format(new Date(timestamp)):''
})
const failures:Record<string,string>={
  invalid_school_semester:'所选学期暂时无法核实，请重试。',
  timeout:'校园课表服务响应超时，请稍后重试。', offline:'暂时无法连接校园服务。',
  client_unavailable:'暂时无法连接本机校园服务。',
  service_mode_mismatch:'本机校园服务类型未通过验证。',
  access_denied:'当前账号没有查询课表的权限。',
  invalid_service_response:'课表响应无法核对，没有显示为课程。',
  current_semester_unverified:'目前无法核实当前学期，未展示不确定的课表。',
  service_unavailable:'课表服务暂不可用，请稍后重试。',
}
function record(value:unknown):Record<string,unknown>{
  return value!==null&&typeof value==='object'&&!Array.isArray(value)?value as Record<string,unknown>:{}
}
function text(value:unknown,cap:number){
  return typeof value==='string'&&value.trim()?value.trim().slice(0,cap):undefined
}
function dateField(value:unknown){
  return typeof value==='string'&&value.length===10?value:undefined
}
function integer(value:unknown,limit:number){
  return typeof value==='number'&&Number.isInteger(value)&&value>0&&value<=limit ? value : undefined
}
function course(value:unknown,index:number):Course|undefined{
  const item=record(value), courseName=text(item.courseName,160), weekday=integer(item.weekday,7)
  if(!courseName||!weekday)return
  const weekIndexes=Array.isArray(item.weekIndexes)?[...new Set(item.weekIndexes.map(i=>integer(i,40)).filter((i):i is number=>i!==undefined))].sort((a,b)=>a-b):[]
  return {courseName,weekday,courseCode:String(index),startTime:text(item.startTime,20),endTime:text(item.endTime,20),
    startUnit:integer(item.startUnit,40),endUnit:integer(item.endUnit,40),room:text(item.room,160),weeksStr:text(item.weeksStr,100),
    weekIndexes,isExam:item.isExam===true,
    teachers:Array.isArray(item.teachers)?item.teachers.slice(0,20).map(value=>text(value,80)).filter((value):value is string=>!!value):[],
    courseType:text(item.courseType,100),building:text(item.building,100),campus:text(item.campus,100),roomDescribe:text(item.roomDescribe,160),
    credits:typeof item.credits==='number'&&Number.isFinite(item.credits)&&item.credits>=0&&item.credits<=100?item.credits:undefined}
}
function sanitize(value:unknown):Schedule{
  const response=record(value),actual=record(response.table)
  const rawWarnings=actual.warnings??response.warnings
  const rawUnplaced=actual.unplaced??response.unplaced
  const rawRemarks=actual.courseRemarks
  const warnings=Array.isArray(rawWarnings)?rawWarnings.slice(0,50).flatMap(item=>{const entry=text(item,110);return entry?[entry]:[]}):[]
  const unplaced=Array.isArray(rawUnplaced)?rawUnplaced.slice(0,100).flatMap(item=>{const entry=record(item),name=text(entry.name,160),code=text(entry.code,40);return name?[{name,code}]:[]}):[]
  const courseRemarks=Array.isArray(rawRemarks)?rawRemarks.slice(0,100).flatMap(item=>{
    const entry=record(item),courseName=text(entry.courseName,160),remark=text(entry.remark,300)
    return courseName&&remark?[{courseName,remark}]:[]
  }):[]
  if(response.table===null)return {table:null,warnings,unplaced,courseRemarks}
  if(!Array.isArray(actual.activities))throw new Error('invalid_service_response')
  const activities=actual.activities.map(course).filter((item):item is Course=>!!item)
  if(activities.length!==actual.activities.length)throw new Error('invalid_service_response')
  const semesterId=integer(actual.semesterId,Number.MAX_SAFE_INTEGER)
  const options=new Map<number,SemesterOption>()
  for(const entry of Array.isArray(actual.semesters)?actual.semesters.slice(0,100):[]){
    const option=record(entry),id=integer(option.id,Number.MAX_SAFE_INTEGER),nameZh=text(option.name,100)
    if(id&&nameZh&&!options.has(id))options.set(id,{id,nameZh,startDate:dateField(option.startDate)??'',endDate:dateField(option.endDate)??''})
  }
  const official=new Map<number,Unit>()
  for(const entry of Array.isArray(actual.units)?actual.units.slice(0,40):[]){
    const unit=record(entry),index=integer(unit.indexNo,40),label=text(unit.nameZh,24)
    if(index&&!official.has(index))official.set(index,{unit:index,label:label??String(index),startTime:text(unit.startTime,12),endTime:text(unit.endTime,12)})
  }
  const units=[...official.values()]
  const semesters=semesterId&&options.has(semesterId)?[...options.values()]:[]
  return {table:{semesterId,semesters,units,semester:text(actual.semester,100),syncedAt:text(actual.syncedAt,100),termStartDate:dateField(actual.termStartDate),termEndDate:dateField(actual.termEndDate),activities},warnings,unplaced,courseRemarks}
}
function clear(){
  serial++
  payload.value=undefined;issue.value='';week.value=0;busy.value=undefined
  selectedCourse.value=null; viewDay.value=null
}
function errorCode(value:unknown){
  if(value&&typeof value==='object'&&'code' in value&&typeof value.code==='string')return value.code
  return value instanceof Error?value.message:''
}
async function load(mode:'reading'|'syncing', semesterId?:number){
  if(!alive||!school.value||busy.value)return
  const prior=payload.value?.table
  if(semesterId!==undefined&&(mode!=='syncing'||!prior?.semesters.some(s=>s.id===semesterId)))return
  const ticket=++serial, epoch=campusEpoch.value
  busy.value=mode;issue.value=''
  const stillCurrent=()=>alive&&school.value&&ticket===serial&&epoch===campusEpoch.value
  try {
    const response=mode==='syncing'
      ? await campusRequest<unknown>('syncCourseTable',semesterId===undefined?{}:{semesterId})
      : await campusRequest<unknown>('courseTable',{})
    if(!stillCurrent())return
    const next=sanitize(response)
    if(semesterId!==undefined&&next.table?.semesterId!==semesterId)throw new Error('invalid_service_response')
    payload.value=next
    if(!prior || next.table?.semesterId!==prior.semesterId || next.table?.semester!==prior.semester){
      week.value=currentWeek.value; viewDay.value=null
    } else if(week.value&&!weeks.value.includes(week.value))week.value=currentWeek.value
    selectedCourse.value=null
  } catch(error) {
    if(!stillCurrent())return
    const code=errorCode(error)
    if(!isCampusSessionInvalid(code))issue.value=Object.prototype.hasOwnProperty.call(failures,code)?failures[code]:'未能读取课表，请重试。'
  } finally {if(stillCurrent())busy.value=undefined}
}
function clock(row:Course){
  const start=row.startTime??payload.value?.table?.units.find(unit=>unit.unit===row.startUnit)?.startTime
  const end=row.endTime??payload.value?.table?.units.find(unit=>unit.unit===row.endUnit)?.endTime
  return [start,end].filter(Boolean).join(' 至 ')
}
function periods(row:Course){
  const labels=payload.value?.table?.units??[]
  return formatPeriodRange(row.startUnit,row.endUnit,unit=>labels.find(item=>item.unit===unit)?.label)
}
function weekLabel(row:Course){
  if(row.weeksStr)return row.weeksStr
  return row.weekIndexes.length?'第 '+row.weekIndexes.join('、')+' 周':''
}
async function focusHeading(){
  await nextTick()
  const target=heading.value
  if(target&&!target.closest('[inert]'))target.focus()
}
watch([campusEpoch,()=>campusStatus.value.serviceMode,school],()=>{
  clear()
  const ticket=serial
  void nextTick(()=>{if(alive&&school.value&&ticket===serial)void load('reading')})
},{flush:'sync'})
onMounted(()=>{
  compact=window.matchMedia('(max-width: 640px)')
  updateLayout();compact.addEventListener('change',updateLayout)
  timer=setInterval(()=>{now.value=campusClock(new Date())},15000)
  window.addEventListener('campus-startup-revealed',focusHeading)
  void focusHeading()
  if(school.value)void load('reading')
})
onBeforeUnmount(()=>{
  alive=false;clear()
  if(timer)clearInterval(timer)
  compact?.removeEventListener('change',updateLayout)
  window.removeEventListener('campus-startup-revealed',focusHeading)
})
</script>

<template>
  <section id="campus-schedule" ref="scheduleSurface" class="campus-schedule" aria-labelledby="campus-schedule-title">
    <div class="campus-schedule-content" :class="{'campus-schedule-content--school':school}">
      <header class="campus-schedule-header">
        <h2 id="campus-schedule-title" ref="heading" tabindex="-1"
          :class="{'quiet-heading':!school||!payload?.table?.semester}">
          <span v-if="school&&payload?.table?.semester" id="campus-schedule-semester">{{payload.table.semester}}</span>
          <template v-else>本学期课表</template>
        </h2>
      </header>
      <template v-if="!school">
        <p id="campus-schedule-gate" role="status">登录后查看个人课表</p>
        <RouterLink id="campus-schedule-login" class="campus-schedule-action" :to="{name:'campus-login',query:{from:'schedule'}}">登录校园账号</RouterLink>
      </template>
      <template v-else>
        <div class="campus-schedule-controls">
          <CourseTableToolbar v-if="payload?.table" :week="week" :max-week="weeks.length"
            :current-week="currentWeek" :semester-id="payload.table.semesterId" :semesters="payload.table.semesters" semester-select-id="campus-schedule-semester-select" :syncing="!!busy" sync-id="campus-schedule-sync"
            @shift="shiftWeek" @reset="navigateWeek(currentWeek,true)" @sync="load('syncing',payload.table.semesterId)" @change-semester="load('syncing',$event)">
            <template #week>
              <label class="campus-schedule-week-label"><span class="week-text">显示周次</span>
                <select id="campus-schedule-week" :value="week" @change="setWeekFromEvent">
                  <option :value="0">全学期已排课</option>
                  <option v-for="item in weeks" :key="item" :value="item">第 {{item}} 周</option>
                </select>
              </label>
            </template>
          </CourseTableToolbar>
          <button v-else id="campus-schedule-sync" class="campus-schedule-action" type="button" :disabled="!!busy" @click="load('syncing')">
            <Icon name="refresh" :size="15" />{{busy==='syncing'?'正在同步…':'同步课表'}}
          </button>
        </div>
        <div v-if="payload?.table" class="schedule-meta">
          <p id="campus-schedule-current-week">
            {{ currentWeek ? '当前第 '+currentWeek+' 周' : calendar ? '今天不在本学期内' : '校历未确认' }}
          </p>
          <small v-if="renderedAt" id="campus-schedule-synced">同步于 {{renderedAt}}（北京时间）</small>
        </div>
        <p v-if="busy==='reading'||!busy&&!issue&&(!payload?.table||!days.length)" id="campus-schedule-status" role="status">
          <template v-if="busy==='reading'">正在读取课表…</template>
          <template v-else-if="!payload?.table">课表尚未同步</template>
          <template v-else-if="!payload.table.activities.length">没有已排课程</template>
          <template v-else>所选周次无已排课程，更多可在全学期查看</template>
        </p>
        <p v-if="issue" id="campus-schedule-error" role="alert">{{issue}}<span v-if="payload?.table"> 当前仍显示上次同步缓存。</span></p>
        <template v-if="payload?.table">
          <section class="day-preview" aria-labelledby="campus-day-title">
            <div class="preview-title">
              <h3 id="campus-day-title">{{todayMeaningful&&previewDay===now.weekday?'今日课程':dayNames[previewDay-1]+'课程预览'}}</h3>
              <button v-if="viewDay!==null" class="text-button" type="button" @click="viewDay=null">回到{{todayMeaningful?'今天':'今日星期'}}</button>
            </div>
            <div class="day-switch" aria-label="查看星期" role="group">
              <button v-for="(name,i) in dayNames" :key="name" type="button"
                :aria-pressed="previewDay===i+1" :class="{'is-selected':previewDay===i+1}" @click="viewDay=i+1">
                {{name}}<small v-if="todayMeaningful&&i+1===now.weekday">今天</small>
              </button>
            </div>
            <ul v-if="dayCourses.length" class="day-classes">
              <li v-for="course in dayCourses" :key="course.courseCode">
                <button class="day-course" type="button" :aria-pressed="selectedCourse===course.courseCode" @click="selectCourse(course.courseCode)">
                  <strong>{{course.courseName}}</strong><span>{{ [clock(course)||periods(course),course.room].filter(Boolean).join(' · ') }}</span><small v-if="ongoing(course)">进行中</small>
                </button>
              </li>
            </ul>
            <p v-else class="schedule-note">{{todayMeaningful&&previewDay===now.weekday?'课表中无今日课程':'当天无已排课程'}}</p>
          </section>
          <aside v-if="selected" id="campus-schedule-detail" class="course-detail" aria-labelledby="campus-course-detail-title">
            <div class="preview-title"><strong id="campus-course-detail-title">{{selected.courseName}}</strong>
              <button type="button" class="text-button" @click="selectedCourse=null">关闭详情</button>
            </div>
            <dl class="course-detail-facts">
              <div><dt><Icon name="clock" :size="16" />时间</dt><dd>{{[dayNames[selected.weekday-1],clock(selected),periods(selected)].filter(Boolean).join(' · ')}}</dd></div>
              <div><dt><Icon name="pin" :size="16" />地点</dt><dd>{{[...new Set([selected.campus,selected.building,selected.room,selected.roomDescribe].filter(Boolean))].join(' · ') || '未公布'}}</dd></div>
              <div><dt><Icon name="user" :size="16" />任课教师</dt><dd>{{selected.teachers.join('、') || '未公布'}}</dd></div>
            </dl>
            <p id="campus-schedule-course-metadata" v-if="weekLabel(selected)||selected.courseType||selected.credits!==undefined||selected.isExam">
              {{[weekLabel(selected),selected.courseType,selected.credits!==undefined?'学分 '+selected.credits:'',selected.isExam?'考试':''].filter(Boolean).join(' · ')}}
            </p>
          </aside>
          <button v-if="narrow&&rows.length" type="button" class="text-button grid-toggle" :aria-expanded="gridExpanded" aria-controls="campus-period-grid" @click="gridExpanded=!gridExpanded">{{gridExpanded?'收起节次表':'展开节次表'}}</button>
          <section v-if="rows.length" v-show="!narrow||gridExpanded" id="campus-period-grid" class="desktop-grid" aria-label="课程节次表" tabindex="0">
            <CourseTableGrid :rows="rows" :days="weekdays" :grid="grid" :selected-key="selectedKey"
              :campus-weekday="todayMeaningful?now.weekday:0" :helpers="gridHelpers" @select="selectCourse($event.courseCode)" />
          </section>
          <div v-if="days.length" class="campus-schedule-grid">
            <section v-for="day in days" :key="day.day" :data-course-group="day.day" class="campus-schedule-day">
              <h3>{{day.name}}</h3>
              <article v-for="item in day.courses" :key="item.courseCode" data-course-item class="campus-course">
                <h4 class="campus-course-name"><button type="button" class="text-button" :aria-pressed="selectedCourse===item.courseCode" @click="selectCourse(item.courseCode)">{{item.courseName}}</button> <small v-if="item.isExam" class="campus-course-exam">考试</small></h4>
                <p v-if="clock(item)||periods(item)" class="campus-course-time"><Icon name="clock" :size="15" />{{[clock(item),periods(item)].filter(Boolean).join(' · ')}}</p>
                <p v-if="item.room" class="campus-course-room"><Icon name="pin" :size="15" />{{item.room}}</p>
                <p v-if="weekLabel(item)" class="campus-course-weeks"><Icon name="calendar" :size="15" />{{weekLabel(item)}}</p>
              </article>
            </section>
          </div>
        </template>
        <section v-if="payload?.unplaced.length" class="campus-schedule-notes">
          <h3>未排定的课程</h3><ul><li v-for="(item,i) in payload.unplaced" :key="i">{{item.name}}<template v-if="item.code"> · {{item.code}}</template></li></ul>
        </section>
        <details v-if="payload?.courseRemarks.length" id="campus-schedule-course-remarks" class="campus-schedule-notes">
          <summary>课程备注／实践安排</summary><ul><li v-for="(item,i) in payload.courseRemarks" :key="i"><strong>{{item.courseName}}</strong> · {{item.remark}}</li></ul>
        </details>
        <details v-if="payload?.warnings.length" class="campus-schedule-notes">
          <summary>同步提示</summary><ul><li v-for="(item,i) in payload.warnings" :key="i">{{item}}</li></ul>
        </details>
      </template>
    </div>
  </section>
</template>

<style scoped>
.campus-schedule{display:grid;flex:1;min-height:0;min-width:0;place-items:center;overflow:auto;padding:clamp(16px,4%,44px)}
.campus-schedule:has(.campus-schedule-content--school){place-items:start center}
.campus-schedule-content{display:grid;justify-items:center;align-content:start;gap:var(--space-3,12px);max-width:34rem;width:100%;text-align:center}
.campus-schedule-content--school{justify-items:stretch;text-align:start;max-width:70rem}
.campus-schedule-header{display:flex;gap:var(--space-3,12px);align-items:center}
.campus-schedule h2,.campus-schedule h3,.campus-schedule h4,.campus-schedule p{margin:0}
.campus-schedule h2{color:var(--text);font-size:clamp(20px,3vw,26px);font-weight:620;line-height:1.3}
.campus-schedule-header:has(.quiet-heading){position:absolute}
.quiet-heading{position:absolute;width:1px;height:1px;clip-path:inset(50%);overflow:hidden;white-space:nowrap}
.schedule-meta{display:flex;align-items:baseline;gap:4px 16px;flex-wrap:wrap;color:var(--text-muted);font-size:var(--fs-small)}
.schedule-meta small,#campus-schedule-status{font-size:var(--fs-small);color:var(--text-muted);overflow-wrap:anywhere}
.campus-schedule-controls{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.campus-schedule-week-label{display:flex;align-items:center;gap:6px;font-size:var(--fs-caption);color:var(--text-muted)}
.campus-schedule-week-label select{max-width:100%;min-height:34px;padding:3px 6px;border:1px solid var(--border);border-radius:var(--radius-sm);background:var(--surface);color:var(--text)}
.campus-schedule-action{min-height:36px;display:inline-flex;align-items:center;gap:7px;border-radius:var(--radius-md,8px);padding-inline:var(--space-3,12px);background:var(--accent);color:var(--text-on-accent);font-weight:650;text-decoration:none;cursor:pointer}
.campus-schedule-action:hover:not(:disabled){background:var(--accent-hover)}.campus-schedule-action:disabled{opacity:.58;cursor:default}
.campus-schedule-action:focus-visible,.campus-schedule h2:focus-visible,.campus-schedule select:focus-visible{outline:2px solid var(--accent-ink);outline-offset:3px}
.campus-schedule-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,215px),1fr));gap:12px;min-width:0}
.campus-schedule-day{min-width:0;background:var(--surface-2);padding:9px;border-radius:var(--radius-md)}
.campus-schedule-day h3{padding:0 4px 7px;font-size:var(--fs-small);color:var(--accent-ink)}
.campus-course{min-width:0;background:var(--surface);padding:8px;border:1px solid var(--border);border-radius:var(--radius-sm);display:grid;gap:4px;overflow-wrap:anywhere}
.campus-course+.campus-course{margin-top:7px}.campus-course h4{font-size:var(--fs-small);font-weight:650}
.campus-course p{display:flex;align-items:flex-start;gap:5px;color:var(--text-muted);font-size:var(--fs-caption)}
.campus-course p svg{flex:none}.campus-course-exam{color:var(--accent-ink);font-weight:500}
.campus-schedule-notes{font-size:var(--fs-small);color:var(--text-muted);overflow-wrap:anywhere}.campus-schedule-notes ul{margin-top:6px}
#campus-schedule-error{color:var(--danger);font-size:var(--fs-small);overflow-wrap:anywhere}
.schedule-note{font-size:var(--fs-caption);color:var(--text-muted)}
.campus-schedule-controls :deep(.tb){flex:1;flex-basis:100%}
.week-text{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
.day-preview,.course-detail{display:grid;gap:8px}.day-preview{padding-block:12px;border-block:1px solid var(--border)}
.course-detail{padding:clamp(16px,3vw,24px);gap:16px;border:1px solid var(--border);border-inline-start:3px solid var(--accent);border-radius:12px;background:var(--surface);min-width:0;overflow-wrap:anywhere}
.course-detail .preview-title strong{font-size:clamp(17px,2vw,21px);font-weight:600}
.course-detail .text-button{flex:none;min-height:36px}
.course-detail-facts{margin:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:12px 20px}
.course-detail-facts dt{display:flex;align-items:center;gap:8px;color:var(--text-muted);font-size:var(--fs-small)}
.course-detail-facts dd{margin:4px 0 0 24px}
#campus-schedule-course-metadata{border-top:1px solid var(--border);padding-top:12px;color:var(--text-muted);font-size:var(--fs-small)}
.preview-title{display:flex;justify-content:space-between;align-items:center;gap:8px}
.preview-title h3{font-size:var(--fs-small)}
.text-button{color:var(--accent-ink);text-align:start}.text-button:hover{text-decoration:underline}
.day-switch{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:2px;background:var(--surface-2);border-radius:var(--radius-sm);padding:3px}
.day-switch button{padding:5px 1px;color:var(--text-muted);font-size:var(--fs-caption);min-height:34px}
.day-switch button.is-selected{background:var(--surface);border-radius:var(--radius-sm);color:var(--accent-ink);font-weight:650}
.day-switch small{display:block;font-size:11px}
.day-classes{list-style:none;padding:0;margin:0;display:grid;gap:5px}
.day-course{display:flex;flex-wrap:wrap;gap:4px 9px;align-items:center;text-align:start;width:100%;padding:6px;border:1px solid var(--border);border-radius:var(--radius-sm);overflow-wrap:anywhere}
.day-course[aria-pressed=true]{border-color:var(--accent-border);background:var(--accent-soft)}
.day-course span,.day-course small{font-size:var(--fs-caption);color:var(--text-muted)}
.grid-toggle{justify-self:start;padding:4px 0}.desktop-grid{--course-grid-unit-width:48px;overflow-x:auto;min-width:0}.desktop-grid :deep(.micro-wrap){min-width:420px}
.desktop-grid :deep(.unit-col){white-space:nowrap;font-size:10px;overflow:hidden;text-overflow:ellipsis}.campus-schedule button:focus-visible,.desktop-grid:focus-visible{outline:2px solid var(--accent-ink);outline-offset:1px}

</style>
