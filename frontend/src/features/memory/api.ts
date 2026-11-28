// api/memories.ts —— 个人中心的长期记忆
//
// 记忆由后台抽取任务写入，前端只做列表与删除；归属由后端会话决定，
// 这里不传 user_id，也不缓存跨会话结果。
import api from '@/api/client'

export type MemoryKind = 'profile' | 'preference' | 'ongoing_goal' | 'reference'
export type MemoryStatus = 'active' | 'legacy' | 'disputed' | 'expired'

export interface MemoryItem {
  id: string
  text: string
  kind: MemoryKind
  status: MemoryStatus | string
  valid_until?: string | null
  source_message_ids?: number[]
  observed_at?: string | null
  updated_at?: string | null
}

export interface MemoryPage {
  status: 'success' | 'error'
  memories: MemoryItem[]
  has_more: boolean
  next_offset: number
}

export async function listMemories(offset = 0, limit = 50) {
  return (await api.get<MemoryPage>('/memories', { params: { offset, limit } })).data
}

export async function forgetMemories(ids: string[]) {
  return (await api.post<{ status: string; deleted?: number }>('/memories/forget', { ids })).data
}

export async function forgetAllMemories() {
  return (await api.post<{ status: string; deleted?: number }>('/memories/forget',
    { all: true, confirm: 'FORGET' })).data
}
