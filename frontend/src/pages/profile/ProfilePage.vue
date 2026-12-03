<script setup lang="ts">
// ProfilePage —— 个人中心。页面本身只做三件事：页头、左栏栏目条、右侧六节的编排。
// 每一节都是独立组件（features/profile/components），页头与索引留在页面里，
// 因为滚动监听必须知道「这一页有哪几节」。
//
// 索引是**栏目条**（点哪去哪、滚动高亮跟随），不是描述型目录 ——
// 描述会让索引变成第二份正文，读起来比页面本身还累。
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { useAuthStore } from '@/stores/auth'
import { useChatStore } from '@/features/chat/store'
import IdentityCard from '@/features/profile/components/IdentityCard.vue'
import IdentitySection from '@/features/profile/components/IdentitySection.vue'
import SchoolSection from '@/features/profile/components/SchoolSection.vue'
import EmailNotificationSection from '@/features/profile/components/EmailNotificationSection.vue'
import EmailDeliverySection from '@/features/profile/components/EmailDeliverySection.vue'
import type { EmailNotificationSettings } from '@/features/profile/emailNotifications'
import MemorySection from '@/features/profile/components/MemorySection.vue'
import LookSection from '@/features/profile/components/LookSection.vue'
import DataSection from '@/features/profile/components/DataSection.vue'
import AboutSection from '@/features/profile/components/AboutSection.vue'

const props = defineProps<{ embedded?: boolean; initialSection?: string; schoolVersion?: number }>()
const emit = defineEmits<{ (e: 'logout'): void; (e: 'school-login'): void }>()

const { t } = useI18n()
const auth = useAuthStore()
const chat = useChatStore()
const router = useRouter()
const emailSettings = ref<EmailNotificationSettings>()

const roleLabel = computed(() => t(auth.isAdmin ? 'profile.role.admin' : 'profile.role.user'))

// 编号随渲染顺序生成：管理员少了学校账号一节时不再跳号
const sections = computed(() => {
  const list: { id: string; label: string }[] = [{ id: 'sec-identity', label: t('profile.section.identity') }]
  if (!auth.isAdmin) {
    list.push({ id: 'sec-school', label: t('profile.section.school') })
    list.push({ id: 'sec-notifications', label: t('profile.section.email') })
    list.push({ id: 'sec-email-delivery', label: t('profile.section.emailDelivery') })
  }
  list.push({ id: 'sec-memory', label: t('profile.section.memory') })
  list.push({ id: 'sec-look', label: t('profile.section.look') })
  list.push({ id: 'sec-data', label: t('profile.section.data') })
  list.push({ id: 'sec-about', label: t('profile.section.about') })
  return list.map((s, i) => ({ ...s, no: String(i + 1).padStart(2, '0') }))
})

function sectionNo(id: string) {
  return sections.value.find((s) => s.id === id)?.no || ''
}

const active = ref('sec-identity')
const scrollEl = ref<HTMLElement>()

