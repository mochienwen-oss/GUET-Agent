<template>
  <div class="metadata-mask" @click.self="emit('close')">
    <form ref="form" class="metadata-editor" role="dialog" aria-modal="true" aria-labelledby="metadata-editor-title" tabindex="-1" @keydown="onKeydown" @submit.prevent="save">
      <header><div><h2 id="metadata-editor-title">{{ $t('admin.document.source') }}</h2><p>{{ document.title }}</p></div><button type="button" :aria-label="$t('adminDocs.metadata.closeAria')" @click="emit('close')"><Icon name="close" :size="18" /></button></header>
      <p class="metadata-help">{{ $t('adminDocs.metadata.help') }}</p>
      <label class="floating-field">
        <input v-model="year" class="floating-field__control" type="number" min="1000" max="9999" step="1" placeholder=" " />
        <span class="floating-field__label">{{ $t('adminDocs.metadata.year') }}</span>
      </label>
      <label class="floating-field">
        <input v-model="audience" class="floating-field__control" maxlength="300" placeholder=" " />
        <span class="floating-field__label">{{ $t('adminDocs.metadata.audience') }}</span>
      </label>
      <label class="floating-field floating-field--multiline">
        <textarea v-model="coverage" class="floating-field__control" rows="2" maxlength="400" placeholder=" " />
        <span class="floating-field__label">{{ $t('adminDocs.metadata.coverage') }}</span>
      </label>
      <label class="floating-field floating-field--multiline">
        <textarea v-model="basis" class="floating-field__control" rows="2" maxlength="500" placeholder=" " />
        <span class="floating-field__label">{{ $t('adminDocs.metadata.basis') }}</span>
      </label>
      <p v-if="error" class="metadata-error" role="alert">{{ error }}</p>
      <footer><span>{{ $t('adminDocs.metadata.footnote') }}</span><button type="button" :disabled="saving" @click="emit('close')">{{ $t('common.action.cancel') }}</button><button type="submit" class="metadata-save" :disabled="saving">{{ saving ? $t('common.action.saving') : $t('adminDocs.metadata.save') }}</button></footer>
    </form>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import api from '@/api/client'
import Icon from '@/components/common/Icon.vue'
import type { SourceMetadata } from '@/features/chat/types'
import { useI18n } from 'vue-i18n'

const props = defineProps<{ document: { id: number; title: string; source_metadata?: SourceMetadata } }>()
const emit = defineEmits<{ (e: 'close'): void; (e: 'saved'): void }>()
const { t } = useI18n()
const meta = props.document.source_metadata || {}
const year = ref(meta.published_year ? String(meta.published_year) : '')
const audience = ref(meta.audience || ''), coverage = ref(meta.coverage || ''), basis = ref(meta.basis || '')
const saving = ref(false), error = ref(''), form = ref<HTMLElement>()
const restoreFocus = document.activeElement as HTMLElement | null
function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); if (!saving.value) emit('close'); return }
  if (event.key !== 'Tab') return
  const controls = Array.from(form.value?.querySelectorAll<HTMLElement>('button:not(:disabled),input,textarea') || [])
  const first = controls[0], last = controls[controls.length - 1]
  if (event.shiftKey && (document.activeElement === first || document.activeElement === form.value)) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
}
async function save() {
  if (saving.value) return
  saving.value = true; error.value = ''
  try {
    await api.patch(`/admin/documents/${props.document.id}/source-metadata`, {
      published_year: year.value === '' ? null : Number(year.value),
      audience: audience.value.trim(), coverage: coverage.value.trim(), basis: basis.value.trim(),
    })
    emit('saved')
  } catch (failure: any) { error.value = failure.message || t('adminDocs.metadata.saveError') }
  finally { saving.value = false }
}
onMounted(() => form.value?.focus({ preventScroll: true }))
onBeforeUnmount(() => { if (restoreFocus?.isConnected) restoreFocus.focus({ preventScroll: true }) })
</script>

<style scoped>
.metadata-mask { position: fixed; inset: 0; z-index: 1000; display: grid; place-items: center; padding: 20px; background: rgb(15 18 30 / 24%); }
.metadata-editor { width: min(560px, 100%); max-height: 90dvh; overflow: auto; padding: 24px; background: var(--surface); border: 1px solid var(--border); border-radius: 14px; color: var(--text); outline: none; }
header { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }h2 { margin: 0 0 8px; font-size: 18px; }header p { font-size: 13px; color: var(--text-muted); line-height: 1.6; margin: 0; }header button { min-width: 40px; height: 40px; display: grid; place-items: center; background: transparent; color: var(--text-muted); }
.metadata-help { font-size: 13px; line-height: 1.7; color: var(--text-muted); padding: 12px 0; margin: 8px 0; border-bottom: 1px solid var(--border); }
label { font-size: 13px; margin-top: 16px; --floating-font: 13px; --floating-inset: 13px; --floating-textarea-top: 21px; }
input,textarea { display: block; width: 100%; box-sizing: border-box; padding: 10px 12px; color: var(--text); background: var(--surface); border: 1px solid var(--border-strong); border-radius: 6px; font: inherit; line-height: 1.6; }
textarea { resize: vertical; }
footer { display: flex; align-items: center; gap: 8px; margin-top: 24px; }footer span { margin-right: auto; font-size: 11px; line-height: 1.5; color: var(--text-muted); }footer button { padding: 9px 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--surface); color: var(--text); flex-shrink: 0; }.metadata-save { background: var(--accent); color: var(--text-on-accent); border-color: var(--accent); }.metadata-error { color: var(--danger); font-size: 13px; }button:disabled { opacity: .5; }button:focus-visible,input:focus-visible,textarea:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
@media (max-width: 480px) { .metadata-editor { padding: 20px; }footer { flex-wrap: wrap; }footer span { flex-basis: 100%; margin-bottom: 6px; } }
</style>
