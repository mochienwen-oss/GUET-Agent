<template>
  <Teleport to="body">
    <Transition name="csheet">
      <div v-if="ui.campusSheetOpen" class="csheet-root" @keydown.esc.stop="close">
        <div class="csheet__scrim" @click="close" />

        <aside
          class="csheet"
          :class="{ 'is-dragging': dragging }"
          :style="sheetStyle"
          role="dialog"
          aria-modal="true"
          :aria-label="$t('campus.desk.title')"
        >
          <div
            class="csheet__grab"
            @pointerdown="onPointerDown"
            @pointermove="onPointerMove"
            @pointerup="onPointerUp"
            @pointercancel="onPointerUp"
          >
            <span class="csheet__pill" aria-hidden="true" />
          </div>

          <header class="csheet__head">
            <div class="seg" role="tablist" :aria-label="$t('campus.desk.title')" :style="{ '--tab-idx': tabIdx }">
              <span class="seg__thumb" aria-hidden="true" />
              <button
                v-for="tab in tabs"
                :key="tab.key"
                type="button"
                role="tab"
                class="seg__btn"
                :class="{ 'is-active': ui.campusSheetTab === tab.key }"
                :aria-selected="ui.campusSheetTab === tab.key"
                @click="selectTab(tab.key)"
              >
                <span>{{ tab.label }}</span>
                <span v-if="tab.badge" class="seg__badge tabular">{{ tab.badge }}</span>
              </button>
            </div>

            <button type="button" class="csheet__close" :aria-label="$t('common.action.close')" @click="close">
              <Icon name="close" :size="16" />
            </button>
          </header>

          <div class="csheet__body">
            <Transition name="pane-swap" mode="out-in">
              <TodaySchedulePanel
                v-if="ui.campusSheetTab === 'today'"
                key="today"
                @open-full="ui.openCampusSheet('week')"
                @school-login="onSchoolLogin"
              />

              <CourseTableCard v-else-if="ui.campusSheetTab === 'week'" key="week" />

              <section v-else key="portal" class="portal" :aria-label="$t('portal.title')">
                <div class="portal__bar">
                  <span class="portal__state" :class="'is-' + portal.streamState">
                    <i class="portal__dot" aria-hidden="true" />
                    <span>{{ stateText }}</span>
                  </span>
                  <button
                    type="button"
                    class="portal__refresh"
                    :title="$t('common.action.refresh')"
                    :aria-label="$t('common.action.refresh')"
                    :disabled="portal.loading"
                    @click="portal.sync()"
                  >
                    <Icon name="refresh" :size="14" :class="{ spinning: portal.loading }" />
                  </button>
                </div>

                <p v-if="portal.error === 'needLogin'" class="portal__notice">
                  {{ $t('portal.hint.needLogin') }}
                  <AppButton variant="link" size="sm" @click="onSchoolLogin">{{ $t('portal.hint.login') }}</AppButton>
                </p>
                <p v-else-if="portal.error === 'needMfa'" class="portal__notice">
                  {{ $t('portal.hint.needMfa') }}
                  <AppButton variant="link" size="sm" @click="mfaOpen = true">{{ $t('portal.mfa.action') }}</AppButton>
                </p>
                <p v-else-if="portal.error === 'network'" class="portal__notice portal__notice--warn">
                  {{ $t('portal.error.load') }}
                  <AppButton variant="link" size="sm" @click="portal.reload()">{{ $t('portal.error.retry') }}</AppButton>
                </p>

                <div class="portal__lists">
                  <PortalList
                    kind="todo"
                    :title="$t('portal.section.todos')"
                    :empty="$t('portal.empty.todos')"
                    :items="portal.pendingTodos"
                    :loading="portal.loading"
                    :seen-at="portal.seenAt"
                  />
                  <PortalList
                    kind="bulletin"
                    :title="$t('portal.section.bulletins')"
                    :empty="$t('portal.empty.bulletins')"
                    :items="portal.bulletins"
                    :loading="portal.loading"
                    :seen-at="portal.seenAt"
                  />
                </div>
              </section>
            </Transition>
          </div>
        </aside>

        <PortalMfaDialog :key="auth.sessionMarker" v-model="mfaOpen" @verified="onVerified" />
      </div>
    </Transition>
  </Teleport>
</template>

