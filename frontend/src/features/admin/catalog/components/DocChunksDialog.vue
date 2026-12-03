<template>
  <div class="modal-mask" @click.self="emit('close')">
    <div class="modal modal-chunks">
      <div class="modal-title">{{ $t('adminDocs.chunks.previewTitle', { title }) }}</div>
      <div class="modal-hint">{{ $t('adminDocs.chunks.hint', { n: chunks.length }) }}</div>
      <div class="chunks-list">
        <div v-for="(c, i) in chunks" :key="i" class="chunk">
          <span class="chunk-idx num">#{{ c.chunk_idx }}</span>
          <span class="chunk-text">{{ c.heading_path?.length ? c.heading_path.join(' / ') + '\n\n' : '' }}{{ c.text }}</span>
        </div>
        <div v-if="loading" class="chunks-loading">{{ $t('common.action.loading') }}</div>
        <div v-else-if="chunks.length === 0" class="chunks-loading">{{ $t('adminDocs.chunks.empty') }}</div>
      </div>
      <div class="modal-actions">
        <button class="modal-btn cancel" @click="emit('close')">{{ $t('common.action.close') }}</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
// DocChunksDialog —— 分块预览弹窗。chunks 与 loading 由 DocManager 拉取后下传。
interface Chunk {
  chunk_idx: number
  parent_id?: string | number
  heading_path?: string[]
  text: string
}

defineProps<{
  title: string
  chunks: Chunk[]
  loading: boolean
}>()

const emit = defineEmits<{ (e: 'close'): void }>()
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
.modal-chunks {
  width: 660px;
  max-width: 92vw;
  max-height: 82vh;
  display: flex;
  flex-direction: column;
}
.modal-hint {
  font-size: var(--fs-footnote);
  color: var(--text-faint);
  margin-bottom: 10px;
}
.chunks-list {
  overflow-y: auto;
  flex: 1;
  margin-bottom: 14px;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-height: 120px;
}
.chunk {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  padding: 11px 13px;
  display: flex;
  gap: 11px;
}
.chunk-idx {
  flex-shrink: 0;
  font-weight: 600;
  color: var(--accent-ink);
  font-size: var(--fs-footnote);
}
.chunk-text {
  font-size: var(--fs-small);
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
}
.chunks-loading {
  color: var(--text-faint);
  text-align: center;
  padding: 20px;
  font-size: var(--fs-small);
}
</style>
