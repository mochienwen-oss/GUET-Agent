<template>
  <div class="select">
    <select
      :id="id"
      class="select__el"
      :value="modelValue"
      :disabled="disabled"
      :aria-label="ariaLabel"
      @change="onChange"
    >
      <option v-for="opt in options" :key="String(opt.value)" :value="opt.value">{{ opt.label }}</option>
    </select>
    <Icon class="select__caret" name="chevronDown" :size="14" />
  </div>
</template>

<script setup lang="ts">
// AppSelect —— 原生 select 的皮。语言、外观这类「少量固定选项」用它，
// 不为了下拉动画引入一个 90KB 的浮层组件。
import Icon from '@/components/common/Icon.vue'

defineProps<{
  modelValue: string | number
  options: { value: string | number; label: string }[]
  id?: string
  disabled?: boolean
  ariaLabel?: string
}>()

const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

function onChange(event: Event) {
  emit('update:modelValue', (event.target as HTMLSelectElement).value)
}
</script>

<style scoped>
.select { position: relative; display: inline-flex; align-items: center; }
.select__el {
  appearance: none;
  height: 36px;
  padding: 0 var(--space-8) 0 var(--space-3);
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-md);
  color: var(--text);
  font-family: var(--font);
  font-size: var(--fs-body);
  cursor: pointer;
  transition: border-color var(--fast) var(--ease);
}
.select__el:hover { border-color: var(--accent-border); }
.select__el:focus-visible { border-color: var(--accent); }
.select__caret { position: absolute; right: var(--space-3); color: var(--text-faint); pointer-events: none; }
</style>
