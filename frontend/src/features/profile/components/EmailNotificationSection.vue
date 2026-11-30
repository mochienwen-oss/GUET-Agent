<script setup lang="ts">
import { computed, onMounted, ref, useId } from 'vue'
import { useI18n } from 'vue-i18n'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import AppRow from '@/components/ui/AppRow.vue'
import AppSection from '@/components/ui/AppSection.vue'
import {
  emailPreferences, loadEmailSettings, mailModes, mailSources, mailTemplates, requestEmailCode,
  saveEmailSettings, verifyEmailCode, type EmailNotificationSettings, type EmailPreferences,
} from '@/features/profile/emailNotifications'

defineProps<{ no: string }>()
const emit = defineEmits<{ reauth: [] }>()
const { t } = useI18n()
const groupId = useId()
const settings = ref<EmailNotificationSettings>()
const draft = ref<EmailPreferences>()
const email = ref('')
const code = ref('')
const busy = ref<'load' | 'save' | 'request' | 'verify' | ''>('')
const error = ref('')
const feedback = ref('')

const emailText = computed(() => email.value.trim())
const hasChallenge = computed(() => !!emailText.value && settings.value?.pending_email === emailText.value)
const emailMatches = computed(() => !!emailText.value && settings.value?.verified_email === emailText.value)
const changed = computed(() => !!settings.value && JSON.stringify(draft.value) !== JSON.stringify(emailPreferences(settings.value)))

function applySettings(value: EmailNotificationSettings) {
  settings.value = value
  draft.value = emailPreferences(value)
  email.value = value.pending_email || value.verified_email || ''
}

async function load() {
  busy.value = 'load'
  error.value = ''
  try { applySettings(await loadEmailSettings()) }
  catch { error.value = t('profile.email.loadFailed') }
  finally { busy.value = '' }
}

async function requestCode() {
  if (busy.value || !settings.value || !emailText.value) return
  busy.value = 'request'
  error.value = feedback.value = ''
  try {
    const result = await requestEmailCode(emailText.value)
    settings.value.pending_email = result.pending_email
    email.value = result.pending_email
    code.value = ''
    feedback.value = t('profile.email.codeSent')
  } catch (cause) { error.value = (cause as Error).message || t('profile.email.requestFailed') }
  finally { busy.value = '' }
}

async function verify() {
  if (busy.value || !hasChallenge.value || !/^\d{6}$/.test(code.value)) return
  busy.value = 'verify'
  error.value = feedback.value = ''
  try {
    const previous = settings.value?.verified_email
    const result = await verifyEmailCode(code.value)
    settings.value = result
    email.value = result.verified_email || ''
    code.value = ''
    const replaced = previous && previous !== result.verified_email
    if (replaced && draft.value) draft.value.enabled = false
    feedback.value = t(replaced ? 'profile.email.addressChanged' : 'profile.email.verified')
  } catch (cause) { error.value = (cause as Error).message || t('profile.email.verifyFailed') }
  finally { busy.value = '' }
}

async function save() {
  const value = draft.value
  const previous = settings.value
  if (busy.value || !value || !previous || !changed.value) return
  error.value = feedback.value = ''
  if (value.enabled && !emailMatches.value) {
    error.value = t('profile.email.verifyRequired')
    return
  }
  if (value.enabled && value.mode === 'scheduled') {
    if (!value.send_time) {
      error.value = t('profile.email.timeRequired')
      return
    }
    if (!Object.values(value.scheduled_sources).some(Boolean)) {
      error.value = t('profile.email.sourceRequired')
      return
    }
  }
  busy.value = 'save'
  try {
    applySettings(await saveEmailSettings({ ...value, send_time: value.send_time || previous.send_time }))
    feedback.value = t('profile.email.saved')
  } catch (cause) { error.value = (cause as Error).message || t('profile.email.saveFailed') }
  finally { busy.value = '' }
}

onMounted(load)
</script>