function jump(id: string) {
  const el = document.getElementById(id)
  if (!el) return // 管理员没有学校账号小节，点了就落空
  active.value = id
  el.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

// scroll-spy：用相对容器的位置判断，不用 offsetTop（offsetParent 未必是滚动容器）
function onScroll() {
  const root = scrollEl.value
  if (!root) return
  const rootTop = root.getBoundingClientRect().top
  let current = sections.value[0].id
  for (const s of sections.value) {
    const el = document.getElementById(s.id)
    if (!el) continue
    if (el.getBoundingClientRect().top - rootTop <= 96) current = s.id
  }
  active.value = current
}

async function onLogout() {
  await auth.logout()
  emit('logout')
  void router.replace('/login')
}

onMounted(() => {
  void chat.loadConversations()
  void nextTick(onScroll)
  if (props.initialSection) jump(props.initialSection)
})
</script>

<template>
  <div class="profile" :class="{ 'profile--embedded': embedded }">
    <div ref="scrollEl" class="p-scroll" @scroll.passive="onScroll">
      <header class="p-head">
        <div>
          <h1 class="p-head__title">{{ $t('profile.title') }}</h1>
          <p class="p-head__sub">{{ $t('profile.head.sub') }}</p>
        </div>
        <span class="p-head__mark">{{ roleLabel }}</span>
      </header>

      <div class="p-body">
        <aside class="p-aside">
          <IdentityCard />

          <nav class="p-index" :aria-label="$t('profile.index.label')">
            <button
              v-for="s in sections"
              :key="s.id"
              class="index-row"
              :class="{ 'index-row--on': active === s.id }"
              type="button"
              :aria-current="active === s.id ? 'true' : undefined"
              @click="jump(s.id)"
            >
              <span class="index-row__no tabular">{{ s.no }}</span>
              <span class="index-row__label">{{ s.label }}</span>
            </button>
          </nav>
        </aside>

        <div class="p-main">
          <IdentitySection :no="sectionNo('sec-identity')" />
          <SchoolSection
            v-if="!auth.isAdmin"
            :no="sectionNo('sec-school')"
            :school-version="schoolVersion"
            @reauth="emit('school-login')"
          />
          <EmailNotificationSection v-if="!auth.isAdmin" :no="sectionNo('sec-notifications')"
            @reauth="emit('school-login')" @settings-change="emailSettings = $event" />
          <EmailDeliverySection v-if="!auth.isAdmin" :no="sectionNo('sec-email-delivery')" :settings="emailSettings"
            @verify-address="jump('sec-notifications')" @reauth="emit('school-login')" />
          <MemorySection :no="sectionNo('sec-memory')" :active="active === 'sec-memory'" />
          <LookSection :no="sectionNo('sec-look')" />
          <DataSection :no="sectionNo('sec-data')" @logout="onLogout" />
          <AboutSection :no="sectionNo('sec-about')" />

          <p class="p-foot">{{ $t('profile.footer') }}</p>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.profile {
  height: 100%;
  min-height: 0;
  background: var(--bg);
}

.profile--embedded {
  height: auto;
}

.p-scroll {
  height: 100%;
  overflow-y: auto;
  padding: 0 var(--space-6) var(--space-8);
}

.p-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--space-4);
  padding: var(--space-6) 0 var(--space-4);
  max-width: var(--container-wide);
  margin: 0 auto;
}

.p-head__title {
  margin: 0;
  font-size: var(--fs-heading);
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--text);
}

.p-head__sub {
  margin: var(--space-1) 0 0;
  font-size: var(--fs-small);
  color: var(--text-muted);
}

.p-head__mark {
  padding: 3px var(--space-2);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-chip);
  font-size: var(--fs-caption);
  color: var(--text-muted);
  white-space: nowrap;
}

.p-body {
  display: grid;
  grid-template-columns: 248px minmax(0, 1fr);
  gap: var(--space-8);
  max-width: var(--container-wide);
  margin: 0 auto;
  padding-top: var(--space-2);
}

.p-aside {
  position: sticky;
  top: var(--space-4);
  align-self: start;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.p-index {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.index-row {
  display: flex;
  align-items: baseline;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border: 0;
  border-radius: var(--radius-md);
  background: none;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background var(--fast) var(--ease), color var(--fast) var(--ease);
}

.index-row:hover {
  background: var(--surface-2);
}

.index-row--on {
  background: var(--accent-soft);
}

.index-row__no {
  font-size: var(--fs-caption);
  letter-spacing: 0.06em;
  color: var(--text-faint);
}

.index-row__label {
  font-size: var(--fs-body);
  color: var(--text-muted);
}

.index-row--on .index-row__label {
  color: var(--accent-ink);
  font-weight: 500;
}

.index-row--on .index-row__no {
  color: var(--accent);
}

.p-main {
  min-width: 0;
  padding-bottom: var(--space-8);
}

.p-main > :first-child {
  border-top: 0;
}

.p-foot {
  margin: var(--space-8) 0 0;
  padding-top: var(--space-4);
  border-top: 1px solid var(--border);
  font-size: var(--fs-caption);
  color: var(--text-faint);
}

@media (max-width: 980px) {
  .p-body {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-6);
  }

  .p-aside {
    position: static;
    flex-direction: row;
    align-items: flex-start;
    gap: var(--space-4);
  }

  .p-index {
    flex: 1;
    min-width: 0;
  }

  .p-scroll {
    padding: 0 var(--space-4) var(--space-8);
  }
}

@media (max-width: 640px) {
  .p-aside {
    flex-direction: column;
  }

  .p-aside :deep(.id-card) {
    width: 100%;
  }
}
</style>
