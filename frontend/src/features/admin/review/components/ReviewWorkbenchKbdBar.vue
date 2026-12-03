<template>
  <footer ref="barEl" class="kbd-bar">
    <span><kbd>j</kbd> {{ $t('adminReview.kbd.prev') }} · <kbd>k</kbd> {{ $t('adminReview.kbd.next') }}</span>
    <span><kbd>1</kbd> {{ $t('adminReview.kbd.confirm') }}</span>
    <span v-if="scope === 'plan'"><kbd>2</kbd> {{ $t('adminReview.kbd.correct') }}</span>
    <span><kbd>3</kbd> {{ $t('adminReview.kbd.reject') }}</span>
    <span v-if="scope === 'plan'"><kbd>Enter</kbd> {{ $t('adminReview.kbd.submitCorrect') }}</span>
    <span><kbd>u</kbd> {{ $t('adminReview.kbd.undo') }}</span>
    <span><kbd>v</kbd> {{ $t('adminReview.kbd.switchView') }}</span>
  </footer>
</template>

<script setup lang="ts">
// 固定键盘提示底栏：自身高度随换行变化，量出来上报父级（toast 与内容让位都用它）。
import { onMounted, onUnmounted, ref } from 'vue'
import type { ReviewScope } from '@/features/admin/review/api'

defineProps<{ scope: ReviewScope }>()
const emit = defineEmits<{ (e: 'height', h: number): void }>()

const barEl = ref<HTMLElement>()
let barRO: ResizeObserver | undefined

onMounted(() => {
  const el = barEl.value
  if (!el) return
  emit('height', el.offsetHeight)
  barRO = new ResizeObserver(() => emit('height', el.offsetHeight))
  barRO.observe(el)
})
onUnmounted(() => { barRO?.disconnect() })
</script>

<style scoped>
.kbd-bar {
  /* 固定条横跨的是「工作台可视区」= 外壳侧栏 + 后台内层导航之后剩下的部分。
     这两个宽度都由外壳/后台导成变量，写死 236px 会压住侧栏底部。 */
  position: fixed; bottom: 0; right: 0; z-index: var(--z-sticky);
  left: calc(var(--shell-side-w, 248px) + var(--admin-side-w, 0px));
  display: flex; align-items: center; gap: 14px;
  padding: 7px 16px;
  border-top: 1px solid var(--border-strong);
  background: var(--surface);
  box-shadow: 0 -6px 20px -8px rgba(26, 52, 89, 0.14);
  font-size: 11px; color: var(--text-faint);
}
.kbd-bar span { display: inline-flex; gap: 5px; align-items: center; }
@media (max-width: 820px) {
  .kbd-bar { left: 0; flex-wrap: wrap; gap: 6px 12px; }
}
kbd { display: inline-block; min-width: 20px; text-align: center; padding: 0 5px; font: 600 11px/20px var(--font); font-variant-numeric: tabular-nums; color: var(--text-muted); background: var(--surface); border: 1px solid var(--border-strong); border-bottom-width: 2px; border-radius: 5px; }
</style>
