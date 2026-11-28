<template>
        <nav id="ppt-page-rail" class="page-rail" :aria-label="$t('presentation.workspace.aria.rail')">
          <p v-if="canReorder" class="rail-hint">{{ $t('presentation.workspace.rail.hint') }}</p>
          <button v-for="(slide, index) in slides" :key="slide.slide_id || index" :class="{ selected: currentIndex === index, dragging: dragIndex === index }" :aria-current="currentIndex === index ? 'page' : undefined" :aria-label="$t('presentation.workspace.rail.item', { page: index + 1, title: slide.title })" :draggable="canReorder" @click="emit('select', index)" @dragstart="onDragStart(index)" @dragover.prevent @drop.prevent="onDrop(index)" @dragend="dragIndex = null">
            <span class="rail-number">{{ index + 1 }}</span><div class="thumbnail-image"><img v-if="preview(slide.slide_id)" :src="preview(slide.slide_id)" alt="" /><span v-else><Icon name="presentation" :size="23" />{{ $t('presentation.workspace.rail.previewPending') }}</span></div><span class="thumbnail-title">{{ String(index + 1).padStart(2, '0') }} · {{ slide.title }}</span>
          </button>
          <p v-if="!slides.length" class="rail-empty">{{ $t('presentation.workspace.rail.emptyA') }}<br />{{ $t('presentation.workspace.rail.emptyB') }}</p>
        </nav>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import Icon from '@/components/common/Icon.vue'
import type { PptSlide } from '@/features/presentation/types'

/** 页面缩略图导轨：只做展示与拖拽手势，选中与重排请求由父组件处理。 */
const props = defineProps<{
  slides: PptSlide[]
  currentIndex: number
  canReorder: boolean
  preview: (id?: string) => string | undefined
}>()
const emit = defineEmits<{
  (e: 'select', index: number): void
  (e: 'reorder', from: number, to: number): void
}>()
const dragIndex = ref<number | null>(null)
function onDragStart(index: number) { if (props.canReorder) dragIndex.value = index }
function onDrop(index: number) {
  const from = dragIndex.value
  dragIndex.value = null
  if (from === null || from === index) return
  emit('reorder', from, index)
}
</script>

<style scoped>
.page-rail { width: 166px; flex-shrink: 0; overflow-y: auto; border-right: 1px solid var(--border); padding: 18px 12px; background: var(--surface); }
.page-rail > button { position: relative; display: block; width: 100%; margin-bottom: 18px; text-align: left; }
.rail-number { position: absolute; left: 0; top: 8px; color: var(--text-faint); font-size: 10px; }
.thumbnail-image { margin-left: 15px; aspect-ratio: 16 / 9; border: 1px solid var(--border); border-radius: 4px; overflow: hidden; background: var(--bg); }
.thumbnail-image img { display: block; width: 100%; height: 100%; object-fit: contain; }
.thumbnail-image > span { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; height: 100%; font-size: 10px; color: var(--text-faint); }
.selected .thumbnail-image { border-color: var(--accent); outline: 1px solid var(--accent); outline-offset: 1px; }
.selected .rail-number { color: var(--accent); }
.thumbnail-title { display: block; margin: 8px 0 0 15px; color: var(--text-muted); font-size: 11px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.rail-empty { color: var(--text-faint); font-size: 12px; line-height: 1.8; text-align: center; padding-top: 32px; }
button { transition: background 140ms, color 140ms, border-color 140ms; } button:disabled { opacity: .45; cursor: not-allowed; }
@media (max-width: 1200px) {
  button:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; } ::selection { color: var(--text); background: var(--accent-soft); }
  .page-rail { padding-inline: 8px; }
}
@media (max-width: 550px) {
  .page-rail { width: 92px; padding: 14px 6px; } .thumbnail-image { margin-left: 10px; } .rail-number { font-size: 9px; }
  .thumbnail-title { margin-left: 10px; font-size: 10px; } .thumbnail-image > span { font-size: 8px; } .thumbnail-image > span svg { width: 17px; }
}
.page-rail { width: var(--rail-width, 166px); border-right: 0; }
.is-compact .page-rail { width: clamp(92px, 19vw, 150px); border-right: 1px solid var(--border); }
.rail-hint { color: var(--text-faint); font-size: 10px; line-height: 1.6; margin-bottom: 10px; padding-left: 2px; }
.page-rail > button[draggable='true'] { cursor: grab; } .page-rail > button.dragging { opacity: .45; }
</style>
