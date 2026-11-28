// mock/devMock.ts —— 开发环境专用的前端 Mock（无后端时预览界面与交互）
// 只在 `import.meta.env.DEV`（vite dev）下生效，生产构建下为 no-op。
import type { AxiosResponse, InternalAxiosRequestConfig } from 'axios'
import api from '@/api/client'
import { t } from '@/locales'
import type { CourseTableData } from '@/features/campus/api'
import type { PortalOverview } from '@/features/portal/api'

const MOCK_FLAG = 'guet_mock_preview'

let enabled = false
let originalAdapter: typeof api.defaults.adapter | undefined
let originalFetch: typeof window.fetch | undefined

interface MockConversation {
  id: number
  title: string
  updated_at: string
}
interface MockMessage {
  role: 'user' | 'assistant'
  content: string
}
let mockConversations: MockConversation[] = []
const mockMessages = new Map<number, MockMessage[]>()

const ALL_WEEKS = Array.from({ length: 18 }, (_, i) => i + 1)

function buildMockCourseTable(): CourseTableData {
  const ai = t('common.mock.courseAi')
  const alg = t('common.mock.courseAlg')
  const opt = t('common.mock.courseLinear')
  const prac = t('common.mock.coursePractice')
  const req = t('common.mock.courseTypeRequired')
  const campus = t('common.mock.campusHuajiang')
  const wks = t('common.mock.weeks1to16')
  return {
    semester: { id: 321, nameZh: t('common.mock.semesterName'), startDate: '2026-09-07', endDate: '2027-01-17' },
    semesters: [{ id: 321, nameZh: t('common.mock.semesterName'), startDate: '2026-09-07', endDate: '2027-01-17' }],
    student: {
      name: t('auth.preview.user'),
      code: '2400310101',
      grade: '2024',
      department: t('common.mock.studentDept'),
      major: t('common.mock.studentMajor'),
      adminclass: t('common.mock.studentClass'),
    },
    activities: [
      { lessonId: 101, courseCode: 'SAI2011', courseName: ai, courseType: req, weekday: 1, startUnit: 1, endUnit: 2, startTime: '08:25', endTime: '10:00', weeksStr: wks, weekIndexes: ALL_WEEKS, room: t('common.mock.roomA402'), building: t('common.mock.building11'), campus, teachers: [t('common.mock.teacherChen')] },
      { lessonId: 102, courseCode: 'CS2104', courseName: alg, courseType: req, weekday: 2, startUnit: 3, endUnit: 4, startTime: '10:25', endTime: '12:00', weeksStr: wks, weekIndexes: ALL_WEEKS, room: t('common.mock.roomB205'), building: t('common.mock.building16'), campus, teachers: [t('common.mock.teacherLin')] },
      { lessonId: 103, courseCode: 'MATH308', courseName: opt, courseType: req, weekday: 3, startUnit: 1, endUnit: 2, startTime: '08:25', endTime: '10:00', weeksStr: wks, weekIndexes: ALL_WEEKS, room: t('common.mock.roomC108'), building: t('common.mock.building17'), campus, teachers: [t('common.mock.teacherZhou')] },
      { lessonId: 104, courseCode: 'CS2104', courseName: alg, courseType: req, weekday: 4, startUnit: 6, endUnit: 7, startTime: '14:30', endTime: '16:05', weeksStr: wks, weekIndexes: ALL_WEEKS, room: t('common.mock.roomB205'), building: t('common.mock.building16'), campus, teachers: [t('common.mock.teacherLin')] },
      { lessonId: 105, courseCode: 'SAI2011', courseName: ai, courseType: req, weekday: 5, startUnit: 1, endUnit: 2, startTime: '08:25', endTime: '10:00', weeksStr: wks, weekIndexes: ALL_WEEKS, room: t('common.mock.roomA402'), building: t('common.mock.building11'), campus, teachers: [t('common.mock.teacherChen')] },
      { lessonId: 106, courseCode: 'MATH308', courseName: opt, courseType: req, weekday: 5, startUnit: 6, endUnit: 7, startTime: '14:30', endTime: '16:05', weeksStr: wks, weekIndexes: ALL_WEEKS, room: t('common.mock.roomC108'), building: t('common.mock.building17'), campus, teachers: [t('common.mock.teacherZhou')] },
      { lessonId: 107, courseCode: 'CS2104', courseName: alg, courseType: req, weekday: 5, startUnit: 10, endUnit: 11, startTime: '19:30', endTime: '21:10', weeksStr: wks, weekIndexes: ALL_WEEKS, room: t('common.mock.roomB205'), building: t('common.mock.building16'), campus, teachers: [t('common.mock.teacherLin')] },
    ],
    unplaced: [
      { lessonId: 199, code: 'SAI1090', name: `${prac} · ${t('common.mock.courseTypePractice')}`, teachers: [t('common.mock.teacherChen')] },
    ],
    synced_at: new Date().toISOString(),
  }
}

