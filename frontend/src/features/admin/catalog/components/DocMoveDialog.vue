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

<style scoped src="./catalog-dialog.css"></style>
