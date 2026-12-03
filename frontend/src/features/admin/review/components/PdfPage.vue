<template>
  <div class="pdfv">
    <div class="pdfv-bar">
      <button class="pdfv-btn" :disabled="scale <= 50" :title="$t('adminStaging.pdf.zoomOut')" @click="setScale(Math.max(50, scale - 25))">−</button>
      <span class="pdfv-pct num">{{ scale }}%</span>
      <button class="pdfv-btn" :disabled="scale >= 400" :title="$t('adminStaging.pdf.zoomIn')" @click="setScale(Math.min(400, scale + 25))">＋</button>
      <button class="pdfv-btn wide" @click="setScale(100)">{{ $t('adminStaging.pdf.fitWidth') }}</button>
      <button class="pdfv-btn wide accent" :title="$t('adminStaging.pdf.fullscreen')" @click="open = true">⛶ {{ $t('adminStaging.pdf.enlarge') }}</button>
    </div>
    <div ref="scrollRef" class="pdfv-scroll">
      <img :src="url" class="pdfv-img" :style="{ width: scale + '%' }" :alt="$t('adminStaging.pdf.altPage')" @load="applyFocus" />
    </div>

    <Teleport to="body">
      <div v-if="open" class="pdfv-overlay" @click.self="open = false" @keydown.esc="open = false">
        <div class="pdfv-modal" role="dialog" aria-modal="true" :aria-label="$t('adminStaging.pdf.zoomDialog')">
          <div class="pdfv-bar modal-bar">
            <button class="pdfv-btn" :disabled="bigScale <= 50" @click="setBig(Math.max(50, bigScale - 25))">−</button>
            <span class="pdfv-pct num">{{ bigScale }}%</span>
            <button class="pdfv-btn" :disabled="bigScale >= 400" @click="setBig(Math.min(400, bigScale + 25))">＋</button>
            <button class="pdfv-btn wide" @click="setBig(100)">{{ $t('common.action.reset') }}</button>
            <span class="pdfv-hint">{{ $t('adminStaging.pdf.hint') }}</span>
            <button class="pdfv-btn wide close" @click="open = false">✕ {{ $t('common.action.close') }}</button>
          </div>
          <div ref="bigRef" class="pdfv-big" @wheel.prevent="onWheel">
            <img :src="url" :style="{ width: bigScale + '%' }" :alt="$t('adminStaging.pdf.altZoom')" />
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'

const props = withDefaults(defineProps<{ url: string; focusFraction?: number }>(), { focusFraction: 0 })

const scale = ref(100)
const bigScale = ref(100)
const open = ref(false)
const scrollRef = ref<HTMLElement>()
const bigRef = ref<HTMLElement>()

// 中心锚定缩放：缩放后调整滚动位置，使视野中心保持不变（而非跳回左上角）。
function centerZoom(el: HTMLElement | undefined, old: number, next: number) {
  if (!el || old === next) return
  const ratio = next / old
  nextTick(() => {
    el.scrollLeft = (el.scrollLeft + el.clientWidth / 2) * ratio - el.clientWidth / 2
    el.scrollTop = (el.scrollTop + el.clientHeight / 2) * ratio - el.clientHeight / 2
  })
}
function setScale(n: number) { const old = scale.value; scale.value = n; centerZoom(scrollRef.value, old, n) }
function setBig(n: number) { const old = bigScale.value; bigScale.value = n; centerZoom(bigRef.value, old, n) }
function onWheel(e: WheelEvent) {
  setBig(Math.max(50, Math.min(400, bigScale.value + (e.deltaY < 0 ? 25 : -25))))
}
// 滚到块在页内的相对位置（跟随审核进度）。图片加载完成后才有真实高度，
// 故 @load 与 watch 双触发，避免「滚动发生在加载前、永远停在页首」。
function applyFocus() {
  const el = scrollRef.value
  if (el) el.scrollTop = props.focusFraction * (el.scrollHeight - el.clientHeight)
}
watch([() => props.url, () => props.focusFraction], () => { nextTick(applyFocus) })
function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape') open.value = false
}
watch(open, (v) => {
  if (v) {
    bigScale.value = 100
    window.addEventListener('keydown', onKey)
  } else {
    window.removeEventListener('keydown', onKey)
  }
})
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<style scoped>
.pdfv { display: flex; flex-direction: column; min-height: 0; flex: 1; }
.pdfv-bar { display: flex; align-items: center; gap: 6px; padding: 6px 10px; border-bottom: 1px solid var(--border); background: var(--surface); flex-shrink: 0; }
.pdfv-btn { height: 26px; min-width: 26px; padding: 0 8px; border-radius: 6px; border: 1px solid var(--border-strong); background: var(--surface); color: var(--text-muted); font-size: 13px; font-family: var(--font); cursor: pointer; line-height: 1; }
.pdfv-btn:hover:not(:disabled) { background: var(--surface-2); color: var(--text); }
.pdfv-btn:disabled { opacity: 0.4; cursor: default; }
.pdfv-btn.wide { font-size: 11.5px; }
.pdfv-btn.accent { color: var(--accent-ink); border-color: var(--accent-border); background: var(--accent-soft); }
.pdfv-btn.close { margin-left: 0; color: var(--seal); border-color: var(--seal); }
.pdfv-pct { font-size: 11.5px; color: var(--text-muted); min-width: 40px; text-align: center; }
.pdfv-hint { margin-left: auto; font-size: 11px; color: var(--text-faint); }
.pdfv-scroll { flex: 1; overflow: auto; padding: 12px; background: var(--surface-2); }
.pdfv-img { display: block; border: 1px solid var(--border-strong); box-shadow: var(--shadow-md); background: var(--paper); max-width: none; }

.pdfv-overlay { position: fixed; inset: 0; z-index: var(--z-modal); background: rgb(10 16 28 / 72%); display: flex; align-items: center; justify-content: center; padding: 20px; }
.pdfv-modal { display: flex; flex-direction: column; width: min(1100px, 96vw); height: min(92vh, 1400px); background: var(--surface); border-radius: 12px; overflow: hidden; box-shadow: var(--shadow-lg); }
.modal-bar { border-bottom: 1px solid var(--border); }
.pdfv-big { flex: 1; overflow: auto; padding: 16px; background: var(--surface-2); }
.pdfv-big img { display: block; margin: 0 auto; max-width: none; border: 1px solid var(--border-strong); box-shadow: var(--shadow-md); background: var(--paper); }

.pdfv-scroll::-webkit-scrollbar, .pdfv-big::-webkit-scrollbar { width: 9px; height: 9px; }
.pdfv-scroll::-webkit-scrollbar-track, .pdfv-big::-webkit-scrollbar-track { background: transparent; }
.pdfv-scroll::-webkit-scrollbar-thumb, .pdfv-big::-webkit-scrollbar-thumb { background: var(--border-strong); border-radius: 5px; }
.pdfv-scroll::-webkit-scrollbar-thumb:hover, .pdfv-big::-webkit-scrollbar-thumb:hover { background: var(--accent-border); }
</style>