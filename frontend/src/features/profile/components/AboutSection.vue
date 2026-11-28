<script setup lang="ts">
// AboutSection —— 关于：版本与两段说明。说明文字是产品承诺，不是装饰，
// 所以放在最后且不折叠。
import AppRow from '@/components/ui/AppRow.vue'
import AppSection from '@/components/ui/AppSection.vue'

defineProps<{ no: string }>()
</script>

<template>
  <AppSection id="sec-about" :no="no" :title="$t('profile.section.about')">
    <AppRow :label="$t('profile.field.version')">
      <span class="value tabular">{{ $t('profile.about.versionValue') }}</span>
    </AppRow>

    <AppRow :label="$t('profile.field.privacy')">
      <p class="prose">{{ $t('profile.about.privacyValue') }}</p>
    </AppRow>

    <AppRow :label="$t('profile.field.memory')" last>
      <p class="prose">{{ $t('profile.about.memoryValue') }}</p>
    </AppRow>
  </AppSection>
</template>

<style scoped>
.value {
  font-size: var(--fs-body);
  color: var(--text);
}

.prose {
  margin: 0;
  max-width: 68ch;
  font-size: var(--fs-body);
  line-height: var(--lh-body);
  color: var(--text-muted);
}
</style>
