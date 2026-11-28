<template>
  <Teleport to="body">
    <Transition name="drw">
      <div v-if="modelValue" class="drw-root" :class="{ 'drw-root--right': side === 'right' }" @keydown.esc.stop="close">
        <div class="drw__scrim" @click="close" />
        <aside class="drw" :style="{ width }" role="dialog" aria-modal="true" :aria-label="title">
          <slot />
        </aside>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup lang="ts">
// AppDrawer —— 侧边抽屉：移动端的导航、窄屏的来源阅读器。
// 与 AppDialog 的分工：Dialog 打断当前任务（必须处理），Drawer 只是把一层
// 内容推到旁边，所以点遮罩可关、不做焦点陷阱。
withDefaults(defineProps<{ modelValue: boolean; side?: 'left' | 'right'; width?: string; title?: string }>(), {
  side: 'left',
  width: '296px',
})
const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()
function close() {
  emit('update:modelValue', false)
}
</script>

<style scoped>
.drw-root { position: fixed; inset: 0; z-index: var(--z-modal); }
.drw__scrim { position: absolute; inset: 0; background: var(--scrim); }
.drw {
  position: absolute;
  inset: 0 auto 0 0;
  max-width: 86vw;
  background: var(--sidebar);
  border-right: 1px solid var(--border);
  box-shadow: var(--shadow-lg);
  overflow: auto;
}
.drw-root--right .drw {
  inset: 0 0 0 auto;
  border-right: 0;
  border-left: 1px solid var(--border);
  background: var(--surface);
}
.drw-enter-active, .drw-leave-active { transition: opacity var(--base) var(--ease); }
.drw-enter-active .drw, .drw-leave-active .drw { transition: transform var(--base) var(--ease-sheet); }
.drw-enter-from, .drw-leave-to { opacity: 0; }
.drw-enter-from .drw, .drw-leave-to .drw { transform: translateX(-100%); }
.drw-root--right.drw-enter-from .drw, .drw-root--right.drw-leave-to .drw { transform: translateX(100%); }
</style>
