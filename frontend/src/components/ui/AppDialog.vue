<template>
  <Teleport to="body">
    <Transition name="dlg">
      <div v-if="modelValue" class="dlg-root" @keydown.esc.stop="dismissible && close()">
        <div class="dlg__scrim" @click="dismissible && close()" />
        <div ref="panel" class="dlg" :style="{ maxWidth: width }" role="dialog" aria-modal="true" :aria-label="title" tabindex="-1">
          <header v-if="title || $slots.header" class="dlg__head">
            <slot name="header">
              <h2 class="dlg__title">{{ title }}</h2>
            </slot>
            <AppButton v-if="dismissible" variant="ghost" icon-only size="sm" :aria-label="$t('common.a11y.closeDialog')" @click="close">
              <Icon name="close" :size="16" />
            </AppButton>
          </header>
          <div class="dlg__body"><slot /></div>
          <footer v-if="$slots.footer" class="dlg__foot"><slot name="footer" /></footer>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup lang="ts">
// AppDialog —— 唯一的中断式浮层（确认、重命名、表单）。
//
// 三件必须做对的事：① Esc 关闭 ② 点遮罩关闭（破坏性确认可关掉 dismissible）
// ③ 打开时把焦点移进来、关闭时还回去 —— 否则键盘用户会被困在背景里。
// 动效只用透明度 + 6px 位移，不做缩放弹跳。
import { nextTick, ref, watch } from 'vue'
import AppButton from './AppButton.vue'
import Icon from '@/components/common/Icon.vue'

const props = withDefaults(
  defineProps<{ modelValue: boolean; title?: string; width?: string; dismissible?: boolean }>(),
  { width: '440px', dismissible: true },
)
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; close: [] }>()

const panel = ref<HTMLElement | null>(null)
let lastFocused: HTMLElement | null = null

function close() {
  emit('update:modelValue', false)
  emit('close')
}

watch(
  () => props.modelValue,
  async (open) => {
    if (open) {
      lastFocused = document.activeElement as HTMLElement | null
      await nextTick()
      // 先找输入框/下拉，再退到任意可聚焦元素：页头那个「关闭」按钮在 DOM 里更靠前，
      // 一把 querySelector 会把它当默认焦点，用户点了「填个码」却被停在关闭键上。
      const target =
        panel.value?.querySelector<HTMLElement>('input:not([disabled]), textarea, select') ||
        panel.value?.querySelector<HTMLElement>('button, [href], [tabindex]:not([tabindex="-1"])')
      const focusTarget = target || panel.value
      focusTarget?.focus()
    } else {
      lastFocused?.focus?.()
    }
  },
)
</script>

<style scoped>
.dlg-root {
  position: fixed;
  inset: 0;
  z-index: var(--z-modal);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--space-4);
}
.dlg__scrim { position: absolute; inset: 0; background: var(--scrim); }
.dlg {
  position: relative;
  display: flex;
  flex-direction: column;
  width: 100%;
  max-height: min(80vh, 720px);
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-2xl);
  box-shadow: var(--shadow-lg);
  overflow: hidden;
  outline: none;
}
.dlg__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  padding: var(--space-4) var(--space-6);
  border-bottom: 1px solid var(--border);
}
.dlg__title { margin: 0; font-size: var(--fs-subtitle); font-weight: 600; color: var(--text); }
.dlg__body { padding: var(--space-6); overflow: auto; color: var(--text); font-size: var(--fs-body); line-height: var(--lh-body); }
.dlg__foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  /* 窄屏（手机 390px）三个按钮排不下会往左溢出被裁掉；允许换行，换行后仍右对齐。 */
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  padding: var(--space-4) var(--space-6);
  border-top: 1px solid var(--border);
  background: var(--surface-2);
}
.dlg-enter-active, .dlg-leave-active { transition: opacity var(--base) var(--ease); }
.dlg-enter-active .dlg, .dlg-leave-active .dlg { transition: opacity var(--base) var(--ease-sheet), transform var(--base) var(--ease-sheet); }
.dlg-enter-from, .dlg-leave-to { opacity: 0; }
.dlg-enter-from .dlg, .dlg-leave-to .dlg { opacity: 0; transform: translateY(8px) scale(0.98); }

@media (max-width: 600px) {
  .dlg-root { align-items: flex-end; padding: 0; }
  .dlg {
    max-width: 100%;
    max-height: 88dvh;
    border-bottom: 0;
    border-radius: var(--radius-2xl) var(--radius-2xl) 0 0;
    padding-bottom: env(safe-area-inset-bottom, 0px);
  }
  .dlg__head { padding: var(--space-4); }
  .dlg__body { padding: var(--space-4); }
  .dlg__foot { padding: var(--space-3) var(--space-4); }
  .dlg-enter-from .dlg, .dlg-leave-to .dlg { opacity: 1; transform: translateY(100%); }
}
</style>
