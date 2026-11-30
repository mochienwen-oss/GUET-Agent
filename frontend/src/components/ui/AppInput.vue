<template>
  <div class="input" :class="{ 'input--invalid': invalid, 'input--disabled': disabled }">
    <Icon v-if="icon" class="input__icon" :name="icon" :size="16" />
    <div class="input__field floating-field">
      <input
        :id="id || generatedId"
        class="input__el floating-field__control"
        :type="type"
        :value="modelValue"
        placeholder=" "
        :autocomplete="autocomplete"
        :inputmode="inputmode"
        :disabled="disabled"
        :maxlength="maxlength"
        :aria-invalid="invalid || undefined"
        @input="onInput"
        @keydown.enter="$emit('enter')"
        @blur="$emit('blur')"
        @focus="$emit('focus')"
      />
      <label :for="id || generatedId" class="floating-field__label">{{ label }}</label>
    </div>
    <slot name="suffix" />
  </div>
</template>

<script setup lang="ts">
import { useId } from 'vue'
import Icon from '@/components/common/Icon.vue'

// AppInput —— 受控单行输入。状态（禁用/非法）由外层传，不在这里做校验逻辑。
// 三态（rest / focus / invalid）全部走 token，因此深色主题自动成立。
withDefaults(
  defineProps<{
    modelValue?: string | number
    type?: string
    id?: string
    label: string
    autocomplete?: string
    inputmode?: 'none' | 'text' | 'decimal' | 'numeric' | 'tel' | 'search' | 'email' | 'url'
    disabled?: boolean
    invalid?: boolean
    icon?: string
    maxlength?: number
  }>(),
  { type: 'text', disabled: false, invalid: false },
)

const generatedId = useId()
const emit = defineEmits<{
  'update:modelValue': [value: string]
  enter: []
  blur: []
  focus: []
}>()

function onInput(event: Event) {
  emit('update:modelValue', (event.target as HTMLInputElement).value)
}
</script>

<style scoped>
.input {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  height: 40px;
  padding: 0 var(--space-3);
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-md);
  transition: border-color var(--fast) var(--ease), box-shadow var(--fast) var(--ease);
}
.input:focus-within {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft);
}
.input--invalid { border-color: var(--seal); }
.input--invalid:focus-within { box-shadow: 0 0 0 3px var(--seal-soft); }
.input--disabled { background: var(--surface-2); --floating-bg: var(--surface-2); }
.input__icon { color: var(--text-faint); flex-shrink: 0; }
.input__field {
  flex: 1;
  height: 100%;
  --floating-inset: 0px;
}
.input__el {
  width: 100%;
  height: 100%;
  border: 0;
  background: transparent;
  color: var(--text);
  font-family: var(--font);
  font-size: var(--fs-body);
  outline: none;
}

@media (max-width: 820px) {
  .input { height: var(--tap); }
  .input__el { font-size: var(--fs-subtitle); }
  .input__field { --floating-font: var(--fs-subtitle); }
}
</style>
