<script setup lang="ts">
// LookSection —— 外观：三档主题偏好，选中立即生效（写 document 属性 + localStorage）。
// 「当前生效」单独一行，因为跟随系统时偏好与实际生效值可能不同。
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import AppRow from '@/components/ui/AppRow.vue'
import AppSection from '@/components/ui/AppSection.vue'
import { useThemeStore, type ThemePref } from '@/stores/theme'

defineProps<{ no: string }>()

const { t } = useI18n()
const theme = useThemeStore()

const options = computed<{ value: ThemePref; label: string; icon: string }[]>(() => [
  { value: 'light', label: t('profile.look.light'), icon: 'sun' },
  { value: 'dark', label: t('profile.look.dark'), icon: 'moon' },
  { value: 'system', label: t('profile.look.system'), icon: 'monitor' },
])

const effective = computed(() =>
  theme.theme === 'dark' ? t('profile.look.darkName') : t('profile.look.lightName'),
)
</script>

<template>
  <AppSection id="sec-look" :no="no" :title="$t('profile.section.look')">
    <AppRow :label="$t('profile.field.theme')">
      <div class="seg" role="radiogroup" :aria-label="$t('profile.field.theme')">
        <button
          v-for="opt in options"
          :key="opt.value"
          class="seg__btn"
          type="button"
          role="radio"
          :aria-checked="theme.pref === opt.value"
          :class="{ 'seg__btn--on': theme.pref === opt.value }"
          @click="theme.set(opt.value)"
        >
          <Icon :name="opt.icon" :size="15" />{{ opt.label }}
        </button>
      </div>
    </AppRow>

    <AppRow :label="$t('profile.field.effective')" last>
      <span class="value">{{ effective }}</span>
    </AppRow>
  </AppSection>
</template>

<style scoped>
.seg {
  display: flex;
  gap: var(--space-1);
  padding: 3px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface-2);
}

.seg__btn {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  height: 30px;
  padding: 0 var(--space-3);
  border: 0;
  border-radius: var(--radius-md);
  background: none;
  font: inherit;
  font-size: var(--fs-small);
  color: var(--text-muted);
  cursor: pointer;
  transition: background var(--fast) var(--ease), color var(--fast) var(--ease);
}

.seg__btn:hover {
  color: var(--text);
}

.seg__btn--on {
  background: var(--surface);
  color: var(--accent-ink);
  box-shadow: var(--shadow-xs);
}

.value {
  font-size: var(--fs-body);
  color: var(--text);
}
</style>
