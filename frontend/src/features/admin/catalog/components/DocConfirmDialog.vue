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

<style scoped src="./catalog-dialog.css"></style>

<style scoped>
.modal-btn.danger {
  background: var(--danger);
  color: var(--text-on-accent);
}
.modal-btn.danger:disabled {
  opacity: 0.6;
}
</style>
