<template>
  <div class="shell" :class="{ 'is-side-collapsed': ui.sidebarCollapsed, 'is-mobile': mobile }">
    <aside
      v-if="!mobile"
      v-show="!ui.sidebarCollapsed"
      class="shell__aside"
      :aria-label="$t('common.nav.workspace')"
    >
      <AppSidebar
        :online="online"
        @navigate="closeMobile"
        @close="ui.toggleSidebar()"
        @school-login="schoolLoginOpen = true"
        @logout="logoutOpen = true"
        @open-schedule="ui.openCampusSheet('week')"
      />
    </aside>

    <AppDrawer v-else v-model="ui.mobileNavOpen" side="left" width="288px" :title="$t('common.nav.workspace')">
      <AppSidebar
        :online="online"
        @navigate="closeMobile"
        @close="ui.setMobileNav(false)"
        @school-login="schoolLoginOpen = true"
        @logout="logoutOpen = true"
        @open-schedule="openMobileSchedule"
      />
    </AppDrawer>

    <div class="shell__main">
      <AppHeader
        :online="online"
        :mobile="mobile"
        :sidebar-collapsed="ui.sidebarCollapsed"
        @toggle-sidebar="toggleNav"
        @new-chat="quickNewChat"
      />

      <RouterView v-slot="{ Component }">
        <component :is="Component" @school-login="schoolLoginOpen = true" />
      </RouterView>
    </div>

    <MobileNav v-if="mobile" />
    <CampusSheet @school-login="schoolLoginOpen = true" />
    <SchoolLoginModal v-if="schoolLoginOpen" @close="schoolLoginOpen = false" @success="onSchoolLoginSuccess" />

    <AppDialog v-model="logoutOpen" :title="$t('profile.logout.title')" width="400px">
      <p class="confirm">{{ $t('profile.logout.hint') }}</p>
      <template #footer>
        <AppButton @click="logoutOpen = false">{{ $t('common.action.cancel') }}</AppButton>
        <AppButton variant="danger" :loading="signingOut" @click="confirmLogout">{{ $t('profile.logout.action') }}</AppButton>
      </template>
    </AppDialog>
  </div>
</template>

<script setup lang="ts">
// AppLayout —— 移动优先双端工作台外壳：可收合左目录栏 + 统一清透顶栏 + 全端主区 + 灵动课表/待办浮层。
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import AppSidebar from '@/components/layout/AppSidebar.vue'
import AppHeader from '@/components/layout/AppHeader.vue'
import CampusSheet from '@/components/layout/CampusSheet.vue'
import MobileNav from '@/components/layout/MobileNav.vue'
import AppDrawer from '@/components/ui/AppDrawer.vue'
import AppDialog from '@/components/ui/AppDialog.vue'
import AppButton from '@/components/ui/AppButton.vue'
import SchoolLoginModal from '@/features/auth/components/SchoolLoginModal.vue'
import { useUiStore } from '@/stores/ui'
import { useAuthStore } from '@/stores/auth'
import { useChatStore } from '@/features/chat/store'
import { useCampusStore } from '@/features/campus/store'
import { usePresentationStore } from '@/features/presentation/store'
import { usePortalStore } from '@/features/portal/store'
import api from '@/api/client'

const router = useRouter(), ui = useUiStore(), auth = useAuthStore()
const chat = useChatStore(), campus = useCampusStore(), ppt = usePresentationStore(), portal = usePortalStore()
ppt.clearTask()

const mobile = ref(false), online = ref<boolean | null>(null)
const schoolLoginOpen = ref(false), logoutOpen = ref(false), signingOut = ref(false)
const mobileQuery = window.matchMedia('(max-width: 820px)')

function syncBreakpoints() {
  mobile.value = mobileQuery.matches
  if (!mobileQuery.matches) ui.setMobileNav(false)
}
function closeMobile() { if (mobile.value) ui.setMobileNav(false) }
function toggleNav() {
  if (mobile.value) ui.setMobileNav(!ui.mobileNavOpen)
  else ui.toggleSidebar()
}
function openMobileSchedule() {
  closeMobile()
  ui.openCampusSheet('week')
}
function quickNewChat() {
  chat.newConversation()
  void router.push('/')
}

let healthTimer: ReturnType<typeof setTimeout> | undefined, healthBusy = false, unmounted = false
function scheduleHealth(delay: number) {
  if (unmounted) return
  if (healthTimer) clearTimeout(healthTimer)
  healthTimer = setTimeout(() => { void checkHealth() }, delay)
}
async function checkHealth() {
  if (healthTimer) { clearTimeout(healthTimer); healthTimer = undefined }
  if (document.visibilityState === 'hidden') { scheduleHealth(15000); return }
  if (healthBusy) { scheduleHealth(1000); return }
  healthBusy = true
  const wasOffline = online.value === false
  try { await api.get('/health', { timeout: 8000 }); online.value = true }
  catch { online.value = false }
  finally { healthBusy = false; scheduleHealth(online.value ? 60000 : 15000) }
  if (wasOffline && online.value) { void chat.loadConversations(); void ppt.loadList(); void portal.sync() }
}
const recheckHealth = () => { if (document.visibilityState === 'visible') void checkHealth() }
function onSchoolLoginSuccess() { schoolLoginOpen.value = false; void campus.syncTable(); portal.restart(); void checkHealth() }
async function confirmLogout() {
  signingOut.value = true
  try { await auth.logout(); logoutOpen.value = false; await router.push('/login') }
  finally { signingOut.value = false }
}

onMounted(() => {
  syncBreakpoints()
  mobileQuery.addEventListener('change', syncBreakpoints)
  void chat.loadConversations(); void ppt.loadList(); void checkHealth()
  document.addEventListener('visibilitychange', recheckHealth); window.addEventListener('focus', recheckHealth)
  portal.start()
})
onBeforeUnmount(() => {
  unmounted = true
  mobileQuery.removeEventListener('change', syncBreakpoints)
  document.removeEventListener('visibilitychange', recheckHealth); window.removeEventListener('focus', recheckHealth)
  if (healthTimer) clearTimeout(healthTimer)
  healthTimer = undefined; portal.stop()
})
</script>

<style scoped>
.shell { display: flex; height: 100dvh; overflow: hidden; background: var(--bg); }
.shell__aside { display: flex; width: var(--sidebar-w); flex-shrink: 0; }
.shell__main { position: relative; flex: 1; min-width: 0; display: flex; flex-direction: column; overflow: hidden; }
.confirm { margin: 0; font-size: var(--fs-body); line-height: var(--lh-body); color: var(--text-muted); }

@media (max-width: 820px) {
  .shell__main { padding-bottom: calc(58px + env(safe-area-inset-bottom, 0px)); }
}
</style>
