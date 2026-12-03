<template>
  <div v-if="files.length" class="result-files">
    <!-- 会话文件：用户上传的表格、工具产出的结果，都挂在本条消息**下方**。
         用户消息里它是「刚发出去的那个附件」，助手消息里它是「生成的结果」。 -->
    <button v-for="file in files" :key="file.file_id" class="result-file"
      :title="$t('chat.message.downloadFile', { name: file.filename })" @click="download(file)">
      <span class="result-file-ic"><Icon name="file" :size="13" /></span>
      <span class="result-file-text">
        <span class="result-file-name">{{ file.filename }}</span>
        <span class="result-file-meta">{{ file.role === 'result' ? $t('chat.message.resultFile') : $t('chat.message.uploadedFile') }}<template v-if="file.size"> · {{ fileSize(file.size) }}</template></span>
      </span>
    </button>
  </div>
</template>

<script setup lang="ts">
import type { ChatFileRef } from '@/features/artifacts/types'
import { downloadChatFile } from '@/features/artifacts/api'
import Icon from '@/components/common/Icon.vue'
import { useI18n } from 'vue-i18n'

defineProps<{ files: ChatFileRef[] }>()

const emit = defineEmits<{
  (e: 'error', message: string): void
}>()

const { t } = useI18n()

async function download(file: ChatFileRef) {
  try {
    await downloadChatFile(file)
  } catch (error: any) {
    emit('error', (error as { message?: string } | undefined)?.message || t('chat.message.downloadFailed'))
  }
}

/** 文件体积：B / KB / MB，只保留有意义的小数位。 */
function fileSize(bytes: number) {
  const size = Number(bytes || 0)
  if (size < 1024) return `${size} B`
  if (size < 1048576) return `${(size / 1024).toFixed(size < 10240 ? 1 : 0)} KB`
  return `${(size / 1048576).toFixed(1)} MB`
}
</script>

<style scoped>
.result-files {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 10px 0 2px;
}
.result-file {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: 300px;
  padding: 6px 10px 6px 6px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface-2);
  color: var(--text);
  font-size: 12px;
  cursor: pointer;
  text-align: left;
}
.result-file-ic {
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  flex: none;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--accent-ink);
}
.result-file-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
  line-height: 1.35;
}
.result-file-name {
  font-weight: 500;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.result-file-meta {
  font-size: 11px;
  color: var(--text-faint);
}
.result-file:hover {
  border-color: var(--accent-border);
  color: var(--accent-ink);
}
</style>
