<template>
  <div class="doc-table">
    <div v-if="groups.length === 0" class="empty-state">
      <strong>{{ $t('adminDocs.empty.title') }}</strong>
      {{ $t('adminDocs.empty.docsHint') }}
    </div>

    <div v-for="g in groups" :key="g.name" class="panel cat-group">
      <div class="cat-head" @click="emit('toggle', g.name)">
        <span class="cat-fold">
          <Icon :name="collapsed[g.name] ? 'chevronRight' : 'chevronDown'" :size="13" />
        </span>
        <Icon name="folder" :size="15" class="cat-icon" />
        <span class="cat-name">{{ g.name || $t('adminDocs.state.uncategorized') }}</span>
        <span class="cat-count num">{{ $t('adminDocs.docManager.groupCount', { n: g.items.length }) }}</span>
        <button
          v-if="g.name"
          class="cat-rename"
          :title="$t('adminDocs.docManager.renameCategory')"
          @click.stop="emit('rename-category', g.name)"
        >
          <Icon name="edit" :size="13" />
        </button>
      </div>
      <div v-if="!collapsed[g.name]" class="cat-body">
        <div v-for="d in g.items" :key="d.kind + d.id" class="doc-row">
          <Icon name="file" :size="15" class="doc-ic" />
          <span class="doc-title" :title="d.title">{{ d.title }}</span>
          <span v-if="d.pending" class="mini badge-pending num" :title="$t('adminDocs.doc.pendingAria', { n: d.pending })"
                @click="emit('review', d)">{{ $t('adminDocs.doc.pending', { n: d.pending }) }}</span>
          <span v-else-if="d.kind === 'corpus' && d.verified" class="mini badge-ok num">{{ $t('adminDocs.doc.verified', { n: d.verified }) }}</span>
          <div class="row-actions">
            <template v-if="d.kind === 'corpus'">
              <button class="mini" @click="emit('preview', d)">{{ $t('common.action.preview') }}</button>
              <button class="mini" @click="emit('edit-metadata', d)">{{ $t('admin.document.source') }}</button>
              <button class="mini" @click="emit('move', d)">{{ $t('adminDocs.docManager.move') }}</button>
            </template>
            <button v-else class="mini" @click="emit('review', d)">{{ $t('adminDocs.doc.review') }}</button>
            <button class="mini danger" @click="emit('delete', d)">{{ $t('common.action.delete') }}</button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
// DocTable —— 已入库文档列表（按分类分组 + 行操作）。
// 纯展示：分组数据、折叠状态由 DocManager 传入，所有行操作只上报意图。
import Icon from '@/components/common/Icon.vue'
import type { AssetRow } from '@/features/admin/review/api'

defineProps<{
  groups: Array<{ name: string; items: AssetRow[] }>
  collapsed: Record<string, boolean>
}>()

const emit = defineEmits<{
  (e: 'toggle', name: string): void
  (e: 'review', asset: AssetRow): void
  (e: 'preview', asset: AssetRow): void
  (e: 'edit-metadata', asset: AssetRow): void
  (e: 'move', asset: AssetRow): void
  (e: 'delete', asset: AssetRow): void
  (e: 'rename-category', name: string): void
}>()
</script>

<style scoped>
.doc-table {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

/* —— 空状态 —— */
.empty-state {
  padding: 44px 20px;
  text-align: center;
  color: var(--text-faint);
  font-size: var(--fs-small);
  line-height: 1.7;
  background: var(--surface);
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius-2xl);
}
.empty-state strong {
  display: block;
  color: var(--text-muted);
  font-size: var(--fs-lead);
  font-weight: 500;
  margin-bottom: 4px;
}

/* —— 分类分组 —— */
.panel {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-2xl);
  overflow: hidden;
}
.cat-head {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 12px 16px;
  background: var(--surface-2);
  cursor: pointer;
  user-select: none;
  font-size: var(--fs-body);
}
.cat-fold {
  display: inline-flex;
  align-items: center;
  color: var(--text-muted);
  width: 14px;
}
.cat-icon {
  color: var(--text-faint);
}
.cat-name {
  font-weight: 500;
}
.cat-count {
  margin-left: auto;
  color: var(--text-faint);
  font-size: var(--fs-footnote);
  font-weight: 400;
}
.cat-rename {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 6px;
  color: var(--text-muted);
  background: transparent;
}
.cat-rename:hover {
  background: var(--surface-3);
  color: var(--accent-ink);
}
.cat-body {
  background: var(--surface);
}
.doc-row {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 12px 16px;
  border-top: 1px solid var(--border);
  font-size: var(--fs-body);
}
.doc-ic {
  color: var(--text-faint);
}
.doc-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.row-actions {
  flex-shrink: 0;
  display: flex;
  gap: 2px;
}
.mini {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 32px;
  padding: 0 11px;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: var(--surface);
  color: var(--text-muted);
  font-size: var(--fs-small);
}
.mini:hover {
  border-color: var(--border-strong);
  color: var(--text);
  background: var(--surface-2);
}
.mini.danger:hover {
  color: var(--danger);
  border-color: var(--danger);
  background: transparent;
}
</style>
