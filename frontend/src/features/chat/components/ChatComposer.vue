<template>
  <div class="composer-wrap">
    <!-- 待发文件芯片区 -->
    <div v-if="files.length || uploadError" class="attach-list">
      <span v-for="(file, i) in files" :key="`${file.name}-${i}`" class="chip">
        <span class="chip__ic"><Icon name="file" :size="14" /></span>
        <span class="chip__text">
          <span class="chip__name">{{ file.name }}</span>
          <span class="chip__meta tabular">{{ fileSize(file.size) }} · {{ $t('chat.attach.pending') }}</span>
        </span>
        <button
          class="chip__x"
          type="button"
          :title="$t('chat.attach.remove')"
          :aria-label="$t('chat.attach.remove')"
          @click="$emit('remove-file', i)"
        >
          <Icon name="close" :size="12" />
        </button>
      </span>
      <span v-if="uploadError" class="attach-error">{{ uploadError }}</span>
    </div>

    <div class="box">
      <div v-if="activeSkill" class="skill-row">
        <span class="skill-badge">
          <Icon :name="skillIcons[activeSkill]" :size="15" />
          <span aria-live="polite">{{ $t(`chat.tool.${activeSkill}`) }}</span>
          <button type="button" :disabled="busy" :aria-label="$t('chat.tool.clear')" @click="$emit('select-skill', null)">
            <Icon name="close" :size="13" />
          </button>
        </span>
      </div>
      <div class="row floating-field floating-field--multiline">
        <textarea
          :id="inputId"
          ref="textareaEl"
          class="floating-field__control"
          :value="modelValue"
          rows="1"
          placeholder=" "
          :disabled="disabled"
          @input="onInput"
          @keydown.enter.exact.prevent="$emit('send')"
        />
        <label :for="inputId" class="floating-field__label">{{ placeholder }}</label>
      </div>

      <div class="composer-bar">
        <div class="composer-tools" :aria-label="$t('chat.tool.label')">
          <button
            class="bar-tool"
            type="button"
            :title="$t('chat.composer.attachTitle')"
            :disabled="busy || uploading"
            @click="$emit('pick-table')"
          >
            <Icon :name="uploading ? 'refresh' : 'table'" :size="14" />
            <span>{{ $t('chat.tool.table') }}</span>
          </button>
          <button v-for="skill in skills" :key="skill" class="bar-tool"
            type="button" :disabled="busy || uploading" :aria-pressed="activeSkill === skill"
            @click="$emit('select-skill', skill)">
            <Icon :name="skillIcons[skill]" :size="14" />
            <span>{{ $t(`chat.tool.${skill}`) }}</span>
          </button>
        </div>

        <button
          class="send"
          :class="{ 'send--stopping': busy }"
          type="button"
          :disabled="uploading || (!busy && !modelValue.trim())"
          :aria-label="busy ? $t('chat.composer.stop') : $t('chat.composer.send')"
          :title="busy ? $t('chat.composer.stop') : $t('chat.composer.send')"
          @click="busy ? $emit('stop') : $emit('send')"
        >
          <Icon :name="busy ? 'stop' : 'send'" :size="16" />
        </button>
      </div>
    </div>

    <p v-if="capHint" class="cap-hint">{{ capHint }}</p>
    <slot />
  </div>
</template>

<script setup lang="ts">
// ChatComposer —— 移动优先圆润胶囊书写框：支持 field-sizing 与低版本 WebView 自动增高回落。
import { nextTick, ref, useId, watch } from 'vue'
import Icon from '@/components/common/Icon.vue'
import type { ChatSkill } from '@/features/chat/types'

const skills: ChatSkill[] = ['ppt', 'classroom']
const skillIcons: Record<ChatSkill, string> = { ppt: 'presentation', classroom: 'calendar' }

const props = withDefaults(
  defineProps<{
    modelValue: string
    placeholder: string
    busy?: boolean
    disabled?: boolean
    uploading?: boolean
    files?: File[]
    uploadError?: string
    capHint?: string
    activeSkill?: ChatSkill | null
  }>(),
  { busy: false, disabled: false, uploading: false, files: () => [], uploadError: '', capHint: '' },
)

const emit = defineEmits<{
  'update:modelValue': [value: string]
  send: []
  stop: []
  pick: []
  'pick-table': []
  'remove-file': [index: number]
  'select-skill': [skill: ChatSkill | null]
}>()

const textareaEl = ref<HTMLTextAreaElement>()
const inputId = useId()
defineExpose({ focus: () => textareaEl.value?.focus() })