<script setup lang="ts">
// CampusSheet —— 课表与待办统合弹层（桌面右上角轻气泡 / 移动端支持 1:1 拖拽关闭的底部抽屉）。
// 位于 layout 层，合法组合 campus 与 portal 两域，内部分段在「今日 / 全周 / 待办」间滑动切换。
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import TodaySchedulePanel from '@/features/campus/components/TodaySchedulePanel.vue'
import CourseTableCard from '@/features/campus/components/CourseTableCard.vue'
import PortalList from '@/features/campus/portal/components/PortalList.vue'
import PortalMfaDialog from '@/features/campus/portal/components/PortalMfaDialog.vue'
import { usePortalStore } from '@/features/campus/portal/store'
import { useAuthStore } from '@/stores/auth'
import { useUiStore, type CampusSheetTab } from '@/stores/ui'

const emit = defineEmits<{ schoolLogin: [] }>()
const { t } = useI18n()
const portal = usePortalStore()
const auth = useAuthStore()
const ui = useUiStore()
const mfaOpen = ref(false)
watch(() => auth.sessionMarker, () => { mfaOpen.value = false }, { flush: 'sync' })

const tabs = computed<{ key: CampusSheetTab; label: string; badge?: string }[]>(() => [
  { key: 'today', label: t('campus.desk.tabToday') },
  { key: 'week', label: t('campus.desk.tabWeek') },
  {
    key: 'portal',
    label: t('campus.desk.tabPortal'),
    badge: portal.badge > 0 ? (portal.badge > 99 ? '99+' : String(portal.badge)) : undefined,
  },
])
const tabIdx = computed(() => Math.max(0, tabs.value.findIndex((item) => item.key === ui.campusSheetTab)))

const stateText = computed(() => {
  if (portal.error === 'needLogin') return t('portal.state.needLogin')
  if (portal.error === 'needMfa') return t('portal.state.needMfa')
  return t('portal.state.' + portal.streamState)
})

function selectTab(tab: CampusSheetTab) {
  ui.openCampusSheet(tab)
  if (tab === 'portal') portal.markSeen()
}
function close() {
  portal.markSeen()
  ui.closeCampusSheet()
}
function onSchoolLogin() {
  ui.closeCampusSheet()
  emit('schoolLogin')
}
async function onVerified() {
  portal.error = ''
  await portal.sync()
}

// ── 移动端 Bottom Sheet 1:1 拖拽关闭物理交互 ──
const dragging = ref(false)
const dragY = ref(0)
let startY = 0
let startTime = 0

const sheetStyle = computed(() => (dragY.value > 0 ? { transform: `translateY(${dragY.value}px)` } : undefined))
function onPointerDown(e: PointerEvent) {
  if (window.innerWidth > 820) return
  dragging.value = true
  startY = e.clientY
  startTime = performance.now()
  ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
}
function onPointerMove(e: PointerEvent) {
  if (!dragging.value) return
  dragY.value = Math.max(0, e.clientY - startY)
}
function onPointerUp(e: PointerEvent) {
  if (!dragging.value) return
  const dt = Math.max(1, performance.now() - startTime)
  const velocity = dragY.value / dt
  dragging.value = false
  try { ;(e.currentTarget as HTMLElement).releasePointerCapture(e.pointerId) } catch { /* ignore */ }
  if (dragY.value > 84 || velocity > 0.55) {
    dragY.value = 0
    close()
  } else {
    dragY.value = 0
  }
}

watch(() => ui.campusSheetOpen, (open) => {
  if (!open) {
    dragY.value = 0
    dragging.value = false
  } else if (ui.campusSheetTab === 'portal') {
    portal.markSeen()
  }
})
onMounted(() => {
  if (!portal.overview || portal.streamState === 'idle' || portal.streamState === 'expired') {
    void portal.sync()
  }
})
</script>

<style scoped>
.csheet-root { position: fixed; inset: 0; z-index: var(--z-modal); }
.csheet__scrim { position: fixed; inset: 0; background: transparent; }

.csheet {
  position: fixed;
  top: 58px;
  right: 16px;
  display: flex;
  flex-direction: column;
  width: min(398px, calc(100vw - 32px));
  max-height: min(78dvh, 640px);
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-2xl);
  box-shadow: var(--shadow-lg);
  overflow: hidden;
  transform-origin: top right;
  transition: transform var(--base) var(--ease-sheet);
}
.csheet.is-dragging { transition: none; }

.csheet__grab { display: none; justify-content: center; padding: 10px 0 4px; touch-action: none; cursor: grab; }
.csheet__pill { width: 36px; height: 4px; border-radius: var(--radius-pill); background: var(--border-strong); }

