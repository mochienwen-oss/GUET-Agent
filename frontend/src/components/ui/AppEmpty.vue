<template>
  <div class="empty">
    <div class="empty__rule" aria-hidden="true" />
    <Icon v-if="icon" class="empty__icon" :name="icon" :size="22" />
    <p class="empty__title">{{ title }}</p>
    <p v-if="hint" class="empty__hint">{{ hint }}</p>
    <slot />
  </div>
</template>

<script setup lang="ts">
// AppEmpty —— 空状态。文案必须回答「为什么空 + 下一步做什么」，
// 所以 hint 与默认插槽（放主操作）才是主要接口，图标只是辅佐。
import Icon from '@/components/common/Icon.vue'
withDefaults(defineProps<{ title: string; hint?: string; icon?: string }>(), { icon: 'docs' })
</script>

<style scoped>
.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-12) var(--space-6);
  text-align: center;
}
.empty__rule { width: 48px; height: 3px; background: var(--band-4); border-radius: 2px; margin-bottom: var(--space-3); }
.empty__icon { color: var(--text-faint); }
.empty__title { margin: 0; font-size: var(--fs-lead); font-weight: 600; color: var(--text); }
.empty__hint { margin: 0; max-width: 42ch; font-size: var(--fs-small); line-height: var(--lh-body); color: var(--text-muted); }
</style>
