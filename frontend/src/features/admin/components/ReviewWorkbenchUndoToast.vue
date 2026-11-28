<template>
  <Transition name="toast">
    <div v-if="visible" class="undo-toast">
      <span class="ut-label">{{ label }}</span>
      <span class="ut-count num">{{ $t('adminReview.queue.items', { n: count }) }}</span>
      <span v-if="more > 0" class="ut-more num">+{{ more }}</span>
      <span class="ut-bar"><i :style="{ width: pct + '%' }" /></span>
      <button class="ut-undo" @click="emit('undo')"><kbd>u</kbd> {{ $t('adminReview.kbd.undo') }}</button>
    </div>
  </Transition>
</template>

<script setup lang="ts">
// 后悔窗 toast：只负责展示与倒计时进度，撤销动作上报父级。
defineProps<{
  visible: boolean
  /** 「已确认 · 表格」这类动作 + 类型标签 */
  label: string
  /** 本次待落库的条数 */
  count: number
  /** 还有几批排队（>0 才显示 +N 角标） */
  more: number
  /** 倒计时剩余百分比 0-100 */
  pct: number
}>()
const emit = defineEmits<{ (e: 'undo'): void }>()
</script>

<style scoped>
/* ── 后悔窗 toast：视口固定（不随内容滚走），navy 实底 + 倒计时进度条 ── */
.undo-toast {
  /* 居中于工作台可视区，而不是整个视口：视口宽里还含着两个侧栏。 */
  position: fixed; transform: translateX(-50%); bottom: calc(var(--kbd-h, 38px) + 14px);
  left: calc(50% + (var(--shell-side-w, 248px) + var(--admin-side-w, 0px)) / 2);
  display: flex; align-items: center; gap: 9px;
  background: var(--brand-navy); color: var(--text-on-accent);
  border-radius: 10px; padding: 8px 12px;
  box-shadow: var(--shadow-lg);
  font-size: 12.5px; max-width: calc(100vw - 40px);
  /* 必须压住下面的快捷键条（--z-sticky），否则两者贴在一起时 toast 会被盖住。 */
  z-index: calc(var(--z-sticky) + 10);
}
.ut-label { font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ut-count { font-size: 11.5px; opacity: 0.85; white-space: nowrap; }
.ut-more { font-size: 10.5px; background: color-mix(in srgb, var(--text-on-accent) 18%, transparent); border-radius: 4px; padding: 0 5px; }
.ut-bar { width: 64px; height: 3px; border-radius: 2px; background: color-mix(in srgb, var(--text-on-accent) 25%, transparent); overflow: hidden; flex-shrink: 0; }
.ut-bar i { display: block; height: 100%; background: var(--data-fill); border-radius: 2px; transition: width 200ms linear; }
.ut-undo { display: inline-flex; align-items: center; gap: 5px; height: 26px; padding: 0 10px; border-radius: 6px; background: color-mix(in srgb, var(--text-on-accent) 14%, transparent); color: var(--text-on-accent); font-size: 12px; font-family: var(--font); flex-shrink: 0; }
.ut-undo:hover { background: color-mix(in srgb, var(--text-on-accent) 26%, transparent); }
.ut-undo kbd { background: color-mix(in srgb, var(--text-on-accent) 16%, transparent); color: var(--text-on-accent); border-color: transparent; }
.toast-enter-active, .toast-leave-active { transition: opacity var(--base) var(--ease), transform var(--base) var(--ease); }
.toast-enter-from, .toast-leave-to { opacity: 0; transform: translateX(-50%) translateY(10px); }
kbd { display: inline-block; min-width: 20px; text-align: center; padding: 0 5px; font: 600 11px/20px var(--font); font-variant-numeric: tabular-nums; color: var(--text-muted); background: var(--surface); border: 1px solid var(--border-strong); border-bottom-width: 2px; border-radius: 5px; }
</style>
