<template>
  <div class="sources-block">
    <div v-if="cited.length" class="sources" :aria-label="$t('chat.message.answerLabel')">
      <span class="source-label">{{ $t('chat.message.cited') }}</span>
      <button v-for="group in cited" :key="group.key" class="source-tag" @click="emit('open-source', group.source)"><Icon name="file" :size="12" /><span>{{ group.source.title || group.source.source }}</span><small v-if="sourceSummary(group.source)">{{ sourceSummary(group.source) }}</small></button>
    </div>
    <details v-if="consulted.length" class="consulted-sources">
      <summary>{{ cited.length ? $t('chat.message.consultedMore') : $t('chat.message.consulted') }} {{ $t('chat.message.consultedCount', { n: consulted.length }) }}<span v-if="!cited.length"> · {{ $t('chat.message.consultedUnmarked') }}</span></summary>
      <div class="sources"><button v-for="group in consulted" :key="group.key" class="source-tag" @click="emit('open-source', group.source)"><Icon name="file" :size="12" />{{ group.source.title || group.source.source }}</button></div>
    </details>
  </div>
</template>

<script setup lang="ts">
import type { RetrievedDoc } from '@/features/chat/types'
import { sourceMetadataSummary } from '@/features/chat/sourceMetadata'
import Icon from '@/components/common/Icon.vue'

interface SourceGroup {
  key: string
  source: RetrievedDoc
  cited: boolean
}

defineProps<{
  cited: SourceGroup[]
  consulted: SourceGroup[]
}>()

const emit = defineEmits<{
  (e: 'open-source', source: RetrievedDoc): void
}>()

function sourceSummary(source: RetrievedDoc) {
  return sourceMetadataSummary(source.metadata)
}
</script>

<style scoped>
/* —— 来源 —— */
.sources {
  margin-top: 12px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.source-label { width: 100%; color: var(--text-muted); font-size: 12px; margin-bottom: 2px; }
.source-tag span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.source-tag small { flex-shrink: 0; font-size: 11px; color: var(--text-muted); }
.consulted-sources { margin-top: 12px; font-size: 12px; color: var(--text-muted); }
.consulted-sources summary { cursor: pointer; padding: 6px 0; }
/* 6px 圆角的小标签，**不做胶囊** —— 满屏胶囊是另一个通用痕迹 */
.source-tag {
  font-size: 13px;
  background: var(--surface);
  color: var(--text-muted);
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--border);
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 44px;
  max-width: 100%;
  text-align: left;
}
.source-tag:hover {
  border-color: var(--accent-border);
  color: var(--accent-ink);
  background: var(--accent-soft);
}
.source-tag:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
</style>
