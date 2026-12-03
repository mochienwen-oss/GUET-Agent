<template>
  <aside class="side" :aria-label="$t('common.nav.workspace')">
    <div class="side__top">
      <div class="brand">
        <BrandLogo :size="28" />
        <div class="brand__text">
          <div class="brand__row">
            <span class="brand__name">SAI</span>
            <span
              v-if="online !== null"
              class="brand__dot"
              :class="{ 'is-off': !online }"
              :title="online ? $t('common.state.online') : $t('common.state.offline')"
            />
          </div>
          <span class="brand__sub">{{ $t('common.app.org') }}</span>
        </div>
        <button
          type="button"
          class="brand__collapse"
          :title="$t('common.nav.collapseSidebar')"
          :aria-label="$t('common.nav.collapseSidebar')"
          @click="emit('close')"
        >
          <Icon name="sidebarLeft" :size="16" />
        </button>
      </div>

      <AppButton
        class="side__new"
        variant="primary"
        block
        icon="plus"
        :disabled="chat.streaming"
        @click="onNew"
      >
        {{ $t('common.nav.newChat') }}
      </AppButton>

      <nav class="nav" :aria-label="$t('common.nav.workspace')">
        <RouterLink to="/" class="nav__link" :class="{ 'is-active': route.name === 'chat' }" @click="onNavigate">
          <Icon name="chat" :size="16" /><span>{{ $t('common.nav.chat') }}</span>
        </RouterLink>
        <button type="button" class="nav__link nav__link--schedule" :class="{ 'is-active': ui.campusSheetOpen }" @click="openSchedule">
          <Icon name="calendar" :size="16" />
          <span>{{ $t('campus.desk.sidebarEntry') }}</span>
          <span v-if="weekTag" class="nav__badge tabular">{{ weekTag }}</span>
        </button>
      </nav>
    </div>

    <div class="side__body">
      <SidebarHistory />
    </div>

    <div class="side__foot">
      <AccountMenu @school-login="emit('schoolLogin')" @logout="emit('logout')" />
    </div>
  </aside>
</template>

<script setup lang="ts">
// AppSidebar —— 档案目录栏：学院识别 + 状态点、主新建、三级入口（含全周课表）、最近清单、证件身份条。
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import BrandLogo from '@/components/common/BrandLogo.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AccountMenu from '@/components/layout/AccountMenu.vue'
import SidebarHistory from '@/features/chat/components/SidebarHistory.vue'
import { useChatStore } from '@/features/chat/store'
import { useCampusStore } from '@/features/campus/store'
import { useUiStore } from '@/stores/ui'
import { computeCurrentWeek } from '@/features/campus/schedule'

withDefaults(defineProps<{ online?: boolean | null }>(), { online: null })
const emit = defineEmits<{
  navigate: []
  close: []
  schoolLogin: []
  logout: []
  openSchedule: []
}>()

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const chat = useChatStore()
const campus = useCampusStore()
const ui = useUiStore()


const currentWeek = computed(() => {
  const sem = campus.courseTable?.semester
  return sem ? computeCurrentWeek(sem.startDate, sem.endDate) : 0
})
const weekTag = computed(() => (currentWeek.value > 0 ? t('campus.table.weekOnly', { week: currentWeek.value }) : ''))

function onNavigate() {
  emit('navigate')
}

function openSchedule() {
  emit('openSchedule')
  emit('navigate')
}

async function onNew() {
  chat.newConversation()
  await router.push('/')
  emit('navigate')
}
</script>

<style scoped>
.side {
  display: flex;
  flex-direction: column;
  width: 100%;
  min-width: 0;
  min-height: 0;
  height: 100%;
  background: var(--sidebar);
  border-right: 1px solid var(--border);
}
.side__top {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-3) var(--space-2);
}

.brand {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 2px var(--space-1);
}
.brand__text { display: flex; flex-direction: column; min-width: 0; flex: 1; line-height: 1.25; }
.brand__row { display: flex; align-items: center; gap: 6px; }
.brand__name { font-size: var(--fs-body); font-weight: 700; letter-spacing: 0.03em; color: var(--text); }
.brand__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--success-fill);
}
.brand__dot.is-off { background: var(--seal); }
.brand__sub {
  font-size: var(--fs-caption);
  color: var(--text-faint);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.brand__collapse {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  flex-shrink: 0;
  border-radius: var(--radius-sm);
  color: var(--text-faint);
}
.brand__collapse:hover {
  background: var(--surface);
  color: var(--text);
}

.side__new {
  margin: 0;
}

.nav { display: flex; flex-direction: column; gap: 2px; }
.nav__link {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: 7px var(--space-3);
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  color: var(--text-muted);
  font-size: var(--fs-small);
  font-weight: 500;
  text-align: left;
  text-decoration: none;
  transition: background var(--fast) var(--ease), color var(--fast) var(--ease), border-color var(--fast) var(--ease);
}
.nav__link:hover { background: var(--surface); color: var(--text); }
.nav__link.is-active {
  background: var(--surface);
  border-color: var(--border);
  color: var(--accent-ink);
  font-weight: 600;
  box-shadow: var(--shadow-xs);
}
.nav__badge {
  margin-left: auto;
  padding: 1px 6px;
  border: 1px solid var(--border);
  border-radius: var(--radius-chip);
  background: var(--data-soft);
  color: var(--data);
  font-size: var(--fs-caption);
  font-weight: 600;
}

.side__body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding-top: var(--space-2);
  border-top: 1px solid var(--border);
}


.side__foot {
  padding: var(--space-2);
  border-top: 1px solid var(--border);
}

@media (max-width: 820px) {
  .side { border-right: 0; }
}
</style>
