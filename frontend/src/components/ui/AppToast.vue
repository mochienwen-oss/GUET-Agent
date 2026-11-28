<template>
  <div class="toasts" aria-live="polite">
    <TransitionGroup name="toast">
      <div v-for="item in ui.toasts" :key="item.id" class="toast" :class="toneClass(item.tone)" role="status">
        <Icon :name="iconOf(item.tone)" :size="15" class="toast__icon" />
        <span class="toast__text">{{ item.text }}</span>
        <button class="toast__close" type="button" :aria-label="$t('common.a11y.closeDialog')" @click="ui.dismiss(item.id)">
          <Icon name="close" :size="13" />
        </button>
      </div>
    </TransitionGroup>
  </div>
</template>

<script setup lang="ts">
// AppToast —— 短暂反馈（已复制、已保存、保存失败）。
// 不使用 ElMessage：它的定位、配色、圆角都是 EP 自己的语言，会与 token 打架；
// 自研三十行即可，并且可以按 tone 精确控制语义色。
import Icon from '@/components/common/Icon.vue'
import { useUiStore } from '@/stores/ui'
import type { ToastTone } from '@/stores/ui'

const ui = useUiStore()

const toneClass = (tone: ToastTone) => 'toast--' + tone
const iconOf = (tone: ToastTone) => (tone === 'error' ? 'alert' : tone === 'success' ? 'check' : 'info')
</script>

<style scoped>
.toasts {
  position: fixed;
  left: 50%;
  bottom: var(--space-8);
  z-index: var(--z-toast);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
  transform: translateX(-50%);
  pointer-events: none;
}
.toast {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  max-width: min(92vw, 520px);
  padding: var(--space-2) var(--space-3) var(--space-2) var(--space-4);
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  box-shadow: var(--shadow-md);
  color: var(--text);
  font-size: var(--fs-small);
  pointer-events: auto;
}
.toast--success .toast__icon { color: var(--success); }
.toast--error .toast__icon { color: var(--danger); }
.toast--info .toast__icon { color: var(--accent); }
.toast__text { line-height: 1.4; }
.toast__close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border: 0;
  border-radius: var(--radius-chip);
  background: transparent;
  color: var(--text-faint);
  cursor: pointer;
}
.toast__close:hover { background: var(--surface-2); color: var(--text); }
.toast-enter-active, .toast-leave-active { transition: opacity var(--base) var(--ease), transform var(--base) var(--ease); }
.toast-enter-from, .toast-leave-to { opacity: 0; transform: translateY(6px); }
</style>
