<template>
  <span class="tag" :class="[`tag--${tone}`, { 'tag--dashed': dashed }]"><slot /></span>
</template>

<script setup lang="ts">
// AppTag —— 状态与分类标签。tone 对应四色语义（数据=橙、警示=红），
// 不允许用标签做装饰性上色：颜色在这里是信息。
withDefaults(defineProps<{ tone?: 'neutral' | 'accent' | 'data' | 'seal' | 'success'; dashed?: boolean }>(), {
  tone: 'neutral',
  dashed: false,
})
</script>

<style scoped>
.tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 22px;
  padding: 0 var(--space-2);
  border: 1px solid transparent;
  border-radius: var(--radius-chip);
  font-size: var(--fs-footnote);
  font-weight: 500;
  line-height: 1;
  white-space: nowrap;
}
.tag--dashed { border-style: dashed; }
.tag--neutral { background: var(--surface-2); color: var(--text-muted); border-color: var(--border); }
.tag--accent { background: var(--accent-soft); color: var(--accent-ink); border-color: var(--accent-border); }
.tag--data { background: var(--data-soft); color: var(--data); border-color: var(--data-soft); }
.tag--seal { background: var(--seal-soft); color: var(--seal); border-color: var(--seal-soft); }
.tag--success { background: var(--tint-blue); color: var(--success); border-color: var(--accent-border); }
</style>
