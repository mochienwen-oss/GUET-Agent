import { defineStore } from 'pinia'
import type { Pinia } from 'pinia'
import { computed, ref, watch } from 'vue'
import api from '@/api/client'
import { t } from '@/locales'
import { useAuthStore } from '@/stores/auth'
import { useChatStore } from '@/features/chat/store'
import { queryFreeClassroom, getCourseTable, syncCourseTable,
  type CampusQuery, type CampusStatus, type CourseTableData } from '@/features/campus/api'

// ★ 状态文案不放这里硬编码：store 里用脚本域取词 t()，语言切换后 computed 会跟着变。
const STATUS_KEYS: Record<string, string> = {
  awaiting_login: 'campus.status.awaitingLogin',
  completed: 'campus.status.completed',
  failed: 'campus.status.failed',
}
const HINT_KEYS: Record<string, string> = {
  awaiting_login: 'campus.hint.awaitingLogin',
  completed: 'campus.hint.completed',
  failed: 'campus.hint.failed',
}
/** 后端把「会话缺失/过期」写成中文回包；这里是前端唯一需要看文案做分支的地方。 */
const NEEDS_LOGIN = /登录|会话|login|session/i

export const useCampusStore = defineStore('campus', () => {
  const auth = useAuthStore(), chat = useChatStore()
  const taskId = ref(''), service = ref('')
  const conversationId = ref<number | null>(null)
  const status = ref<CampusStatus['status'] | ''>(''), detail = ref(''), querying = ref(false)
  let sequence = 0
  const serviceName = computed(() =>
    service.value === 'empty_classroom' ? t('campus.service.freeClassroom') : t('campus.service.generic'),
  )
  const statusText = computed(() =>
    STATUS_KEYS[status.value] ? t(STATUS_KEYS[status.value]) : t('campus.status.idle'),
  )
  const statusHint = computed(() => (HINT_KEYS[status.value] ? t(HINT_KEYS[status.value]) : ''))
  const awaiting = computed(() => status.value === 'awaiting_login')
  const active = computed(() => !!taskId.value && conversationId.value === chat.currentId)

  function foundText(total: number) {
    return t('campus.result.found', { n: total })
  }

  function clear() {
    sequence++
    taskId.value = ''; service.value = ''; conversationId.value = null
    status.value = ''; detail.value = ''; querying.value = false
  }

  /** campus_action 入口：任务已由后端创建，这里直接走 HTTP 查询。 */
  async function open(id: string, svc: string, pendingQuery?: CampusQuery) {
    clear()
    taskId.value = id
    service.value = svc
    conversationId.value = chat.currentId
    if (pendingQuery) void query(pendingQuery)
    else detail.value = t('campus.hint.missingQuery')
  }

  // ★ 查询走服务端接口：教务的 free-list 是纯 HTTP JSON，服务端在用户登录学校
  //   账号时已把会话留下（remember_session），浏览器里直接调就行。
  async function query(spec: CampusQuery) {
    const marker = auth.sessionMarker
    const requestTask = taskId.value
    const requestConversation = conversationId.value
    if (!marker || !requestTask || requestConversation === null || requestConversation !== chat.currentId) return
    const request = ++sequence
    const isCurrent = () => request === sequence && marker === auth.sessionMarker
      && requestTask === taskId.value && requestConversation === chat.currentId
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
      if (!isCurrent()) return
      status.value = 'completed'
      detail.value = foundText(data.summary.total)
      // 结果落库成一条助手消息，刷新页面/切会话后仍在（复用现有的 result 接口）
      await api.post(`/campus/tasks/${requestTask}/result`, {
        date: data.date, units: data.units, summary: data.summary, query: spec,
      }).catch(() => { /* 落库失败不影响本次展示 */ })
      if (isCurrent()) await chat.loadMessages(requestConversation, isCurrent)
    } catch (error: unknown) {
      if (!isCurrent()) return
      const message = (error as { response?: { data?: { error?: string } }; message?: string })
      const text = message.response?.data?.error || message.message || t('campus.error.query')
      // 会话缺失或过期 → 引导去登录，而不是笼统报错
      status.value = NEEDS_LOGIN.test(text) ? 'awaiting_login' : 'failed'
      detail.value = text
    } finally {
      if (isCurrent()) querying.value = false
    }
  }
  // —— 课程表：欢迎页搜索框下方的表格 + 手动/自动同步 ——
  // · 会话恢复/登录 → 读后端缓存展示（不直接打学校接口）；
  // · 进入已登录页面 → AppLayout 自动同步一遍；
  // · 「同步」按钮 → 同一个 syncTable()；
  // · 428（学校会话缺失/过期）静默失败，在卡片上留提示，不影响缓存展示。
  const courseTable = ref<CourseTableData | null>(null)
  const tableSyncing = ref(false)
  const tableHint = ref('')
  let account = 0
  let tableRevision = 0
  let tableRequests = new AbortController()

  watch(() => auth.sessionMarker, () => {
    account += 1
    tableRequests.abort()
    tableRequests = new AbortController()
    clear()
    courseTable.value = null
    tableHint.value = ''
    tableSyncing.value = false
  }, { flush: 'sync' })

  async function loadCourseTable() {
    if (!auth.sessionMarker) return
    const requestAccount = account
    const cachedRevision = tableRevision
    try {
      const { table } = await getCourseTable(tableRequests.signal)
      if (requestAccount === account && cachedRevision === tableRevision) courseTable.value = table
    } catch { /* 网络问题不阻塞界面，保留上一次数据 */ }
  }

  async function syncTable(semesterId?: number, notificationBatch?: boolean) {
    if (!auth.sessionMarker || tableSyncing.value) return
    const requestAccount = account
    tableSyncing.value = true
    tableHint.value = ''
    try {
      const table = await syncCourseTable(semesterId, notificationBatch, tableRequests.signal)
      if (requestAccount === account) {
        tableRevision += 1
        courseTable.value = table
      }
    } catch (error: unknown) {
      if (requestAccount !== account) return
      const e = error as { response?: { data?: { error?: string } }; message?: string }
      const text = e.response?.data?.error || e.message || t('campus.error.sync')
      tableHint.value = NEEDS_LOGIN.test(text) ? t('campus.table.needLogin') : text
    } finally {
      if (requestAccount === account) tableSyncing.value = false
    }
  }

  function initSchedule() {
    watch(() => auth.sessionMarker, (marker) => {
      if (!marker) return
      // 先展示缓存，外壳负责从学校更新。
      void loadCourseTable()
    }, { immediate: true })
    // 切会话：恢复该会话最近的校园任务状态（结果已落库的显示完成态）。
    watch(() => chat.currentId, async id => {
      if (id === conversationId.value) return
      clear()
      const request = sequence
      if (!id || !auth.sessionMarker) return
      try {
        const { data } = await api.get(`/conversations/${id}/campus-task`)
        if (request !== sequence || !data.task) return
        taskId.value = data.task.task_id; service.value = data.task.service
        conversationId.value = id
        if (data.task.result?.summary) {
          status.value = 'completed'
          detail.value = foundText(data.task.result.summary.total)
        }
      } catch { /* 没有可用校园任务的会话保持普通聊天界面 */ }
    }, { immediate: true, flush: 'sync' })
  }

  return { taskId, service, status, detail, querying, serviceName, statusText, statusHint, awaiting, active,
    courseTable, tableSyncing, tableHint,
    initSchedule, loadCourseTable, syncTable, open, query }
})

export function installCampus(pinia?: Pinia) {
  useCampusStore(pinia).initSchedule()
}