function syncHeight() {
  const el = textareaEl.value
  if (!el || (typeof CSS !== 'undefined' && CSS.supports?.('field-sizing', 'content'))) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 152)}px`
}

function onInput(event: Event) {
  emit('update:modelValue', (event.target as HTMLTextAreaElement).value)
  syncHeight()
}

watch(() => props.modelValue, () => { void nextTick(syncHeight) })

function fileSize(bytes: number) {
  const size = Number(bytes || 0)
  if (size < 1024) return `${size} B`
  if (size < 1048576) return `${(size / 1024).toFixed(size < 10240 ? 1 : 0)} KB`
  return `${(size / 1048576).toFixed(1)} MB`
}
</script>

<style scoped>
.composer-wrap { width: 100%; }
.skill-row { padding: 10px var(--space-3) 0; }
.skill-badge { display: inline-flex; align-items: center; gap: 6px; padding: 2px 3px 2px 9px; border-radius: var(--radius-pill); background: var(--accent-soft); color: var(--accent-ink); font-size: var(--fs-caption); font-weight: 600; }
.skill-badge button { display: grid; place-items: center; width: 28px; height: 28px; border-radius: 50%; }
.skill-badge button:hover { background: var(--surface); }
.bar-tool[aria-pressed=true] { color: var(--accent-ink); background: var(--accent-soft); }

.box {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-2xl);
  transition:
    border-color var(--fast) var(--ease),
    background-color var(--fast) var(--ease),
    box-shadow var(--fast) var(--ease);
}
.box:focus-within {
  background: var(--surface);
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft);
}

.row {
  --floating-bg: var(--surface-2);
  --floating-inset: 14px;
  --floating-textarea-top: 22px;
  --floating-font: var(--fs-lead);
  --floating-active-top: 0px;
  padding: 10px 14px 4px;
}
.box:focus-within .row { --floating-bg: var(--surface); }
.skill-row + .row { --floating-active-top: 12px; --floating-textarea-top: 42px; padding-top: 30px; }
.row textarea {
  display: block;
  width: 100%;
  min-width: 0;
  min-height: 24px;
  max-height: 152px;
  resize: none;
  border: 0;
  background: transparent;
  color: var(--text);
  font-family: var(--font);
  font-size: var(--fs-lead);
  line-height: 1.55;
  field-sizing: content;
}
.row textarea:disabled { opacity: 0.6; }

.composer-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: 4px 8px 8px 10px;
}
.composer-tools { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; }
.bar-tool {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 32px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  color: var(--text-muted);
  font-size: var(--fs-footnote);
  font-weight: 500;
  text-decoration: none;
}
.bar-tool:hover:not(:disabled) { background: var(--surface); color: var(--text); }
.bar-tool:disabled { opacity: 0.5; cursor: default; }

.send {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  flex-shrink: 0;
  border-radius: var(--radius-pill);
  background: var(--brand-navy);
  color: var(--text-on-accent);
  box-shadow: var(--shadow-xs);
}
.send:hover:not(:disabled) { background: var(--brand-navy-hover); }
.send:disabled { background: var(--surface-3); color: var(--text-faint); box-shadow: none; }
.send--stopping { background: var(--surface); color: var(--danger); border: 1px solid var(--border-strong); }
.send--stopping:hover:not(:disabled) { background: var(--seal-soft); border-color: var(--danger); }

.attach-list { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin: 0 0 var(--space-2); }
.chip {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  max-width: 260px;
  padding: 5px var(--space-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
}
.chip__ic {
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  flex: none;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  color: var(--accent-ink);
}
.chip__text { display: flex; flex-direction: column; min-width: 0; line-height: 1.3; }
.chip__name { overflow: hidden; font-size: var(--fs-footnote); font-weight: 500; color: var(--text); white-space: nowrap; text-overflow: ellipsis; }
.chip__meta { font-size: var(--fs-caption); color: var(--text-faint); }
.chip__x { display: grid; place-items: center; width: 22px; height: 22px; flex: none; border-radius: var(--radius-pill); color: var(--text-faint); }
.chip__x:hover { background: var(--surface-2); color: var(--danger); }
.attach-error { font-size: var(--fs-footnote); color: var(--danger); }
.cap-hint { margin: 6px 4px 0; font-size: var(--fs-footnote); line-height: 1.5; color: var(--text-muted); }

@media (max-width: 820px) {
  .row { --floating-font: var(--fs-subtitle); padding: 10px 14px 2px; }
  .row textarea { font-size: var(--fs-subtitle); }
  .bar-tool { height: 36px; }
  .send { width: 38px; height: 38px; }
}
</style>
