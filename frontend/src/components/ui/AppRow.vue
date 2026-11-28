<script setup lang="ts">
// AppRow —— 设置页的「标签 / 值」两列行。值区域是默认插槽，允许放行内编辑、
// 按钮组或纯文本；行与行之间只有一条细线，最后一行不再画。
withDefaults(defineProps<{ label: string; last?: boolean }>(), { last: false })
</script>

<template>
  <div class="row" :class="{ 'row--last': last }">
    <span class="row__k">{{ label }}</span>
    <div class="row__v"><slot /></div>
  </div>
</template>

<style scoped>
.row {
  display: grid;
  grid-template-columns: 148px minmax(0, 1fr);
  gap: var(--space-4);
  padding: var(--space-4) 0;
  border-top: 1px solid var(--border);
}

.row:first-child {
  border-top: 0;
}

.row--last {
  padding-bottom: 0;
}

.row__k {
  font-size: var(--fs-small);
  color: var(--text-muted);
  padding-top: 2px;
}

.row__v {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
  font-size: var(--fs-body);
  color: var(--text);
}

@media (max-width: 640px) {
  .row {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-2);
    padding: var(--space-3) 0;
  }
}
</style>
