<script setup lang="ts">
import { ref } from 'vue'
import Icon from '@/components/common/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppTag from '@/components/ui/AppTag.vue'
import AppSkeleton from '@/components/ui/AppSkeleton.vue'
import { clockText, dateText, isOverdue, isSoon, parseAt } from '@/features/campus/portal/format'

export interface ServicePortalItem {
  id: string
  canOpen?: boolean
  title: string
  course_name?: string | null
  at?: string | null
  due?: string | null
  unread?: boolean
  newLocal?: boolean
  source?: 'todo' | 'bulletin' | 'notification'
}

defineProps<{
  section: 'todos' | 'notifications'
  items?: ServicePortalItem[]
  loading: boolean
  state: 'idle' | 'ready' | 'unavailable' | 'failed'
  note?: string
}>()
defineEmits<{ refresh: []; open: [item:ServicePortalItem] }>()
const expanded = ref<string>()
const rowKey = (item:ServicePortalItem) => `${item.source}:${item.id}`
const when = (value?: string | null) => {
  const at = parseAt(value)
  return at ? `${dateText(at)} ${clockText(at)}` : '未提供时间'
}
</script>

<template>
  <div class="portal-list">
    <div class="toolbar">
      <AppButton id="campus-services-portal-refresh" size="sm" variant="secondary" :loading="loading"
        :disabled="loading" icon="refresh" title="读取学校记录，不改变已读状态"
        aria-description="仅读取学校记录，不改变已读状态" @click="$emit('refresh')">刷新</AppButton>
      <slot name="refresh-options" />
    </div>
    <p v-if="note" class="portal-note" role="status">{{ note }}</p>
    <AppSkeleton v-if="loading && !items?.length" :lines="3" />
    <ul v-else-if="items?.length" class="list">
      <li v-for="(item, index) in items" :key="rowKey(item)" class="item">
        <button type="button" class="row" :aria-expanded="expanded === rowKey(item)"
          :aria-controls="`campus-services-portal-details-${index}`"
          @click="expanded = expanded === rowKey(item) ? undefined : rowKey(item)">
          <span class="mark" :class="{ fresh: item.unread || item.newLocal }" aria-hidden="true" />
          <span class="main">
            <strong>{{ item.title }}</strong>
            <small>{{ item.source === 'bulletin' ? '课程公告 · ' : '' }}{{ item.course_name ? item.course_name + ' · ' : '' }}{{ when(item.due || item.at) }}</small>
          </span>
          <AppTag v-if="isOverdue(item.due)" tone="seal">已截止</AppTag>
          <AppTag v-else-if="isSoon(item.due)" tone="data">即将截止</AppTag>
          <Icon name="chevronDown" :size="15" aria-hidden="true" />
        </button>
        <dl v-if="expanded === rowKey(item)" :id="`campus-services-portal-details-${index}`" class="detail">
          <dt>课程</dt><dd>{{ item.course_name || '未提供课程' }}</dd>
          <dt>发布时间</dt><dd>{{ when(item.at) }}</dd>
          <template v-if="section === 'todos'"><dt>截止时间</dt><dd>{{ when(item.due) }}</dd></template>
          <template v-else><dt>类别</dt><dd>{{ item.source === 'bulletin' ? '课程公告' : '通知' }}</dd><dt>学校侧状态</dt><dd>{{ item.source === 'bulletin' ? '学校未提供已读状态' : item.unread == null ? '未提供' : item.unread ? '未读' : '已读' }}</dd></template>
          <dt>详情</dt><dd>
            <AppButton v-if="item.canOpen && item.source" size="sm" variant="link" icon="external"
              class="campus-portal-open-item" :disabled="loading" @click="$emit('open',item)">打开教学平台原页</AppButton>
            <span v-else>没有可核验的原页</span>
          </dd>
        </dl>
      </li>
    </ul>
    <p v-else-if="state === 'ready'" class="empty">{{ section === 'todos' ? '暂时没有待办' : '暂时没有通知' }}</p>
  </div>
</template>

<style scoped>
.toolbar { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2) var(--space-3); flex-wrap: wrap; }
.portal-note, .empty { margin: var(--space-3) 0 0; color: var(--text-muted); font-size: var(--fs-small); }
.list { margin: var(--space-2) 0 0; padding: 0; list-style: none; }
.item + .item { border-top: 1px solid var(--border); }
.row { width: 100%; display: flex; align-items: center; gap: var(--space-3); padding: var(--space-3);
  background: transparent; color: inherit; border: 0; border-radius: var(--radius-md); text-align: left; font: inherit; cursor: pointer; }
.row:hover { background: var(--surface-2); }
.row:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.main { display: grid; flex: 1; gap: var(--space-1); min-width: 0; overflow-wrap: anywhere; }
.main strong { font-weight: 550; }
.main small { color: var(--text-muted); }
.mark { width: 2px; height: 22px; background: var(--border-strong); border-radius: 2px; }
.mark.fresh { background: var(--accent); }
.detail { display: grid; grid-template-columns: max-content minmax(0,1fr); gap: var(--space-2) var(--space-4);
  padding: var(--space-3); margin: 0 0 var(--space-3) var(--space-6); background: var(--surface-2); border-radius: var(--radius-md);
  font-size: var(--fs-small); overflow-wrap: anywhere; }
.detail dt { color: var(--text-muted); }
.detail dd { margin: 0; }
</style>
