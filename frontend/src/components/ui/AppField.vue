<template>
  <div class="field" :class="{ 'field--invalid': !!error }">
    <label v-if="label" class="field__label" :for="htmlFor">
      {{ label }}
      <span v-if="required" class="field__req" aria-hidden="true">*</span>
    </label>
    <slot />
    <p v-if="error" class="field__error" role="alert">{{ error }}</p>
    <p v-else-if="hint" class="field__hint">{{ hint }}</p>
  </div>
</template>

<script setup lang="ts">
// AppField —— 标签 + 控件 + 提示/错误的统一组合。
// 把「标签与错误的位置」收进一个组件，页面里就不会出现三种不同的表单排版。
withDefaults(defineProps<{ label?: string; hint?: string; error?: string; htmlFor?: string; required?: boolean }>(), {
  required: false,
})
</script>

<style scoped>
.field { display: flex; flex-direction: column; gap: var(--space-2); }
.field__label {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  font-size: var(--fs-small);
  font-weight: 500;
  color: var(--text-muted);
}
.field__req { color: var(--seal); }
.field__hint { font-size: var(--fs-footnote); color: var(--text-faint); line-height: 1.5; }
.field__error { font-size: var(--fs-footnote); color: var(--danger); line-height: 1.5; }
</style>
