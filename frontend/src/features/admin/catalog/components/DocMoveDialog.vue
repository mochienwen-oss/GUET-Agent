<template>
  <div class="modal-mask" @click.self="emit('cancel')">
    <div class="modal">
      <div class="modal-title">{{ $t('adminDocs.docManager.moveTitle') }}</div>
      <div class="modal-desc">{{ $t('adminDocs.docManager.moveDesc', { title }) }}</div>
      <label class="modal-field floating-field">
        <input v-model="category" class="modal-input floating-field__control" list="cat-list"
          placeholder=" " @keydown.enter.prevent="emit('confirm')" />
        <span class="floating-field__label">{{ $t('admin.document.category') }}</span>
      </label>
      <div class="modal-actions">
        <button class="modal-btn cancel" @click="emit('cancel')">{{ $t('common.action.cancel') }}</button>
        <button class="modal-btn ok" @click="emit('confirm')">{{ $t('common.action.confirm') }}</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
// DocMoveDialog —— 移动分类弹窗。目标分类仍归 DocManager 的 moving 持有。
defineProps<{ title: string }>()
const category = defineModel<string>('category', { required: true })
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
.modal-field { margin-bottom: 16px; --floating-inset: 14px; }
.modal-input {
  width: 100%;
  height: 42px;
  padding: 0 13px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-lg);
  background: var(--surface);
  color: var(--text);
  font-size: var(--fs-body);
}
.modal-input:focus {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft);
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
.modal-btn.ok {
  background: var(--accent);
  color: var(--text-on-accent);
}
.modal-btn.ok:hover:not(:disabled) {
  background: var(--accent-hover);
}
.modal-btn.ok:disabled {
  background: var(--surface-2);
  color: var(--text-faint);
}
</style>
