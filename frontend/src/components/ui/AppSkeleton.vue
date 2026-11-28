<template>
  <div class="sk" :class="{ 'sk--text': variant === 'text' }" aria-busy="true">
    <div v-for="n in lines" :key="n" class="sk__line" :style="{ width: n === lines ? '62%' : '100%' }" />
  </div>
</template>

<script setup lang="ts">
// AppSkeleton —— 已知形状时用它代替转圈：用户能预判内容块的位置，等待感更短。
withDefaults(defineProps<{ lines?: number; variant?: 'block' | 'text' }>(), { lines: 3, variant: 'block' })
</script>

<style scoped>
.sk { display: flex; flex-direction: column; gap: var(--space-3); }
.sk__line {
  height: 14px;
  border-radius: var(--radius-sm);
  background: linear-gradient(90deg, var(--surface-2) 0%, var(--surface-3) 50%, var(--surface-2) 100%);
  background-size: 200% 100%;
  animation: ui-shimmer 1.4s var(--ease) infinite;
}
.sk--text .sk__line { height: 12px; }
</style>
