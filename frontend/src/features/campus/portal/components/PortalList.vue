<template>
  <section class="list">
    <h3 class="list__title">
      {{ title }}
      <span v-if="items.length" class="list__count">{{ items.length }}</span>
    </h3>

    <AppSkeleton v-if="loading && !items.length" :lines="3" />

    <p v-else-if="!items.length" class="list__empty">{{ empty }}</p>

    <ul v-else class="list__items">
      <li v-for="item in items" :key="item.id" class="list__row">
        <button class="row" type="button" :title="item.title" @click="open(item)">
          <span class="row__mark" :class="{ 'is-new': isNew(item) }" aria-hidden="true" />
          <span class="row__main">
            <span class="row__title">{{ item.title }}</span>
            <span class="row__meta">
              <span v-if="item.course_name" class="row__course">{{ item.course_name }}</span>
              <span v-if="item.course_name && when(item)" class="row__sep" aria-hidden="true">·</span>
              <span v-if="when(item)" class="row__time">{{ when(item) }}</span>
            </span>
          </span>
          <AppTag v-if="isOverdue(item.due)" tone="seal">{{ $t('portal.due.overdue') }}</AppTag>
          <AppTag v-else-if="isSoon(item.due)" tone="data">{{ $t('portal.due.soon') }}</AppTag>
          <Icon name="external" :size="13" class="row__ext" />
        </button>
      </li>
    </ul>
  </section>
</template>

<script setup lang="ts">
// PortalList —— 门户条目的列表（待办与公告共用一套排版）。
//
// ★ 条目只读标题、时间、链接：学校门户的公告详情是弹窗，没有单条 URL，
//   所以点开一律去学校页面，不在本项目里做内容预览（首屏打开详情会把学校侧
//   状态改成已读，与「只读同步」冲突）。
// ★ 左侧的小竖线只在「上次查看之后新增」时出现 —— 这是列表里唯一的动效来源，
//   不用整行高亮：整行高亮会让 20 条列表像一片警报。
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import AppTag from '@/components/ui/AppTag.vue'
import AppSkeleton from '@/components/ui/AppSkeleton.vue'
import type { PortalItem } from '@/features/campus/portal/api'
import { clockText, dateText, dayOffset, isOverdue, isSoon, parseAt } from '@/features/campus/portal/format'

const props = withDefaults(
  defineProps<{ title: string; empty: string; items: PortalItem[]; loading?: boolean; seenAt?: number }>(),
  { loading: false, seenAt: 0 },
)

const { t } = useI18n()

const OFFSET_KEYS: Record<number, string> = {
  0: 'portal.time.today',
  1: 'portal.time.tomorrow',
  '-1': 'portal.time.yesterday',
}

function when(item: PortalItem): string {
  // 待办看截止时间（用户关心「什么时候必须交」），公告看发布时间。
  const date = parseAt(item.due || item.at)
  if (!date) return ''
  const offset = dayOffset(date)
  const day = offset === null ? dateText(date) : t(OFFSET_KEYS[offset])
  return day + ' ' + clockText(date)
}

function isNew(item: PortalItem): boolean {
  if (!props.seenAt) return false
  const at = parseAt(item.at)
  return !!at && at.getTime() > props.seenAt
}

function open(item: PortalItem) {
  if (!item.url) return
  window.open(item.url, '_blank', 'noopener')
}
</script>

<style scoped>
.list { display: flex; flex-direction: column; gap: var(--space-2); }
.list__title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0;
  padding: 0 var(--space-1);
  font-size: var(--fs-caption);
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--text-faint);
  text-transform: uppercase;
}
.list__count {
  display: inline-grid;
  place-items: center;
  min-width: 18px;
  height: 18px;
  padding: 0 var(--space-1);
  border-radius: var(--radius-chip);
  background: var(--surface-2);
  color: var(--text-muted);
  font-size: var(--fs-caption);
  letter-spacing: 0;
}
.list__empty {
  margin: 0;
  padding: var(--space-3) var(--space-1);
  font-size: var(--fs-footnote);
  color: var(--text-faint);
}
.list__items { display: flex; flex-direction: column; margin: 0; padding: 0; list-style: none; }
.list__row + .list__row { border-top: 1px solid var(--border); }

.row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: var(--space-2) var(--space-1);
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background var(--fast) var(--ease);
}
.row:hover { background: var(--surface-2); }
.row:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }

.row__mark {
  width: 2px;
  height: 22px;
  flex-shrink: 0;
  border-radius: var(--radius-pill);
  background: transparent;
}
.row__mark.is-new { background: var(--accent); }

.row__main { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; }
.row__title {
  font-size: var(--fs-footnote);
  font-weight: 500;
  line-height: 1.45;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.row__meta { display: flex; align-items: center; gap: 4px; min-width: 0; font-size: var(--fs-caption); color: var(--text-faint); }
.row__course { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 15em; }
.row__sep { opacity: 0.6; }
.row__time { flex-shrink: 0; font-variant-numeric: tabular-nums; }
.row__ext { flex-shrink: 0; color: var(--text-faint); opacity: 0; transition: opacity var(--fast) var(--ease); }
.row:hover .row__ext, .row:focus-visible .row__ext { opacity: 1; }
</style>
