<template>
  <button
    :type="type"
    class="btn"
    :class="[`btn--${variant}`, `btn--${size}`, { 'btn--block': block, 'btn--icon': iconOnly, 'is-loading': loading }]"
    :disabled="disabled || loading"
  >
    <AppSpinner v-if="loading" :size="size === 'sm' ? 12 : 14" />
    <Icon v-else-if="icon" :name="icon" :size="size === 'sm' ? 14 : 16" />
    <span v-if="!iconOnly" class="btn__label"><slot /></span>
  </button>
</template>

<script setup lang="ts">
// AppButton —— 全站唯一的按钮。
//
// ★ 为什么要自研而不是直接用 ElButton：按钮是最高频的视觉元件，颜色、圆角、
//   48px 与 36px 两档高度、按下位移都必须由 token 决定，而不是靠覆盖 EP 的
//   一堆 .el-button--* 变量。EP 的 Button 保留在库里但不在白名单内。
//
// 变体语义（不是「颜色可选」，而是语义固定）：
//   primary   —— 本屏唯一的实底主操作（一个视图只应出现一个）
//   secondary —— 次要操作：白底细边
//   ghost     —— 无边框、悬停才出现底色：工具栏、图标按钮
//   danger    —— 破坏性操作（删除、退出）
//   link      —— 行内文字操作：像链接但仍是按钮
import AppSpinner from './AppSpinner.vue'
import Icon from '@/components/common/Icon.vue'

withDefaults(
  defineProps<{
    variant?: 'primary' | 'secondary' | 'ghost' | 'danger' | 'link'
    size?: 'sm' | 'md' | 'lg'
    type?: 'button' | 'submit' | 'reset'
    disabled?: boolean
    loading?: boolean
    block?: boolean
    icon?: string
    iconOnly?: boolean
  }>(),
  { variant: 'secondary', size: 'md', type: 'button', disabled: false, loading: false, block: false, iconOnly: false },
)
</script>

<style scoped>
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  font-family: var(--font);
  font-size: var(--fs-body);
  font-weight: 500;
  line-height: 1;
  white-space: nowrap;
  cursor: pointer;
  transition: background var(--fast) var(--ease), border-color var(--fast) var(--ease),
    color var(--fast) var(--ease), transform var(--fast) var(--ease);
  -webkit-tap-highlight-color: transparent;
}
.btn:active:not(:disabled) { transform: scale(0.985); }
.btn:disabled { cursor: not-allowed; opacity: 0.55; }
.btn--block { width: 100%; }
.btn--sm { height: 30px; padding: 0 var(--space-3); font-size: var(--fs-small); }
.btn--md { height: 36px; padding: 0 var(--space-4); }
.btn--lg { height: 44px; padding: 0 var(--space-6); font-size: var(--fs-lead); }
.btn--icon { width: 36px; padding: 0; }
.btn--icon.btn--sm { width: 30px; }
.btn--icon.btn--lg { width: 44px; }

.btn--primary {
  background: var(--accent);
  color: var(--text-on-accent);
  border-color: var(--accent);
}
.btn--primary:hover:not(:disabled) { background: var(--accent-hover); border-color: var(--accent-hover); }

.btn--secondary {
  background: var(--surface);
  color: var(--text);
  border-color: var(--border-strong);
}
.btn--secondary:hover:not(:disabled) { background: var(--surface-2); border-color: var(--accent-border); color: var(--accent-ink); }

.btn--ghost { background: transparent; color: var(--text-muted); }
.btn--ghost:hover:not(:disabled) { background: var(--surface-2); color: var(--text); }

.btn--danger { background: transparent; color: var(--danger); border-color: var(--seal-soft); }
.btn--danger:hover:not(:disabled) { background: var(--seal-soft); }

.btn--link { background: transparent; color: var(--accent); height: auto; padding: 0; }
.btn--link:hover:not(:disabled) { color: var(--accent-hover); text-decoration: underline; text-underline-offset: 3px; }

.btn__label { display: inline-block; }
</style>
