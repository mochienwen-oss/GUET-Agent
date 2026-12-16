// store/chat.ts —— 会话与消息状态
import { defineStore } from 'pinia'
import { listConversations, getMessages, renameConversation, deleteConversation } from '@/features/chat/api'
import { composerSkill, type ChatSkill, type Conversation, type Message } from '@/features/chat/types'

function readPinnedIds(): number[] {
  try {
    return JSON.parse(localStorage.getItem('pinned_conversations') || '[]')
  } catch {
    return []
  }
}

export const useChatStore = defineStore('chat', {
  state: () => ({
    conversations: [] as Conversation[],
    messages: [] as Message[],
    currentId: null as number | null,
    streaming: false,
    activeSkill: null as ChatSkill | null,
    pptTaskId: null as string | null,
    pinnedIds: readPinnedIds(),
  }),
  actions: {
    async loadConversations() {
      this.conversations = await listConversations()
    },
    async loadMessages(id: number, shouldApply?: () => boolean) {
      const messages = await getMessages(id)
      if (shouldApply && !shouldApply()) return
      this.currentId = id
      this.messages = messages
      this.activeSkill = composerSkill([...messages].reverse().find(message => message.role === 'user')?.skill)
      this.pptTaskId = [...messages].reverse().find(message => message.ppt_task_id)?.ppt_task_id ?? null
    },
    newConversation() {
      this.currentId = null
      this.messages = []
      this.activeSkill = null
      this.pptTaskId = null
    },
    async rename(id: number, title: string) {
      await renameConversation(id, title)
      await this.loadConversations()
    },
    async remove(id: number) {
      await deleteConversation(id)
      if (this.currentId === id) this.newConversation()
      await this.loadConversations()
    },
    togglePin(id: number) {
      const i = this.pinnedIds.indexOf(id)
      if (i >= 0) this.pinnedIds.splice(i, 1)
      else this.pinnedIds.unshift(id)
      localStorage.setItem('pinned_conversations', JSON.stringify(this.pinnedIds))
    },
  },
})
