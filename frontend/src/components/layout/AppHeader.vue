<template>
  <header class="header">
    <button
      v-if="mobile || sidebarCollapsed"
      class="header__btn"
      type="button"
      :title="mobile ? $t('common.a11y.toggleSidebar') : $t('common.nav.expandSidebar')"
      :aria-label="mobile ? $t('common.a11y.toggleSidebar') : $t('common.nav.expandSidebar')"
      @click="emit('toggleSidebar')"
    >
      <Icon :name="mobile ? 'menu' : 'sidebarLeft'" :size="18" />
    </button>

    <div class="header__title-wrap">
      <span
        v-if="online !== null"
        class="status-dot"
        :class="{ 'status-dot--off': !online }"
        :title="online ? $t('common.state.online') : $t('common.state.offline')"
      />
      <h1 class="header__title">{{ title }}</h1>
    </div>

    <div class="header__right">
      <CampusCapsule />
      <button
        v-if="mobile && route.name === 'chat'"
        type="button"
        class="header__btn"
        :title="$t('common.nav.newChat')"
        :aria-label="$t('common.nav.newChat')"
        :disabled="chat.streaming"
        @click="emit('newChat')"
      >
        <Icon name="plus" :size="18" />
      </button>
    </div>
  </header>
</template>

<script setup lang="ts">
// AppHeader —— 全端统一的 52px 清透顶栏（移动含安全区留白）：
// 左侧导航切换与当前上下文标题，右侧承接 34px 灵动课表/待办胶囊与移动端快速新建。
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import CampusCapsule from '@/features/campus/components/CampusCapsule.vue'
import { useChatStore } from '@/features/chat/store'

withDefaults(
  defineProps<{
    online?: boolean | null
    mobile?: boolean
    sidebarCollapsed?: boolean
  }>(),
  { online: null, mobile: false, sidebarCollapsed: false },
)
const emit = defineEmits<{ toggleSidebar: []; newChat: [] }>()

const route = useRoute()
const { t } = useI18n()
const chat = useChatStore()

const title = computed(() => {
  if (route.name === 'chat' && chat.currentId) {
    const active = chat.conversations.find((item) => item.id === chat.currentId)
    if (active?.title) return active.title
  }
  return route.meta.titleKey ? t(route.meta.titleKey as string) : t('common.app.name')
})
</script>

<style scoped>
.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  height: calc(var(--header-h) + env(safe-area-inset-top, 0px));
  flex-shrink: 0;
  padding: env(safe-area-inset-top, 0px) var(--space-3) 0;
  background: var(--surface);
  border-bottom: 1px solid var(--border);
}

.header__btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  flex-shrink: 0;
  border-radius: var(--radius-md);
  color: var(--text-muted);
}
.header__btn:hover:not(:disabled) {
  background: var(--surface-2);
  color: var(--text);
}
.header__btn:disabled {
  opacity: 0.45;
}

.header__title-wrap {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding-left: var(--space-1);
}
.status-dot {
  width: 6px;
  height: 6px;
  flex-shrink: 0;
  border-radius: 50%;
  background: var(--success-fill);
}
.status-dot--off {
  background: var(--seal);
}
.header__title {
  margin: 0;
  min-width: 0;
  font-size: var(--fs-lead);
  font-weight: 600;
  color: var(--text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.header__right {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  flex-shrink: 0;
  min-width: 0;
}

@media (max-width: 820px) {
  .header__btn {
    width: 42px;
    height: 42px;
  }
}
</style>