function buildMockPortalOverview(): PortalOverview {
  const now = Date.now()
  return {
    identity: { user_id: '2400310101', name: t('auth.preview.user') },
    todos: [
      {
        id: 'mock-todo-1',
        kind: 'homework',
        title: t('common.mock.todoLab'),
        course_name: t('common.mock.courseAi'),
        due: new Date(now + 18 * 3600 * 1000).toISOString(),
        source: 'todo',
      },
      {
        id: 'mock-todo-2',
        kind: 'homework',
        title: t('common.mock.todoQuiz'),
        course_name: t('common.mock.courseAlg'),
        due: new Date(now + 72 * 3600 * 1000).toISOString(),
        source: 'todo',
      },
    ],
    bulletins: [
      {
        id: 'mock-bul-1',
        kind: 'bulletin',
        title: t('common.mock.bulletinRoom'),
        course_name: t('common.mock.courseAi'),
        at: new Date(now - 2 * 3600 * 1000).toISOString(),
        source: 'bulletin',
      },
      {
        id: 'mock-bul-2',
        kind: 'bulletin',
        title: t('common.mock.bulletinPlan'),
        at: new Date(now - 26 * 3600 * 1000).toISOString(),
        source: 'bulletin',
      },
    ],
    notifications: [],
    counts: { todos: 2, bulletins: 2, unread_notifications: 0 },
    fetched_at: new Date().toISOString(),
  }
}

function makeResponse<T>(config: InternalAxiosRequestConfig, data: T): AxiosResponse<T> {
  return {
    data,
    status: 200,
    statusText: 'OK',
    headers: {},
    config,
  } as AxiosResponse<T>
}

function buildAnswer(question: string): string {
  const q = question || '……'
  return [
    t('common.mock.answerTitle'),
    '',
    t('common.mock.asked', { q }),
    '',
    t('common.mock.note'),
    '',
    t('common.mock.tableIntro'),
    '',
    `| ${t('common.mock.colService')} | ${t('common.mock.colHours')} | ${t('common.mock.colLocation')} |`,
    '| --- | --- | --- |',
    `| ${t('common.mock.valLibrary')} | ${t('common.mock.valLibHours')} | ${t('common.mock.valLibPlace')} |`,
    `| ${t('common.mock.valCanteen')} | ${t('common.mock.valCantHours')} | ${t('common.mock.valCantPlace')} |`,
    '',
    t('common.mock.tail'),
  ].join('\n')
}

function sleep(ms: number) {
  return new Promise<void>((resolve) => setTimeout(resolve, ms))
}

function mockChatStream(answer: string): Response {
  const encoder = new TextEncoder()
  const stream = new ReadableStream<Uint8Array>({
    async start(controller) {
      const tokens = answer.match(/[\s\S]{1,4}/g) || []
      for (const token of tokens) {
        controller.enqueue(encoder.encode(`data: ${JSON.stringify({ content: token })}\n\n`))
        await sleep(18)
      }
      controller.enqueue(encoder.encode('data: [DONE]\n\n'))
      controller.close()
    },
  })
  return new Response(stream, {
    status: 200,
    headers: { 'Content-Type': 'text/event-stream' },
  })
}

