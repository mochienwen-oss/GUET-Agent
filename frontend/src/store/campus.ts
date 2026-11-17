import { defineStore } from 'pinia'
import type { Pinia } from 'pinia'
import { computed, ref, watch } from 'vue'
import api from '../api'
import { useAuthStore } from './auth'
import { useChatStore } from './chat'
import { queryFreeClassroom, getCourseTable, syncCourseTable,
  type CampusQuery, type CampusStatus, type CourseTableData } from '../api/campus'

const STATUS_TEXT: Record<string, string> = {
  awaiting_login: '等待登录', completed: '查询已完成', failed: '未能完成',
}
const STATUS_HINT: Record<string, string> = {
  awaiting_login: '请先登录学校账号，登录后会自动继续查询。',
  completed: '查询已完成，结果以学校页面实际显示为准。',
  failed: '学校接口未能完成查询，请稍后重试。',
}

export const useCampusStore = defineStore('campus', () => {
  const auth = useAuthStore(), chat = useChatStore()
  const taskId = ref(''), service = ref('')
  const conversationId = ref<number | null>(null)
  const status = ref<CampusStatus['status'] | ''>(''), detail = ref(''), querying = ref(false)
  let sequence = 0
  const serviceName = computed(() => service.value === 'empty_classroom' ? '空教室查询' : '校园服务')
  const statusText = computed(() => STATUS_TEXT[status.value] || '等待查询条件')
  const statusHint = computed(() => STATUS_HINT[status.value] || '')
  const awaiting = computed(() => status.value === 'awaiting_login')
  const active = computed(() => !!taskId.value && conversationId.value === chat.currentId)

  function clear() {
    sequence++
    taskId.value = ''; service.value = ''; conversationId.value = null
    status.value = ''; detail.value = ''; querying.value = false
  }

  /** campus_action 入口：任务已由后端创建，这里直接走 HTTP 查询。 */
  async function open(id: string, svc: string, pendingQuery?: CampusQuery) {
    taskId.value = id
    service.value = svc
    conversationId.value = chat.currentId
    if (pendingQuery) void query(pendingQuery)
    else detail.value = '缺少查询条件，请把时间和时段再说一次'
  }

  // ★ 查询走服务端接口：教务的 free-list 是纯 HTTP JSON，服务端在用户登录学校
  //   账号时已把会话留下（remember_session），浏览器里直接调就行。
  async function query(spec: CampusQuery) {
    if (!auth.sessionMarker) return
    querying.value = true
    try {
      const date = String(spec.date || spec.start_date || '').slice(0, 10)
      const data = await queryFreeClassroom({
        date,
        units: spec.units,
        period: spec.period,
        buildingId: spec.building,
        seats: spec.seats ?? undefined,
        campusId: spec.campusId,
      })
      status.value = 'completed'
      detail.value = `已查到 ${data.summary.total} 间空闲教室`
      // 结果落库成一条助手消息，刷新页面/切会话后仍在（复用现有的 result 接口）
      if (taskId.value) {
        await api.post(`/campus/tasks/${taskId.value}/result`, {
          date: data.date, units: data.units, summary: data.summary, query: spec,
        }).catch(() => { /* 落库失败不影响本次展示 */ })
        if (chat.currentId) await chat.loadMessages(chat.currentId)
      }
    } catch (error: any) {
      const message = error?.response?.data?.error || error?.message || '查询失败'
      // 会话缺失或过期 → 引导去登录，而不是笼统报错
      status.value = /登录|会话/.test(message) ? 'awaiting_login' : 'failed'
      detail.value = message
    } finally {
      querying.value = false
    }
  }
  // —— 课程表：欢迎页搜索框下方的表格 + 手动/自动同步 ——
  // · 会话恢复/登录 → 读后端缓存展示（不直接打学校接口）；
  // · 每次登录成功 → Login.vue 调 syncTable() 自动同步一遍；
  // · 「同步」按钮 → 同一个 syncTable()；
  // · 428（学校会话缺失/过期）静默失败，在卡片上留提示，不影响缓存展示。
  const courseTable = ref<CourseTableData | null>(null)
  const tableSyncing = ref(false)
  const tableHint = ref('')

  async function loadCourseTable() {
    try {
      courseTable.value = (await getCourseTable()).table
    } catch { /* 网络问题不阻塞界面，保留上一次数据 */ }
  }

  async function syncTable(semesterId?: number) {
    if (tableSyncing.value || !auth.sessionMarker) return
    tableSyncing.value = true
    tableHint.value = ''
    try {
      courseTable.value = await syncCourseTable(semesterId)
    } catch (error: any) {
      const message = error?.response?.data?.error || error?.message || '同步失败'
      tableHint.value = /登录|会话/.test(message) ? '需要学校账号登录后才能同步课表' : message
    } finally {
      tableSyncing.value = false
    }
  }

  function initSchedule() {
    watch(() => auth.sessionMarker, (marker) => {
      if (!marker) { clear(); courseTable.value = null; tableHint.value = ''; return }
      // 只读缓存。真正的「每次登录后同步」由 Login.vue 登录成功后调 syncTable() 显式触发，
      // 这里再自动同步会与之撞车（两个请求同时打教务）。
      void loadCourseTable()
    }, { immediate: true })
    // 切会话：恢复该会话最近的校园任务状态（结果已落库的显示完成态）。
    watch(() => chat.currentId, async id => {
      if (id === conversationId.value) return
      const request = ++sequence
      taskId.value = ''; service.value = ''; conversationId.value = null
      status.value = ''; detail.value = ''
      if (!id || !auth.sessionMarker) return
      try {
        const { data } = await api.get(`/conversations/${id}/campus-task`)
        if (request !== sequence || !data.task) return
        taskId.value = data.task.task_id; service.value = data.task.service
        conversationId.value = id
        if (data.task.result?.summary) {
          status.value = 'completed'
          detail.value = `已查到 ${data.task.result.summary.total} 间空闲教室`
        }
      } catch { /* A conversation without an available task keeps the normal chat UI. */ }
    }, { immediate: true })
  }

  return { taskId, service, status, detail, querying, serviceName, statusText, statusHint, awaiting, active,
    courseTable, tableSyncing, tableHint,
    initSchedule, loadCourseTable, syncTable, open, query }
})

export function installCampus(pinia?: Pinia) {
  useCampusStore(pinia).initSchedule()
}
