// features/portal/api.ts —— 学校教学平台（TronClass）的公告与待办（只读）
//
// ★ 数据全部由后端代理：服务端用项目登录会话里的学校票据换出教学平台会话，
//   替浏览器去读接口。前端拿不到、也不需要任何学校 cookie。
// ★ 不调用 /notifications/read 之类的学校写接口 —— 打开详情会把
//   学校侧状态改成「已读」，所以条目只给标题、时间、链接，不做内容预览。
import api from '@/api/client'

/** 条目类别（后端归一化后的值，决定图标与标签语义）。 */
export type PortalKind = 'homework' | 'bulletin' | 'activity' | 'grade' | 'other'

/** 一条待办 / 公告 / 通知的统一形状。 */
export interface PortalItem {
  id: string
  kind: PortalKind
  title: string
  course_name?: string | null
  course_id?: number | null
  author?: string | null
  /** 发布或发生时间（ISO，UTC） */
  at?: string | null
  /** 截止时间（只有待办有） */
  due?: string | null
  /** 学校站点上的可点链接；公告没有单条链接，落到公告列表页 */
  url?: string | null
  unread?: boolean
  type?: string
  source: 'todo' | 'bulletin' | 'notification'
}

export interface PortalIdentity {
  user_id?: string | null
  name?: string | null
}

export interface PortalOverview {
  identity: PortalIdentity
  todos: PortalItem[]
  bulletins: PortalItem[]
  notifications: PortalItem[]
  counts: { todos: number; bulletins: number; unread_notifications: number }
  fetched_at: string
}

export interface PortalPushState {
  connected: boolean
  subscribers: number
  state: string
}

export interface PortalStatus {
  session_ready: boolean
  push: PortalPushState
  identity: PortalIdentity
}

/** 合并读取待办 + 课程公告 + 通知（服务端串行打三个学校接口，超时给足）。 */
export async function fetchOverview(signal?: AbortSignal) {
  return (await api.get<PortalOverview>('/portal/overview', { timeout: 25000, signal })).data
}

/** 进入页面时同步一次，同时提交邮件候选。 */
export async function refreshOverview(signal?: AbortSignal) {
  return (await api.post<PortalOverview>('/portal/overview/refresh', null, { timeout: 25000, signal })).data
}

/** 会话与实时通道状态（诊断用，也用于判断「要不要先登录学校账号」）。 */
export async function fetchStatus() {
  return (await api.get<PortalStatus>('/portal/status', { timeout: 15000 })).data
}

/** /portal/mfa/start 的回包：required=false 表示学校已经信任本设备，无需再验证。 */
export interface PortalMfaStart {
  required: boolean
  /** 学校声明的验证方式代码（'3' = 短信） */
  kind?: string
  /** 验证方式的中文名，由后端按学校页面给出 */
  channel?: string
  /** 掩码后的学校账号，让用户确认收到的验证码属于哪个号 */
  account?: string
}

/**
 * 发一条教学平台二次认证动态码。
 * ★ 只有「学校把教学平台配置成需要多因子认证」时才需要这一步；发码动作本身
 *   不改学校任何业务数据，失败也不影响已经可用的教务功能（如空教室查询）。
 */
export async function startPortalMfa(signal?: AbortSignal) {
  return (await api.post<PortalMfaStart>('/portal/mfa/start', {}, { timeout: 30000, signal })).data
}

/** 回填动态码并让学校信任本设备；成功后后端会自动清掉换票缓存。 */
export async function verifyPortalMfa(code: string, signal?: AbortSignal) {
  return (await api.post<{ ok: boolean; account?: string }>('/portal/mfa/verify', { code }, { timeout: 30000, signal })).data
}