async function mockAdapter(config: InternalAxiosRequestConfig): Promise<AxiosResponse> {
  const method = (config.method || 'get').toLowerCase()
  const url = String(config.url || '')

  if (url === '/health' && method === 'get') {
    return makeResponse(config, { status: 'ok' })
  }
  if (url === '/auth/me' && method === 'get') {
    return makeResponse(config, { id: 0, username: '2400310101', name: t('auth.preview.user'), role: 'admin', csrf_token: 'preview-csrf' })
  }
  if (url === '/conversations' && method === 'get') {
    return makeResponse(config, mockConversations)
  }
  if (url === '/conversations' && method === 'post') {
    let title = ''
    try {
      title = JSON.parse(String(config.data)).title || ''
    } catch {
      /* ignore */
    }
    const conv: MockConversation = {
      id: Date.now(),
      title: title.slice(0, 30) || t('common.mock.newChat'),
      updated_at: new Date().toISOString(),
    }
    mockConversations.unshift(conv)
    return makeResponse(config, conv)
  }

  const messagesMatch = url.match(/^\/conversations\/(\d+)\/messages$/)
  if (messagesMatch && method === 'get') {
    return makeResponse(config, mockMessages.get(Number(messagesMatch[1])) || [])
  }
  const campusTaskMatch = url.match(/^\/conversations\/(\d+)\/campus-task$/)
  if (campusTaskMatch && method === 'get') {
    return makeResponse(config, { task: null })
  }

  const convMatch = url.match(/^\/conversations\/(\d+)$/)
  if (convMatch && method === 'patch') {
    const id = Number(convMatch[1])
    let title = ''
    try {
      title = JSON.parse(String(config.data)).title || ''
    } catch {
      /* ignore */
    }
    const c = mockConversations.find((x) => x.id === id)
    if (c) {
      c.title = title
      c.updated_at = new Date().toISOString()
    }
    return makeResponse(config, c || { id, title })
  }
  if (convMatch && method === 'delete') {
    const id = Number(convMatch[1])
    mockConversations = mockConversations.filter((x) => x.id !== id)
    mockMessages.delete(id)
    return makeResponse(config, { ok: true })
  }

  if (url === '/ppt/tasks' && method === 'get') {
    return makeResponse(config, [])
  }
  if (url === '/campus/session-state' && method === 'get') {
    return makeResponse(config, { has_session: true, expires_in: 5400 })
  }
  if (url === '/campus/course-table' && method === 'get') {
    return makeResponse(config, { table: buildMockCourseTable() })
  }
  if (url.startsWith('/campus/course-table/sync') && method === 'post') {
    return makeResponse(config, buildMockCourseTable())
  }
  if (url === '/portal/overview' && method === 'get') {
    return makeResponse(config, buildMockPortalOverview())
  }
  if (url === '/memories' && method === 'get') {
    return makeResponse(config, [])
  }
  if (url === '/memories/control' && method === 'get') {
    return makeResponse(config, { enabled: true })
  }

  if (url === '/admin/stats') {
    return makeResponse(config, {
      total_conversations: mockConversations.length,
      total_messages: Array.from(mockMessages.values()).reduce((n, arr) => n + arr.length, 0),
      document_count: 0,
      vector_count: 0,
      total_chunks: 0,
    })
  }
  if (url === '/admin/documents' && method === 'get') {
    return makeResponse(config, [])
  }
  if (url === '/admin/review/assets' && method === 'get') {
    return makeResponse(config, { assets: [] })
  }
  if (url === '/admin/review/staging/docs' && method === 'get') {
    return makeResponse(config, { docs: [] })
  }
  if (url === '/admin/review/queue' && method === 'get') {
    return makeResponse(config, { items: [] })
  }
  if (url === '/admin/test-retrieval' && method === 'post') {
    return makeResponse(config, { contexts: [], tier: 'low', reason: 'empty' })
  }

  return Promise.reject(new Error(t('common.mock.unsupported', { method: method.toUpperCase(), url })))
}

function mockFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const url = typeof input === 'string' ? input : (input as { url: string }).url
  if (url === '/api/chat') {
    let body: { message?: string; conversation_id?: number } = {}
    try {
      body = JSON.parse(String(init?.body ?? ''))
    } catch {
      /* ignore */
    }
    const question = body.message || ''
    const answer = buildAnswer(question)
    if (body.conversation_id != null) {
      const arr = mockMessages.get(body.conversation_id) || []
      arr.push({ role: 'user', content: question })
      arr.push({ role: 'assistant', content: answer })
      mockMessages.set(body.conversation_id, arr)
    }
    return Promise.resolve(mockChatStream(answer))
  }
  return (originalFetch as typeof fetch)(input, init)
}

export function enableDevMock(): void {
  if (!import.meta.env.DEV) return
  if (!enabled) {
    originalAdapter = api.defaults.adapter
    originalFetch = window.fetch
    api.defaults.adapter = mockAdapter
    window.fetch = mockFetch as typeof fetch
    enabled = true
  }
  localStorage.setItem(MOCK_FLAG, '1')
}

export function disableDevMock(): void {
  if (!enabled) return
  if (originalAdapter !== undefined) api.defaults.adapter = originalAdapter
  if (originalFetch !== undefined) window.fetch = originalFetch
  enabled = false
  localStorage.removeItem(MOCK_FLAG)
}

export function initDevMock(): void {
  if (import.meta.env.DEV && localStorage.getItem(MOCK_FLAG) === '1') {
    enableDevMock()
  }
}
