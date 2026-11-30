<template>
        <aside id="ppt-materials-panel" class="materials-panel" :aria-label="$t('presentation.workspace.aria.materials')"><header><h2>{{ $t('presentation.workspace.materials.title') }}</h2><button class="icon-button" :aria-label="$t('presentation.workspace.materials.close')" @click="emit('close')"><Icon name="close" :size="17" /></button></header><div class="materials-content"><slot /><template v-for="group in sourceGroups" :key="group.label"><h3 v-if="group.items.length">{{ group.label }}</h3><article v-for="source in group.items" :key="source.id" class="source-record"><a v-if="webUrl(source.url)" :href="webUrl(source.url)" target="_blank" rel="noopener noreferrer">{{ source.title || $t('presentation.workspace.materials.webFallback') }}<Icon name="chevronRight" :size="13" /></a><strong v-else>{{ source.title || $t('presentation.workspace.materials.sourceFallback') }}</strong><p v-if="source.used === false" class="source-state">{{ $t('presentation.workspace.materials.unlinked') }}</p><p v-if="source.published_at || source.date">{{ $t('presentation.workspace.materials.published', { date: source.published_at || source.date }) }}</p><p v-if="source.accessed_at">{{ $t('presentation.workspace.materials.accessed', { date: dateTime(source.accessed_at) }) }}</p><p v-if="source.content_scope">{{ scopeLabel(source.content_scope) }}</p><p v-if="source.reading_status">{{ readingLabel(source.reading_status) }}</p><p v-if="source.text" class="source-excerpt">{{ source.text }}</p></article></template><h3 v-if="task?.materials?.length">{{ $t('presentation.workspace.materials.added') }}</h3><ul class="task-materials"><li v-for="material in task?.materials || []" :key="material.material_id"><Icon name="file" :size="16" /><div><a v-if="webUrl(material.final_url || material.url)" :href="webUrl(material.final_url || material.url)" target="_blank" rel="noopener noreferrer">{{ material.title }}</a><strong v-else>{{ material.title }}</strong><span>{{ material.source_type === 'user_image' ? $t('presentation.workspace.materials.kindImage') : material.url || material.final_url ? $t('presentation.workspace.materials.kindWeb') : $t('presentation.workspace.materials.kindUser') }}</span><span v-if="material.published_at">{{ $t('presentation.workspace.materials.published', { date: material.published_at }) }}</span><span v-if="material.accessed_at">{{ $t('presentation.workspace.materials.accessed', { date: dateTime(material.accessed_at) }) }}</span><span v-if="material.content_scope">{{ scopeLabel(material.content_scope) }}</span><span v-if="material.reading_status">{{ readingLabel(material.reading_status) }}</span></div></li></ul><p v-if="!allSources.length && !task?.materials?.length" class="panel-empty">{{ $t('presentation.workspace.materials.empty') }}</p><p class="source-help">{{ $t('presentation.workspace.materials.help') }}</p></div></aside>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import type { PptTask } from '@/features/presentation/types'

/** 素材面板：来源分组与已上传素材的展示，数据全部来自父组件下传的任务对象。 */
const props = defineProps<{ task: (PptTask & { taskId: string }) | null }>()
const emit = defineEmits<{ (e: 'close'): void }>()
const { t, locale } = useI18n()

const allSources = computed(() => Object.entries(props.task?.sources || {}).map(([id, source]) => ({ id, ...source })))
const sourceGroups = computed(() => [{ label: t('presentation.workspace.materials.groupUsed'), items: allSources.value.filter(source => source.used !== false) }, { label: t('presentation.workspace.materials.groupRegistered'), items: allSources.value.filter(source => source.used === false) }])
function webUrl(value?: string) { try { const url = new URL(value || ''); return ['http:', 'https:'].includes(url.protocol) ? url.href : undefined } catch { return undefined } }
function dateTime(value: string) { const date = new Date(value); return Number.isNaN(date.getTime()) ? value : date.toLocaleString(locale.value) }
const SCOPES = ['webpage_text', 'public_pdf_text', 'publication_page', 'search_summary', 'full_text', 'abstract', 'metadata', 'excerpt']
const READINGS = ['read', 'success', 'partial', 'failed', 'unavailable', 'not_read']
function scopeLabel(scope: string) { return SCOPES.includes(scope) ? t(`presentation.workspace.materials.scope.${scope}`) : t('presentation.workspace.materials.scopeDefault') }
function readingLabel(status: string) { return READINGS.includes(status) ? t(`presentation.workspace.materials.reading.${status}`) : t('presentation.workspace.materials.readingDefault') }
</script>

<style scoped>
.task-materials { list-style: none; padding: 0; }
.materials-panel { width: 300px; flex-shrink: 0; min-height: 0; overflow-y: auto; border-left: 1px solid var(--border); background: var(--surface); }
.materials-panel header { display: flex; justify-content: space-between; align-items: center; padding: 14px 16px; border-bottom: 1px solid var(--border); }
.materials-panel h2 { font-size: 15px; font-weight: 500; } .materials-content { padding: 20px 16px; }
.materials-content h3 { font-size: 13px; font-weight: 600; margin: 24px 0 12px; } .materials-content h3:first-child { margin-top: 0; }
.source-record { padding: 14px 0; border-bottom: 1px solid var(--border); }
.source-record a { font-size: 13px; line-height: 1.7; overflow-wrap: anywhere; }
.source-record strong { font-size: 13px; line-height: 1.7; overflow-wrap: anywhere; } .source-record a { color: var(--accent-ink); }
.source-record strong { font-weight: 500; } .source-record p { font-size: 11px; line-height: 1.8; color: var(--text-muted); margin-top: 6px; }
.source-record .source-excerpt { font-size: 12px; } .task-materials li { display: flex; align-items: flex-start; gap: 9px; margin-bottom: 16px; }
.task-materials li svg { flex-shrink: 0; margin-top: 2px; }
.task-materials strong { display: block; font-size: 13px; font-weight: 500; line-height: 1.6; overflow-wrap: anywhere; }
.task-materials span { display: block; color: var(--text-faint); font-size: 11px; margin-top: 5px; }
.panel-empty { color: var(--text-muted); font-size: 12px; line-height: 1.8; }
.source-help { color: var(--text-muted); font-size: 12px; line-height: 1.8; }
.source-help { padding-top: 20px; margin-top: 20px; border-top: 1px solid var(--border); }
button { transition: background 140ms, color 140ms, border-color 140ms; } button:disabled { opacity: .45; cursor: not-allowed; }
button:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
a:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; } ::selection { color: var(--text); background: var(--accent-soft); }
.materials-panel { width: var(--sources-width, 300px); border-left: 0; }
.sources-overlay .materials-panel { position: absolute; inset: 0 0 0 auto; width: min(var(--sources-width, 300px), calc(100% - 32px)); z-index: 3; border-left: 1px solid var(--border); box-shadow: var(--shadow-md); }
.task-materials a { color: var(--accent-ink); font-size: 13px; line-height: 1.6; overflow-wrap: anywhere; }
.source-record .source-state { color: var(--text-faint); } .is-compact .materials-panel { width: min(330px, 100%); }
.icon-button { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 40px; min-height: 40px; border-radius: 6px; color: var(--text-muted); } .icon-button:hover { background: var(--surface-2); color: var(--text); }
@media (max-width: 900px) { .icon-button { min-width: 44px; min-height: 44px; } }
</style>
