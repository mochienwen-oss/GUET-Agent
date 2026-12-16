<template>
  <div class="modal-mask" @click.self="emit('cancel')">
    <div class="modal">
      <div class="modal-title">{{ $t('adminDocs.docManager.renameCategory') }}</div>
      <div class="modal-desc">{{ $t('adminDocs.docManager.renameDesc', { from }) }}</div>
      <label class="modal-field floating-field">
        <input v-model="to" class="modal-input floating-field__control" placeholder=" "
          @keydown.enter.prevent="emit('confirm')" />
        <span class="floating-field__label">{{ $t('adminDocs.docManager.newCategoryPlaceholder') }}</span>
      </label>
      <div class="modal-actions">
        <button class="modal-btn cancel" @click="emit('cancel')">{{ $t('common.action.cancel') }}</button>
        <button class="modal-btn ok" :disabled="!to.trim()" @click="emit('confirm')">
          {{ $t('common.action.confirm') }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
// DocRenameCategoryDialog —— 分类重命名弹窗。输入值仍归 DocManager 的 renamingCat 持有。
defineProps<{ from: string }>()
const to = defineModel<string>('to', { required: true })
const emit = defineEmits<{ (e: 'cancel'): void; (e: 'confirm'): void }>()
</script>

<style scoped src="./catalog-dialog.css"></style>