<template>
  <AppSection id="sec-notifications" :no="no" :title="$t('profile.section.email')">
    <template v-if="settings && draft">
      <AppRow :label="$t('profile.email.status')">
        <div class="options" role="radiogroup" :aria-label="$t('profile.email.status')">
          <label v-for="enabled in [false, true]" :key="String(enabled)" class="choice">
            <input v-model="draft.enabled" type="radio" :name="`${groupId}-status`" :value="enabled" :disabled="!!busy" />
            {{ $t(enabled ? 'profile.email.on' : 'profile.email.off') }}
          </label>
        </div>
      </AppRow>
      <template v-if="draft.enabled">
        <AppRow :label="$t('profile.email.mode')">
          <div class="options" role="radiogroup" :aria-label="$t('profile.email.mode')">
            <label v-for="mode in mailModes" :key="mode" class="choice">
              <input v-model="draft.mode" type="radio" :name="`${groupId}-mode`" :value="mode" :disabled="!!busy" />
              {{ $t(`profile.email.modes.${mode}`) }}
            </label>
          </div>
        </AppRow>
        <template v-if="draft.mode === 'scheduled'">
          <AppRow :label="$t('profile.email.sendTime')">
            <AppInput v-model="draft.send_time" type="time" :label="$t('profile.email.timezone')" :disabled="!!busy" />
          </AppRow>
          <AppRow :label="$t('profile.email.sources')">
            <div class="options" role="group" :aria-label="$t('profile.email.sources')">
              <label v-for="source in mailSources" :key="source" class="choice">
                <input v-model="draft.scheduled_sources[source]" type="checkbox" :disabled="!!busy" />
                {{ $t(`profile.email.categories.${source}`) }}
              </label>
            </div>
          </AppRow>
        </template>
        <AppRow :label="$t('profile.email.recipient')">
          <div class="recipient">
            <form class="entry-form" @submit.prevent="requestCode">
              <AppInput v-model="email" type="email" autocomplete="email" :maxlength="254"
                :label="$t('profile.email.address')" :disabled="!!busy || !settings.mail_ready" />
              <span v-if="emailMatches" class="verified">{{ $t('profile.email.verified') }}</span>
              <AppButton v-else size="sm" type="submit" :loading="busy === 'request'"
                :disabled="!!busy || !settings.mail_ready || !emailText">
                {{ $t(hasChallenge ? 'profile.email.resendCode' : 'profile.email.sendCode') }}
              </AppButton>
            </form>
            <form v-if="hasChallenge && !emailMatches" class="entry-form" @submit.prevent="verify">
              <AppInput v-model="code" inputmode="numeric" autocomplete="one-time-code" :maxlength="6"
                :label="$t('profile.email.code')" :disabled="!!busy" />
              <AppButton size="sm" type="submit" :loading="busy === 'verify'" :disabled="!!busy || code.length !== 6">
                {{ $t('profile.email.verify') }}
              </AppButton>
            </form>
          </div>
        </AppRow>
        <AppRow :label="$t('profile.email.template')">
          <div class="templates" role="radiogroup" :aria-label="$t('profile.email.template')">
            <label v-for="template in mailTemplates" :key="template" class="choice">
              <input v-model="draft.template" type="radio" :name="`${groupId}-template`" :value="template" :disabled="!!busy" />
              <span>
                <span>{{ $t(`profile.email.templates.${template}`) }}</span>
                <small class="sample">{{ $t(`profile.email.samples.${template}`) }}</small>
              </span>
            </label>
          </div>
        </AppRow>
      </template>
      <div class="actions">
        <AppButton variant="primary" size="sm" :loading="busy === 'save'" :disabled="!!busy || !changed" @click="save">
          {{ $t('profile.email.save') }}
        </AppButton>
        <span v-if="!settings.mail_ready" class="hint">{{ $t('profile.email.unavailable') }}</span>
        <AppButton v-if="draft.enabled && settings.school_login_required" variant="link" size="sm" @click="emit('reauth')">
          {{ $t('profile.email.reauth') }}
        </AppButton>
        <span v-if="feedback" role="status" class="verified">{{ feedback }}</span>
        <span v-if="error" role="alert" class="error">{{ error }}</span>
      </div>
    </template>
    <p v-else-if="error" role="alert" class="hint">
      {{ error }}
      <AppButton size="sm" variant="link" @click="load">{{ $t('profile.memory.retry') }}</AppButton>
    </p>
    <p v-else role="status" class="hint">{{ $t('profile.email.loading') }}</p>
  </AppSection>
</template>

<style scoped>
.options, .entry-form, .actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-4);
  min-width: 0;
}

.templates, .recipient {
  display: grid;
  gap: var(--space-2);
  min-width: 0;
}

.recipient { width: min(100%, 440px); }
.entry-form > :first-child { flex: 1 1 180px; min-width: 0; }
.choice { display: flex; align-items: flex-start; gap: var(--space-2); padding-block: 4px; cursor: pointer; }
.choice input {
  appearance: none;
  display: grid;
  place-items: center;
  flex: 0 0 16px;
  width: 16px;
  height: 16px;
  margin: 2px 0 0;
  border: 1px solid var(--text-muted);
  border-radius: 50%;
  background: var(--surface);
  cursor: inherit;
}

.choice input::after {
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--success-fill);
  transform: scale(0);
  transition: transform var(--fast) var(--ease);
}

.choice input:checked::after { transform: scale(1); }
.choice input:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
.choice input:disabled { opacity: .55; cursor: default; }
.sample { display: block; margin-top: 2px; }
.hint, .sample, .verified, .error { font-size: var(--fs-small); line-height: var(--lh-body); }
.hint, .sample { color: var(--text-muted); }
.verified { color: var(--success); }
.error { color: var(--danger); }
.actions { margin-top: var(--space-3); }

@media (forced-colors: active) {
  .choice input { appearance: auto; display: inline-block; }
  .choice input::after { display: none; }
}
@media (prefers-reduced-motion: reduce) {
  .choice input::after { transition: none; }
}
</style>
