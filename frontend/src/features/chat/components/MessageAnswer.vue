<template>
  <div class="answer">
    <div v-if="html" class="md" v-html="html"></div>
    <!-- 后端注入的「资料来源：」块（纯文字）由前端接管渲染：单独成块 + SVG 图标 -->
    <div v-if="sourceBody && showSource" class="answer-sources">
      <Icon name="tag" :size="13" class="src-ic" />
      <span class="src-text">{{ $t('chat.message.sourcePrefix') }}{{ sourceBody }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import Icon from '@/components/common/Icon.vue'

defineProps<{
  html: string
  sourceBody: string
  /** 已由结构化引用角标展示来源时，后端注入的「资料来源：」块不再重复。 */
  showSource: boolean
}>()
</script>

<style scoped>
.md {
  color: var(--text);
  line-height: 1.8;
  overflow-wrap: anywhere;
}
.md :deep(table) { display: block; max-width: 100%; overflow-x: auto; }
.md :deep(p) {
  margin: 0 0 12px;
}
.md :deep(p:last-child) {
  margin-bottom: 0;
}
.md :deep(ol),
.md :deep(ul) {
  margin: 0 0 12px;
  padding-left: 22px;
}
.md :deep(li) {
  margin-bottom: 4px;
}
.md :deep(h1),
.md :deep(h2),
.md :deep(h3),
.md :deep(h4) {
  margin: 18px 0 8px;
  font-weight: 600;
  line-height: 1.35;
  letter-spacing: -0.01em;
}
.md :deep(h1) {
  font-size: 1.4em;
}
.md :deep(h2) {
  font-size: 1.25em;
}
.md :deep(h3) {
  font-size: 1.1em;
}
.md :deep(h4) {
  font-size: 1em;
}
.md :deep(a) {
  color: var(--accent-ink);
}
.md :deep(blockquote) {
  border-left: 1px solid var(--border-strong);
  padding: 2px 0 2px 14px;
  margin: 0 0 12px;
  color: var(--text-muted);
}
.md :deep(hr) {
  border: none;
  border-top: 1px solid var(--border);
  margin: 18px 0;
}
.md :deep(code) {
  background: var(--surface-2);
  border-radius: 5px;
  padding: 1px 5px;
  font-size: 0.9em;
}

/* 表格 —— 用细线，不用满格边框 */
.md :deep(table) {
  border-collapse: collapse;
  width: 100%;
  margin: 0 0 12px;
  font-size: 14px;
}
.md :deep(th),
.md :deep(td) {
  border-bottom: 1px solid var(--border);
  padding: 8px 10px;
  text-align: left;
}
.md :deep(th) {
  font-weight: 600;
  border-bottom-color: var(--border-strong);
}
.md :deep(tr:last-child td) {
  border-bottom: none;
}
.md :deep(.answer-citation) { display: inline-flex; align-items: center; justify-content: center; min-width: 25px; min-height: 25px; padding: 0 5px; margin: 0 3px; vertical-align: baseline; border: 1px solid var(--accent-border); border-radius: 5px; background: var(--accent-soft); color: var(--accent-ink); font-size: 11px; font-weight: 600; line-height: 1.4; cursor: pointer; }
.md :deep(.answer-citation:hover) { border-color: var(--accent); }
.md :deep(.answer-citation:focus-visible) { outline: 2px solid var(--accent); outline-offset: 3px; }
/* 后端注入的「资料来源：」块 */
.answer-sources {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 14px;
  padding: 12px 14px;
  background: var(--surface-2);
  border-radius: 10px;
  font-size: 13px;
  color: var(--text-muted);
  line-height: 1.75;
}
.answer-sources .src-ic {
  margin-top: 3px;
  color: var(--accent);
}
.answer-sources .src-text {
  white-space: pre-wrap;
  word-break: break-word;
}
</style>
