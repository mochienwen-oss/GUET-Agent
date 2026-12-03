<template>
  <div class="toolbar">
    <span class="hint">{{ $t('adminDocs.docManager.hint') }}</span>
    <div class="actions">
      <button class="btn btn-line" @click="emit('refresh')"><Icon name="refresh" :size="14" /> {{ $t('common.action.refresh') }}</button>
    </div>
  </div>
</template>

<script setup lang="ts">
// DocToolbar —— 知识库文档管理的工具条：说明文案 + 刷新入口。
// 只上报刷新意图，取数与 loading 留在 DocManager。
import Icon from '@/components/common/Icon.vue'

const emit = defineEmits<{ (e: 'refresh'): void }>()
</script>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
}
.hint {
  font-size: var(--fs-small);
  color: var(--text-muted);
  flex: 1;
  min-width: 200px;
}
.actions {
  display: flex;
  gap: var(--space-2);
}

/* —— 通用按钮 —— */
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 38px;
  padding: 0 15px;
  border-radius: var(--radius-md);
  font-size: var(--fs-body);
  font-weight: 500;
  white-space: nowrap;
}
.btn-line {
  border: 1px solid var(--border-strong);
  color: var(--text);
}
.btn-line:hover:not(:disabled) {
  background: var(--surface-2);
}
.btn-line:disabled {
  color: var(--text-faint);
}
</style>
