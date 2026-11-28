<template>
            <div class="canvas-stage">
              <p class="saved-version-note">{{ showingLive ? $t('presentation.workspace.canvas.liveNote') : busy && currentSlide ? $t('presentation.workspace.canvas.busyNote') : '' }}</p>
              <img v-if="currentSlide && preview(currentSlide.slide_id)" :src="preview(currentSlide.slide_id)" :alt="(showingLive ? $t('presentation.workspace.canvas.altLive') : '') + $t('presentation.workspace.canvas.alt', { page: currentIndex + 1, title: currentSlide.title })" class="actual-slide" />
              <div v-else class="canvas-empty"><Icon name="presentation" :size="44" /><h2>{{ currentSlide ? $t('presentation.workspace.canvas.emptyTitlePending') : $t('presentation.workspace.canvas.emptyTitleNew') }}</h2><p>{{ currentSlide ? $t('presentation.workspace.canvas.emptyPending') : $t('presentation.workspace.canvas.emptyNew') }}</p><article v-if="currentSlide" class="page-content-fallback"><h3>{{ currentSlide.title }}</h3><p v-if="currentSlide.subtitle || currentSlide.purpose">{{ currentSlide.subtitle || currentSlide.purpose }}</p><ul v-if="currentSlide.items?.length"><li v-for="(item, index) in currentSlide.items" :key="index">{{ item }}</li></ul><ul v-if="currentSlide.claims?.length"><li v-for="(claim, index) in currentSlide.claims" :key="index">{{ claim.text }}</li></ul><p v-if="currentSlide.chart">{{ currentSlide.chart.categories.map((category, index) => `${category}：${currentSlide!.chart!.values[index]}${currentSlide!.chart!.unit || ''}`).join($t('presentation.workspace.canvas.chartSep')) }}</p><table v-if="currentSlide.table"><thead><tr><th v-for="column in currentSlide.table.columns" :key="column">{{ column }}</th></tr></thead><tbody><tr v-for="(row, rowIndex) in currentSlide.table.rows" :key="rowIndex"><td v-for="(cell, cellIndex) in row" :key="cellIndex">{{ cell }}</td></tr></tbody></table></article></div>
            </div>
            <div v-if="total" class="page-navigation"><button :disabled="currentIndex <= 0" :aria-label="$t('presentation.workspace.canvas.prev')" @click="emit('step', -1)"><Icon name="arrowLeft" :size="16" /></button><span>{{ $t('presentation.workspace.canvas.counter', { page: currentIndex + 1, total: total }) }}</span><button :disabled="currentIndex >= total - 1" :aria-label="$t('presentation.workspace.canvas.next')" @click="emit('step', 1)"><Icon name="chevronRight" :size="17" /></button></div>
            <p v-if="previewError" class="preview-error" role="alert">{{ previewError }}</p>
</template>

<script setup lang="ts">
import Icon from '@/components/common/Icon.vue'
import type { PptSlide } from '@/features/presentation/types'

/** 画布预览：缩略图、空态回退与翻页按钮，翻页动作上报给父组件。 */
defineProps<{
  currentSlide: PptSlide | undefined
  currentIndex: number
  total: number
  showingLive: boolean
  busy: boolean
  previewError: string
  preview: (id?: string) => string | undefined
}>()
const emit = defineEmits<{ (e: 'step', direction: number): void }>()
</script>

<style scoped>
.canvas-stage { flex: 1; min-height: 220px; display: flex; flex-direction: column; align-items: center; justify-content: center; }
.actual-slide { display: block; width: 100%; max-width: 1440px; height: auto; object-fit: contain; border: 1px solid var(--border); background: white; }
.canvas-empty { max-width: 480px; text-align: center; padding: 48px 20px; } .canvas-empty > svg { color: var(--text-faint); margin-bottom: 22px; }
.canvas-empty h2 { font-size: 20px; font-weight: 500; color: var(--text); }
.canvas-empty p { color: var(--text-muted); font-size: 14px; line-height: 1.9; margin-top: 12px; }
.canvas-empty .page-content-fallback { color: var(--text); }
.saved-version-note { align-self: flex-start; margin-bottom: 12px; color: var(--text-muted); font-size: 12px; }
.page-navigation { display: flex; justify-content: center; align-items: center; gap: 18px; padding: 12px 0; color: var(--text-muted); font-size: 12px; }
.page-navigation button { width: 40px; height: 40px; display: grid; place-items: center; }
.preview-error { color: var(--warn); font-size: 13px; line-height: 1.7; } button { transition: background 140ms, color 140ms, border-color 140ms; }
button:disabled { opacity: .45; cursor: not-allowed; } button:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
@media (max-width: 550px) {
  summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; } ::selection { color: var(--text); background: var(--accent-soft); }
  .canvas-stage { min-height: 180px; } .canvas-empty { padding-inline: 8px; } .canvas-empty h2 { font-size: 16px; } .canvas-empty p { font-size: 12px; }
  .page-navigation { gap: 4px; font-size: 10px; }
}
.page-content-fallback { margin-top: 24px; padding-top: 20px; border-top: 1px solid var(--border); text-align: left; overflow-x: auto; }
.page-content-fallback h3 { font-size: 17px; font-weight: 500; } .page-content-fallback ul { padding-left: 20px; font-size: 13px; line-height: 1.8; }
.page-content-fallback table { margin-top: 12px; border-collapse: collapse; width: 100%; font-size: 12px; }
.page-content-fallback th, .page-content-fallback td { padding: 8px; border-bottom: 1px solid var(--border); }
@media (max-width: 900px) {
  .page-navigation button { min-width: 44px; min-height: 44px; }
}
/* 两种页面版本都占位，切换时下方的导航与备注不再上下跳动 */
.saved-version-note { min-height: 18px; }
</style>
