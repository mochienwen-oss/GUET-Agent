<template>
            <section class="text-editor" :aria-label="$t('presentation.workspace.text.aria')">
              <header><div><h3>{{ $t('presentation.workspace.text.title') }}</h3><p>{{ $t('presentation.workspace.text.hint') }}</p></div><button class="quiet-button" @click="emit('close')">{{ $t('common.action.close') }}</button></header>
              <p v-if="textLoading" class="panel-empty">{{ $t('presentation.workspace.text.loading') }}</p>
              <template v-else>
                <label v-for="(unit, index) in textUnits" :key="unit.id" class="text-unit floating-field floating-field--multiline">
                  <textarea v-model="textDraft[unit.id]" class="floating-field__control" rows="2" maxlength="400" placeholder=" " />
                  <span class="floating-field__label">
                    {{ $t('presentation.workspace.text.fieldLabel', { n: index + 1 }) }}<template v-if="unit.size"> · {{ unit.size }}</template><template v-if="unit.weight"> · {{ unit.weight }}</template>
                  </span>
                </label>
                <p v-if="!textUnits.length" class="panel-empty">{{ $t('presentation.workspace.text.empty') }}</p>
                <div class="text-editor-actions"><button class="quiet-button" :disabled="savingTexts" @click="emit('close')">{{ $t('common.action.cancel') }}</button><button class="primary-action" :disabled="savingTexts || !textChanged" @click="emit('save')">{{ savingTexts ? $t('presentation.workspace.text.saving') : $t('presentation.workspace.text.save') }}</button></div>
              </template>
            </section>
</template>

<script setup lang="ts">
import type { PptPageText } from '@/features/presentation/types'

/** 文字编辑：只渲染可编辑文字块，读取与保存请求由父组件发起。 */
defineProps<{
  textUnits: PptPageText[]
  textDraft: Record<string, string>
  textLoading: boolean
  savingTexts: boolean
  textChanged: boolean
}>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'save'): void }>()
</script>

<style scoped>

.icon-button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 40px; min-height: 40px; border-radius: 6px; color: var(--text-muted); }
.quiet-button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 40px; min-height: 40px; border-radius: 6px; color: var(--text-muted); }
.icon-button:hover { background: var(--surface-2); color: var(--text); } .quiet-button:hover { background: var(--surface-2); color: var(--text); }
.primary-action { display: inline-flex; justify-content: center; align-items: center; gap: 8px; min-height: 42px; padding: 9px 16px; background: var(--accent); color: var(--surface); border-radius: 6px; font-size: 13px; font-weight: 500; }
.primary-action:hover { background: var(--accent-hover); } .panel-empty { color: var(--text-muted); font-size: 12px; line-height: 1.8; }
button { transition: background 140ms, color 140ms, border-color 140ms; } button:disabled { opacity: .45; cursor: not-allowed; }
button:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; } textarea { caret-color: var(--accent); }
@media (max-width: 900px) {
  ::selection { color: var(--text); background: var(--accent-soft); } .icon-button { min-width: 44px; min-height: 44px; }
  .quiet-button { min-width: 44px; min-height: 44px; }
}

.text-editor { flex-shrink: 0; margin-top: 10px; background: var(--surface); border: 1px solid var(--border); border-radius: 6px; padding: 14px 16px 16px; }
.text-editor header { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.text-editor h3 { font-size: 15px; font-weight: 500; }
.text-editor header p { color: var(--text-muted); font-size: 11px; line-height: 1.7; margin-top: 5px; }
.text-unit { margin-bottom: 14px; --floating-bg: var(--bg); --floating-inset: 11px; --floating-font: 13px; }
.text-unit textarea { display: block; width: 100%; resize: vertical; padding: 8px 10px; border: 1px solid var(--border); border-radius: 4px; background: var(--bg); color: var(--text); font: inherit; font-size: 13px; line-height: 1.6; }
.text-unit textarea:focus { outline: 0; border-color: var(--accent); }
.text-editor-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 6px; }
</style>