.csheet__head { display: flex; align-items: center; gap: var(--space-2); padding: 10px 12px; border-bottom: 1px solid var(--border); flex-shrink: 0; }
.seg { position: relative; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); flex: 1; padding: 3px; border-radius: var(--radius-md); background: var(--surface-2); }
.seg__thumb { position: absolute; top: 3px; bottom: 3px; left: 3px; width: calc((100% - 6px) / 3); border-radius: var(--radius-sm); background: var(--surface); box-shadow: var(--shadow-xs); pointer-events: none; transform: translateX(calc(var(--tab-idx, 0) * 100%)); transition: transform var(--base) var(--ease-sheet); }
.seg__btn { position: relative; z-index: 1; display: inline-flex; align-items: center; justify-content: center; gap: 4px; height: 30px; border-radius: var(--radius-sm); font-size: var(--fs-footnote); font-weight: 500; color: var(--text-muted); }
.seg__btn.is-active { color: var(--text); font-weight: 600; }
.seg__badge { padding: 0 5px; border-radius: var(--radius-pill); background: var(--seal); color: var(--text-on-accent); font-size: 10px; font-weight: 700; line-height: 15px; }

.csheet__close { display: inline-flex; align-items: center; justify-content: center; width: 34px; height: 34px; border-radius: var(--radius-sm); color: var(--text-faint); flex-shrink: 0; }
.csheet__close:hover { background: var(--surface-2); color: var(--text); }

.csheet__body { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 12px 12px 14px; }

.portal { display: flex; flex-direction: column; gap: 10px; }
.portal__bar { display: flex; align-items: center; justify-content: space-between; min-height: 28px; }
.portal__state { display: inline-flex; align-items: center; gap: 5px; font-size: var(--fs-footnote); color: var(--text-faint); }
.portal__dot { width: 6px; height: 6px; border-radius: 50%; background: var(--text-faint); }
.portal__state.is-live .portal__dot { background: var(--success-fill); }
.portal__state.is-connecting .portal__dot,
.portal__state.is-offline .portal__dot { background: var(--data-fill); }
.portal__state.is-expired .portal__dot { background: var(--seal); }
.portal__refresh { display: inline-flex; align-items: center; justify-content: center; width: 30px; height: 30px; border-radius: var(--radius-sm); color: var(--text-faint); }
.portal__refresh:hover:not(:disabled) { background: var(--surface-2); color: var(--text); }
.spinning { animation: ui-spin 0.9s cubic-bezier(0.2, 0.8, 0.2, 1) infinite; }

.portal__notice { display: flex; flex-wrap: wrap; align-items: center; gap: 4px var(--space-2); margin: 0; padding: 8px 10px; border: 1px solid var(--border); border-radius: var(--radius-sm); background: var(--surface-2); font-size: var(--fs-footnote); color: var(--text-muted); }
.portal__notice--warn { background: var(--tint-orange); }
.portal__lists { display: flex; flex-direction: column; gap: var(--space-3); }

.pane-swap-enter-active, .pane-swap-leave-active { transition: opacity 130ms var(--ease), transform 130ms var(--ease); }
.pane-swap-enter-from { opacity: 0; transform: translateY(4px); }
.pane-swap-leave-to { opacity: 0; transform: translateY(-4px); }

.csheet-enter-active, .csheet-leave-active { transition: opacity var(--base) var(--ease); }
.csheet-enter-active .csheet, .csheet-leave-active .csheet { transition: opacity var(--base) var(--ease-sheet), transform var(--base) var(--ease-sheet); }
.csheet-enter-from, .csheet-leave-to { opacity: 0; }
.csheet-enter-from .csheet, .csheet-leave-to .csheet { opacity: 0; transform: translateY(-6px) scale(0.96); }

@media (max-width: 820px) {
  .csheet__scrim { background: var(--scrim); }
  .csheet {
    top: auto; right: 0; left: 0; bottom: 0;
    width: 100%; max-height: 84dvh;
    border: 0; border-top: 1px solid var(--border);
    border-radius: var(--radius-2xl) var(--radius-2xl) 0 0;
    padding-bottom: env(safe-area-inset-bottom, 0);
    transform-origin: bottom center;
  }
  .csheet__grab { display: flex; }
  .csheet__head { padding: 4px 12px 10px; }
  .csheet__body { padding: 10px 10px 16px; }
  .csheet-enter-from .csheet, .csheet-leave-to .csheet { opacity: 1; transform: translateY(100%); }
}
</style>
