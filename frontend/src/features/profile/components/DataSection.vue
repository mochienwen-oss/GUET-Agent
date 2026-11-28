<script setup lang="ts">
// DataSection —— 会话与登录：会话计数 + 退出入口（破坏性操作只用文字链接，
// 不给它实底按钮的视觉权重）。
import AppRow from '@/components/ui/AppRow.vue'
import AppSection from '@/components/ui/AppSection.vue'
import { useChatStore } from '@/features/chat/store'

defineProps<{ no: string }>()
const emit = defineEmits<{ (e: 'logout'): void }>()

const chat = useChatStore()
</script>

<template>
  <AppSection id="sec-data" :no="no" :title="$t('profile.section.data')">
    <AppRow :label="$t('profile.field.conversations')">
      <span class="count tabular">{{ chat.conversations.length }}</span>
      <span class="hint">{{ $t('profile.data.unit') }}</span>
    </AppRow>

    <AppRow :label="$t('profile.field.logout')" last>
      <button class="link" type="button" @click="emit('logout')">{{ $t('profile.logout.action') }}</button>
      <span class="hint">{{ $t('profile.data.logoutHint') }}</span>
    </AppRow>
  </AppSection>
</template>

<style scoped>
.count {
  font-size: var(--fs-subtitle);
  font-weight: 600;
  color: var(--text);
}

.hint {
  font-size: var(--fs-small);
  color: var(--text-faint);
}

.link {
  padding: 0;
  border: 0;
  background: none;
  font: inherit;
  font-size: var(--fs-body);
  color: var(--danger);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}
</style>
