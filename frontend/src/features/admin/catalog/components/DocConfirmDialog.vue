<template>
  <div class="modal-mask" @click.self="emit('cancel')">
    <div class="modal">
      <div class="modal-title">{{ title }}</div>
      <div class="modal-desc">{{ desc }}</div>
      <div class="modal-actions">
        <button class="modal-btn cancel" @click="emit('cancel')">{{ $t('common.action.cancel') }}</button>
        <button class="modal-btn danger" :disabled="running" @click="emit('confirm')">
          {{ running ? $t('adminDocs.docManager.processing') : $t('common.action.confirm') }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
// DocConfirmDialog —— 通用二次确认弹窗（删除文档/培养方案共用）。
// 执行中的 running 与 confirm 动作由 DocManager 控制。
defineProps<{ title: string; desc: string; running: boolean }>()
const emit = defineEmits<{ (e: 'cancel'): void; (e: 'confirm'): void }>()
</script>

<style scoped>
/* —— 弹窗 —— */
.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(12, 14, 22, 0.42);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: var(--z-modal);
}
[data-theme='dark'] .modal-mask {
  background: rgba(0, 0, 0, 0.6);
}
.modal {
  width: 360px;
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 20px;
  padding: 22px;
  box-shadow: var(--shadow-lg);
}
.modal-title {
  font-weight: 600;
  font-size: var(--fs-lead);
  margin-bottom: 8px;
}
.modal-desc {
  font-size: var(--fs-small);
  color: var(--text-muted);
  margin-bottom: 14px;
  line-height: 1.7;
}
.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
}
.modal-btn {
  height: 38px;
  padding: 0 16px;
  border-radius: var(--radius-md);
  font-size: var(--fs-body);
}
.modal-btn.cancel {
  background: var(--surface-2);
  color: var(--text);
}
.modal-btn.cancel:hover {
  background: var(--surface-3);
}
.modal-btn.danger {
  background: var(--danger);
  color: var(--text-on-accent);
}
.modal-btn.danger:disabled {
  opacity: 0.6;
}
</style>
