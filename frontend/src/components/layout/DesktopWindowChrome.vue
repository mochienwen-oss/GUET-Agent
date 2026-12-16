<template>
  <div v-if="native" id="desktop-window-chrome" class="window-chrome" role="group" :aria-label="copy.group">
    <button id="desktop-window-minimize" class="window-button" type="button" :title="copy.minimize" :aria-label="copy.minimize" @click="act('minimize')">
      <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8.5h10" /></svg>
    </button>
    <button id="desktop-window-maximize" class="window-button" type="button" :disabled="!state.canMaximize"
      :title="maximizeLabel" :aria-label="maximizeLabel" :data-maximized="state.maximized" @click="act('toggleMaximize')">
      <svg v-if="state.maximized" viewBox="0 0 16 16" aria-hidden="true"><path d="M5.5 5.5V3h7.5v7.5h-2.5M3 5.5h7.5V13H3z" /></svg>
      <svg v-else viewBox="0 0 16 16" aria-hidden="true"><path d="M3 3h10v10H3z" /></svg>
    </button>
    <button id="desktop-window-close" class="window-button window-button--close" type="button" :title="copy.close" :aria-label="copy.close" @click="act('close')">
      <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m3.5 3.5 9 9m0-9-9 9" /></svg>
    </button>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

interface NativeState {
  maximized: boolean
  canMaximize: boolean
}
interface WindowChrome {
  getState(): Promise<NativeState>
  minimize(): Promise<void>
  toggleMaximize(): Promise<void>
  close(): Promise<void>
  onState(listener: (state: NativeState) => void): () => void
}
const native = typeof window === 'undefined' ? undefined : (window as Window & { guetWindowChrome?: WindowChrome }).guetWindowChrome
const { locale } = useI18n()
const copy = computed(() => locale.value.startsWith('en')
  ? {group:'Window controls', minimize:'Minimize', maximize:'Maximize', restore:'Restore', close:'Close'}
  : {group:'\u7a97\u53e3\u63a7\u5236', minimize:'\u6700\u5c0f\u5316', maximize:'\u6700\u5927\u5316', restore:'\u8fd8\u539f', close:'\u5173\u95ed'})
const state = ref<NativeState>({maximized:false,canMaximize:false})
const maximizeLabel = computed(() => state.value.maximized ? copy.value.restore : copy.value.maximize)
let subscribed: (() => void) | undefined
let received = false
let alive = true
onMounted(() => {
  if (!native) return
  subscribed = native.onState(value => {
    if (alive) { received = true; state.value = value }
  })
  void native.getState().then(value => {
    if (alive && !received) state.value = value
  }).catch(() => {})
})
onBeforeUnmount(() => { alive = false; subscribed?.() })
function act(action: 'minimize'|'toggleMaximize'|'close') {
  if (native) void native[action]().catch(() => {})
}
</script>

<style scoped>
.window-chrome {
  display: flex;
  align-self: stretch;
  align-items: stretch;
  justify-content: flex-end;
  flex: 0 0 auto;
  height: 100%;
  color: var(--text-muted);
  -webkit-app-region: no-drag;
  app-region: no-drag;
}
.window-button {
  display: inline-grid;
  place-items: center;
  min-width: 40px;
  border: 0;
  padding: 0;
  border-radius: 0;
  color: inherit;
  background: transparent;
  -webkit-app-region: no-drag;
  app-region: no-drag;
}
.window-button svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.15; pointer-events: none; }
.window-button:hover:not(:disabled) { color:var(--text); background: var(--surface-2); }
.window-button--close:hover { color:#fff !important; background:#c42b1c !important; }
.window-button:focus-visible { outline: 2px solid currentColor; outline-offset: -4px; }
.window-button:disabled { opacity: .42; }
@media (max-width: 820px) { .window-button { min-width: 38px; } }
</style>
