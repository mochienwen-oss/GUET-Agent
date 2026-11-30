<template>
  <section class="outline-pane" :aria-label="$t('presentation.workspace.aria.outline')">
    <div class="outline-heading">
      <div>
        <h2>{{ $t('presentation.workspace.outline.title') }}</h2>
        <p>{{ editingProxy ? $t('presentation.workspace.outline.hintEditing') : hasLiveOutline ? $t('presentation.workspace.outline.hintLive') : $t('presentation.workspace.outline.hintDefault') }}</p>
      </div>
      <div class="outline-actions">
        <template v-if="editingProxy">
          <button class="quiet-button" @click="emit('cancel')">{{ $t('presentation.workspace.outline.cancel') }}</button>
          <button class="primary-action" :disabled="busy || loading || !draftProxy.trim()" @click="emit('submit')">{{ $t('presentation.workspace.outline.submit') }}</button>
        </template>
        <button v-else class="quiet-button" :disabled="loading" @click="emit('edit')"><Icon name="edit" :size="15" />{{ $t('presentation.workspace.outline.edit') }}</button>
      </div>
    </div>
    <template v-if="editingProxy">
      <p v-if="changed" class="outline-update-note">{{ $t('presentation.workspace.outline.updated') }}</p>
      <label class="outline-field floating-field floating-field--multiline">
        <textarea v-model="draftProxy" class="floating-field__control" :disabled="loading" rows="18" placeholder=" " />
        <span class="floating-field__label">{{ $t('presentation.workspace.outline.aria') }}</span>
      </label>
    </template>
    <PptMarkdown v-else-if="outlineText" class="outline-reading" :content="outlineText" />
    <p v-else class="panel-empty">{{ $t('presentation.workspace.outline.empty') }}</p>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import Icon from '@/components/common/Icon.vue'
import PptMarkdown from '@/features/presentation/components/PptMarkdown.vue'

/** 大纲编辑：编辑态与草稿用 v-model 代理回父组件，提交动作由父组件执行。 */
const props = defineProps<{
  outlineText: string
  editing: boolean
  draft: string
  changed: boolean
  busy: boolean
  loading: boolean
  hasLiveOutline: boolean
}>()
const emit = defineEmits<{
  (e: 'update:editing', value: boolean): void
  (e: 'update:draft', value: string): void
  (e: 'edit'): void
  (e: 'cancel'): void
  (e: 'submit'): void
}>()
const editingProxy = computed({ get: () => props.editing, set: value => emit('update:editing', value) })
const draftProxy = computed({ get: () => props.draft, set: value => emit('update:draft', value) })
</script>

<style scoped>

.icon-button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 40px; min-height: 40px; border-radius: 6px; color: var(--text-muted); }
.quiet-button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 40px; min-height: 40px; border-radius: 6px; color: var(--text-muted); }
.icon-button:hover { background: var(--surface-2); color: var(--text); } .quiet-button:hover { background: var(--surface-2); color: var(--text); }
.primary-action { display: inline-flex; justify-content: center; align-items: center; gap: 8px; min-height: 42px; padding: 9px 16px; background: var(--accent); color: var(--surface); border-radius: 6px; font-size: 13px; font-weight: 500; }
.primary-action:hover { background: var(--accent-hover); }
.outline-pane { flex: 1; min-height: 0; display: flex; flex-direction: column; background: var(--surface); padding: 24px; border: 1px solid var(--border); border-radius: 6px; }
.outline-heading { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding-bottom: 20px; }
.outline-heading h2 { font-size: 18px; font-weight: 500; } .outline-heading p { font-size: 12px; color: var(--text-muted); margin-top: 7px; }
.outline-field.floating-field { display: flex; flex: 1; --floating-textarea-top: 22px; --floating-inset: 13px; }
.outline-field textarea { flex: 1; min-height: 300px; width: 100%; padding: 8px 12px; resize: vertical; border: 1px solid var(--border); border-radius: 6px; color: var(--text); background: var(--surface); font: inherit; font-size: 14px; line-height: 1.9; }
.outline-field textarea:focus { border-color: var(--accent); outline: none; }
.panel-empty { color: var(--text-muted); font-size: 12px; line-height: 1.8; }
button { transition: background 140ms, color 140ms, border-color 140ms; } button:disabled { opacity: .45; cursor: not-allowed; }
button:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; } textarea { caret-color: var(--accent); }
@media (max-width: 900px) {
  ::selection { color: var(--text); background: var(--accent-soft); } .outline-heading { align-items: flex-start; flex-direction: column; }
}
@media (max-width: 550px) {
  .outline-pane { padding: 16px; }
}
.outline-actions { display: flex; gap: 8px; flex-shrink: 0; } .outline-reading { max-width: 75ch; }
.outline-update-note { font-size: 12px; color: var(--text-muted); line-height: 1.8; padding: 10px 12px; margin-bottom: 16px; background: var(--surface-2); }
@media (max-width: 900px) {
  .is-compact .outline-heading { align-items: flex-start; flex-direction: column; } .is-compact .outline-actions { flex-wrap: wrap; }
  .icon-button { min-width: 44px; min-height: 44px; } .quiet-button { min-width: 44px; min-height: 44px; }
}
</style>
