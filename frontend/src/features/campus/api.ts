// api/campus.ts —— 空教室查询与课表（服务端代查版）
//
// ★ 查询是纯 HTTP JSON 接口（教务的 free-list）：会话由服务端在登录时留存
//   （见 backend/security/school_auth.remember_session），任何浏览器都能直接查。
//   旧 Electron 内嵌学校视图已下线，不再参与查询。
import api from '@/api/client'

/** 一次空教室查询的参数（由模型翻译后经 campus_action 下发）。 */
export interface CampusQuery {
  start_date?: string
  end_date?: string
  weekdays?: string[]
  units?: string[]
  building?: string
  room?: string
  room_type?: string
  date?: string
  period?: 'morning' | 'noon' | 'afternoon' | 'evening'
  campusId?: number
  buildingId?: string
  seats?: number
}

/** 查询成功后回传的精简结果。 */
export interface CampusSummary {
  total: number
  buildings: Array<{ name: string; rooms: Array<{ code: string; name: string; type: string; seats: number; remark: string }> }>
}

/** 校园服务状态（HTTP 查询链实际产生的几种）。 */
export interface CampusStatus {
  taskId: string
  service?: string
  status: 'awaiting_login' | 'completed' | 'failed'
  detail?: string
  result?: CampusSummary
  resultDate?: string
}

export interface FreeClassroomResult {
  date: string
  units: string[]
  summary: CampusSummary
  /** 'server' 表示由后端代理查询 */
  source: string
}

export interface FreeClassroomBody {
  date: string
  /** 节次，优先于 period */
  units?: string[]
  /** 时段词：morning / noon / afternoon / evening */
  period?: string
  buildingId?: string
  seats?: number
  campusId?: number
}

export async function queryFreeClassroom(body: FreeClassroomBody) {
  return (await api.post<FreeClassroomResult>('/campus/free-classroom', body)).data
}

/** 网页端用来判断「还要不要先登录学校账号」，避免用户白问一次。 */
export async function campusSessionState() {
  return (await api.get<{ has_session: boolean; expires_in: number | null }>('/campus/session-state')).data
}

// —— 课程表（服务端同步版）——
// 数据来自教务 print-data 接口（抓包 2026-11-01），后端按用户落盘缓存。

export interface CourseActivity {
  lessonId?: number
  courseCode: string
  courseName: string
  courseType: string
  /** 1=周一 … 7=周日 */
  weekday: number
  startUnit: number
  endUnit: number
  startTime: string
  endTime: string
  weeksStr: string
  /** 哪些周有课，用于「本周」高亮 */
  weekIndexes: number[]
  room: string
  roomDescribe?: string
  building: string
  campus: string
  teachers: string[]
  credits?: number | null
}

export interface CourseSemester { id: number; nameZh: string; startDate: string; endDate: string }

export interface CourseTableData {
  semester: CourseSemester
  semesters?: CourseSemester[]
  student: { name: string; code: string; grade: string; department: string; major: string; adminclass: string }
  activities: CourseActivity[]
  /** 学校节次定义（time-table-layout）；indexNo=数据节号，nameZh=显示名（如"中午"、"5"） */
  layout?: { indexNo: number; nameZh: string }[]
  /** 选了但学校未排固定时段的教学班（实践/科研类，官网格子也不显示） */
  unplaced?: { lessonId: number; code: string; name: string; teachers: string[] }[]
  courseRemarks?: { courseName: string; remark: string }[]
  synced_at: string
}

/** 重新从教务系统拉一遍课表（需要学校会话；过期返回 428）。 */
export async function syncCourseTable(semesterId?: number, notificationBatch?: boolean, signal?: AbortSignal) {
  return (await api.post<CourseTableData>('/campus/course-table/sync', null, {
    params: { semesterId, notificationBatch },
    signal,
  })).data
}

/** 读取最近一次同步的课表；没同步过返回 table: null。 */
export async function getCourseTable(signal?: AbortSignal) {
  return (await api.get<{ table: CourseTableData | null }>('/campus/course-table', { signal })).data
}
