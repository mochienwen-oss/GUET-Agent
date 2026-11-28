<template>
  <span class="tip">
    <slot />
    <span class="tip__bubble" :class="bubbleClass" role="tooltip">{{ text }}</span>
  </span>
</template>

<script setup lang="ts">
// AppTooltip —— 纯 CSS 提示，用于「只有图标没有文字」的控件。
// 不用 EP 的 Tooltip：它需要 JS 定位与 portal，而这里所有场景都是相对定位，
// 用 CSS 就能满足，且不增加运行时开销。触摸设备上不显示（没有 hover）。
import { computed } from 'vue'
// align 用来解决「气泡比按钮宽、按钮又贴着视口右边缘」时的横向溢出：
// center 居中（默认），end 让气泡向左展开（右边缘控件用这个）。
const props = withDefaults(
  defineProps<{ text: string; placement?: 'top' | 'bottom'; align?: 'center' | 'start' | 'end' }>(),
  { placement: 'top', align: 'center' },
)
const bubbleClass = computed(() => ['tip__bubble--' + props.placement, 'tip__bubble--align-' + props.align])
</script>

<style scoped>
.tip { position: relative; display: inline-flex; }
.tip__bubble {
  position: absolute;
  z-index: var(--z-overlay);
  padding: 4px var(--space-2);
  background: var(--text);
  color: var(--surface);
  border-radius: var(--radius-sm);
  font-size: var(--fs-caption);
  line-height: 1.4;
  white-space: nowrap;
  opacity: 0;
  pointer-events: none;
  transition: opacity var(--fast) var(--ease);
}
.tip__bubble--align-center { left: 50%; transform: translateX(-50%); }
.tip__bubble--align-start { left: 0; }
.tip__bubble--align-end { right: 0; }
.tip__bubble--top { bottom: calc(100% + 6px); }
.tip__bubble--bottom { top: calc(100% + 6px); }
.tip:hover .tip__bubble, .tip:focus-within .tip__bubble { opacity: 1; }
@media (hover: none) { .tip__bubble { display: none; } }
</style>
