<template>
  <nav class="mnav" :aria-label="$t('common.nav.workspace')">
    <RouterLink
      v-for="item in links"
      :key="item.to"
      :to="item.to"
      class="mnav__item"
      :class="{ 'is-active': active(item.to) }"
    >
      <span class="mnav__pill"><Icon :name="item.icon" :size="19" /></span>
      <span class="mnav__label">{{ $t(item.label) }}</span>
    </RouterLink>

    <button
      type="button"
      class="mnav__item"
      :class="{ 'is-active': ui.campusSheetOpen }"
      @click="ui.toggleCampusSheet('week')"
    >
      <span class="mnav__pill"><Icon name="calendar" :size="19" /></span>
      <span class="mnav__label">{{ $t('campus.desk.sidebarEntry') }}</span>
    </button>

    <RouterLink
      to="/profile"
      class="mnav__item"
      :class="{ 'is-active': active('/profile') }"
    >
      <span class="mnav__pill"><Icon name="user" :size="19" /></span>
      <span class="mnav__label">{{ $t('common.nav.profile') }}</span>
    </RouterLink>
  </nav>
</template>

<script setup lang="ts">
// MobileNav —— 移动端底部四段原生胶囊导航（带 Material 3 / iOS 药丸缩放微交互与安全区适配）。
import { useRoute } from 'vue-router'
import Icon from '@/components/common/Icon.vue'
import { useUiStore } from '@/stores/ui'

const route = useRoute()
const ui = useUiStore()
const links = [
  { to: '/', icon: 'chat', label: 'common.nav.chat' },
  { to: '/presentations', icon: 'presentation', label: 'common.nav.presentations' },
]

function active(to: string) {
  return to === '/' ? route.path === '/' : route.path.startsWith(to)
}
</script>

<style scoped>
.mnav {
  display: none;
  position: fixed;
  inset: auto 0 0 0;
  z-index: var(--z-sticky);
  padding: 4px var(--space-2) calc(4px + env(safe-area-inset-bottom, 0px));
  background: var(--surface);
  border-top: 1px solid var(--border);
}

.mnav__item {
  display: flex;
  flex: 1;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  height: 50px;
  color: var(--text-faint);
  font-size: var(--fs-caption);
  font-weight: 500;
  text-decoration: none;
  transition: color var(--fast) var(--ease), transform var(--fast) var(--ease);
}
.mnav__item:active {
  transform: scale(0.94);
}

.mnav__pill {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 26px;
}
.mnav__pill::before {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: var(--radius-pill);
  background: var(--accent-soft);
  opacity: 0;
  transform: scaleX(0.5);
  transition: transform var(--base) var(--ease-sheet), opacity var(--fast) var(--ease);
}
.mnav__pill svg {
  position: relative;
  z-index: 1;
  transition: transform var(--fast) var(--ease);
}

.mnav__item.is-active {
  color: var(--accent-ink);
  font-weight: 600;
}
.mnav__item.is-active .mnav__pill::before {
  opacity: 1;
  transform: scaleX(1);
}
.mnav__item.is-active .mnav__pill svg {
  transform: translateY(-0.5px);
}

@media (max-width: 820px) {
  .mnav { display: flex; }
}
</style>
