<script setup lang="ts">
// SchoolSection —— 学校账号：只展示会话事实与一个「重新认证」入口。
// 重新认证走弹窗（emit 给外层），因为它是本页之外的流程，不该把页面顶走。
// 取不到状态时显示「无法确认」而不是猜「有效」。
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import AppRow from '@/components/ui/AppRow.vue'
import AppSection from '@/components/ui/AppSection.vue'
import { campusSessionState } from '@/features/campus/api'

const props = defineProps<{ no: string; schoolVersion?: number }>()
const emit = defineEmits<{ (e: 'reauth'): void }>()

const { t } = useI18n()
const state = ref<{ has_session: boolean } | null>(null)

const stateLabel = computed(() => {
  if (state.value === null) return t('profile.school.session.unknown')
  return state.value.has_session ? t('profile.school.session.valid') : t('profile.school.session.expired')
})
const offline = computed(() => state.value !== null && !state.value.has_session)

async function load() {
  try {
    state.value = await campusSessionState()
  } catch {
    state.value = null
  }
}

onMounted(load)
watch(() => props.schoolVersion, load)
</script>

<template>
  <AppSection id="sec-school" :no="no" :title="$t('profile.section.school')" tint>
    <AppRow :label="$t('profile.field.method')">
      <span class="value">{{ $t('profile.school.methodValue') }}</span>
    </AppRow>

    <AppRow :label="$t('profile.field.session')">
      <span class="dot" :class="{ 'dot--off': offline }" aria-hidden="true"></span>
      <span class="value">{{ stateLabel }}</span>
    </AppRow>

    <AppRow :label="$t('profile.field.services')">
      <span class="value">{{ $t('profile.school.servicesValue') }}</span>
    </AppRow>

    <AppRow :label="$t('profile.field.reauth')" last>
      <button class="link" type="button" @click="emit('reauth')">{{ $t('profile.school.reauth') }}</button>
      <span class="hint">{{ $t('profile.school.reauthHint') }}</span>
    </AppRow>

    <p class="note">{{ $t('profile.school.note') }}</p>
  </AppSection>
</template>

<style scoped>
.dot {
  width: 7px;
  height: 7px;
  border-radius: var(--radius-pill);
  background: var(--success-fill);
}

.dot--off {
  background: var(--seal);
}

.value {
  font-size: var(--fs-body);
  color: var(--text);
}

.link {
  padding: 0;
  border: 0;
  background: none;
  font: inherit;
  font-size: var(--fs-body);
  color: var(--accent);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.link:hover {
  color: var(--accent-hover);
}

.hint {
  font-size: var(--fs-small);
  color: var(--text-faint);
}

.note {
  margin: var(--space-4) 0 0;
  max-width: 62ch;
  font-size: var(--fs-small);
  line-height: var(--lh-body);
  color: var(--text-muted);
}
</style>
