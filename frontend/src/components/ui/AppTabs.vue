<template>
  <div class="tabs" role="tablist" :aria-label="ariaLabel">
    <button
      v-for="item in items"
      :key="String(item.key)"
      role="tab"
      type="button"
      class="tabs__item"
      :class="{ 'is-active': item.key === modelValue }"
      :aria-selected="item.key === modelValue"
      @click="$emit('update:modelValue', item.key)"
    >
      {{ item.label }}
      <span v-if="item.count !== undefined" class="tabs__count num">{{ item.count }}</span>
    </button>
  </div>
</template>

<script setup lang="ts">
// AppTabs —— 下划线页签。选中态只靠「文字变深 + 下划线」，不做胶囊底，
// 因为胶囊底会和按钮抢「本屏主操作」的视觉权。
defineProps<{
  modelValue: string
  items: { key: string; label: string; count?: number }[]
  ariaLabel?: string
}>()

defineEmits<{ 'update:modelValue': [value: string] }>()
</script>

<style scoped>
.tabs { display: flex; align-items: center; gap: var(--space-6); border-bottom: 1px solid var(--border); }
.tabs__item {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  height: 40px;
  padding: 0 0 1px;
  border: 0;
  background: transparent;
  color: var(--text-muted);
  font-family: var(--font);
  font-size: var(--fs-body);
  cursor: pointer;
  transition: color var(--fast) var(--ease);
}
.tabs__item:hover { color: var(--text); }
.tabs__item.is-active { color: var(--text); font-weight: 600; }
.tabs__item::after {
  content: '';
  position: absolute;
  inset: auto 0 -1px 0;
  height: 2px;
  background: var(--accent);
  border-radius: 1px;
  opacity: 0;
  transform: scaleX(0.45);
  transition: transform var(--base) var(--ease-sheet), opacity var(--fast) var(--ease);
}
.tabs__item.is-active::after {
  opacity: 1;
  transform: scaleX(1);
}
.tabs__count {
  padding: 0 5px;
  border-radius: var(--radius-chip);
  background: var(--surface-3);
  color: var(--text-muted);
  font-size: var(--fs-caption);
  font-weight: 500;
}
</style>
