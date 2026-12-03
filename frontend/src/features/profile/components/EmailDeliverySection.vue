<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import AppButton from '@/components/ui/AppButton.vue'
import AppRow from '@/components/ui/AppRow.vue'
import AppSection from '@/components/ui/AppSection.vue'
import {
  loadEmailDeliveries, mailSources, sendEmailNow, type EmailNotificationSettings, type ManualMailResult,
  type MailDelivery, type MailSource,
} from '@/features/profile/emailNotifications'

const props = defineProps<{ no: string; settings?: EmailNotificationSettings }>()
const emit = defineEmits<{ 'verify-address': []; reauth: [] }>()
const { t, locale } = useI18n()
const selected = ref<MailSource[]>([...mailSources])
const deliveries = ref<MailDelivery[]>()
const result = ref<ManualMailResult>()
const sending = ref(false)
const refreshing = ref(false)
const sendError = ref('')
const historyError = ref('')
const canSend = computed(() => !!props.settings?.verified_email && props.settings.mail_ready && selected.value.length > 0)
const needsLogin = computed(() => mailSources.filter(source => result.value?.sources[source] === 'needs_login'))
const failed = computed(() => mailSources.filter(source => result.value?.sources[source] === 'failed'))
const noContent = computed(() => result.value && !result.value.id && Object.values(result.value.sources).includes('ok'))
const queued = computed(() => {
  if (!result.value?.id) return false
  const item = deliveries.value?.find(({ id }) => id === result.value?.id)
  return !item || isActiveDelivery(item)
})
const timeFormat = computed(() => new Intl.DateTimeFormat(locale.value, { dateStyle: 'medium', timeStyle: 'short' }))

let historyRequest: Promise<void> | undefined
let awaitingRefresh = false
let pollTimer: number

function isActiveDelivery({ status }: MailDelivery) {
  return status === 'pending' || status === 'sending' || status === 'retry'
}

function categoryNames(sources: readonly MailSource[]) {
  return sources.map(source => t(`profile.email.categories.${source}`)).join(locale.value === 'zh-CN' ? '、' : ', ')
}

function refreshHistory() {
  if (historyRequest) return historyRequest
  refreshing.value = true
  historyRequest = loadEmailDeliveries()
    .then((items) => {
      deliveries.value = items
      awaitingRefresh = false
      historyError.value = ''
    })
    .catch(() => { historyError.value = t('profile.emailDelivery.historyFailed') })
    .finally(() => {
      refreshing.value = false
      historyRequest = undefined
    })
  return historyRequest
}

async function sendNow() {
  if (!canSend.value || sending.value) return
  sending.value = true
  result.value = undefined
  sendError.value = ''
  try {
    result.value = await sendEmailNow(selected.value)
    if (result.value.id) {
      await historyRequest
      awaitingRefresh = true
      await refreshHistory()
    }
  } catch (cause) {
    const message = (cause as Error).message
    if (message === t('common.error.timeout') || message === t('common.error.network')) {
      sendError.value = t('profile.emailDelivery.submitUnknown')
    } else {
      sendError.value = message || t('profile.emailDelivery.sendFailed')
    }
  } finally {
    sending.value = false
  }
}

onMounted(() => {
  void refreshHistory()
  pollTimer = window.setInterval(() => {
    const active = deliveries.value?.some(isActiveDelivery)
    if (document.visibilityState !== 'hidden' && (awaitingRefresh || active)) void refreshHistory()
  }, 5000)
})
onUnmounted(() => window.clearInterval(pollTimer))
</script>

<template>
  <AppSection id="sec-email-delivery" :no="no" :title="$t('profile.section.emailDelivery')">
    <AppRow :label="$t('profile.email.recipient')">
      <span v-if="settings?.verified_email" class="address">{{ settings.verified_email }}</span>
      <AppButton v-else-if="settings?.mail_ready" size="sm" variant="link" @click="emit('verify-address')">
        {{ $t('profile.emailDelivery.verifyAddress') }}
      </AppButton>
      <span v-if="settings && !settings.mail_ready" class="muted">{{ $t('profile.email.unavailable') }}</span>
      <span v-if="!settings" class="muted">{{ $t('profile.emailDelivery.recipientUnavailable') }}</span>
    </AppRow>
    <AppRow :label="$t('profile.email.sources')">
      <form class="send-form" @submit.prevent="sendNow">
        <div class="options" role="group" :aria-label="$t('profile.email.sources')">
          <label v-for="source in mailSources" :key="source" class="choice">
            <input v-model="selected" type="checkbox" :value="source" :disabled="sending" />
            {{ $t(`profile.email.categories.${source}`) }}
          </label>
        </div>
        <AppButton type="submit" size="sm" variant="primary" :loading="sending" :disabled="!canSend">
          {{ $t('profile.emailDelivery.send') }}
        </AppButton>
      </form>
      <div v-if="queued || noContent || failed.length || needsLogin.length" class="feedback" role="status">
        <p v-if="queued">{{ $t('profile.emailDelivery.queued') }}</p>
        <p v-else-if="noContent">{{ $t('profile.emailDelivery.noContent') }}</p>
        <p v-if="failed.length" class="error">{{ $t('profile.emailDelivery.sourceFailed', { sources: categoryNames(failed) }) }}</p>
        <div v-if="needsLogin.length" class="sign-in">
          <p>{{ $t('profile.emailDelivery.sourceNeedsLogin', { sources: categoryNames(needsLogin) }) }}</p>
          <AppButton size="sm" variant="link" @click="emit('reauth')">{{ $t('profile.school.reauth') }}</AppButton>
        </div>
      </div>
      <p v-if="sendError" class="error" role="alert">{{ sendError }}</p>
    </AppRow>
    <AppRow :label="$t('profile.emailDelivery.history')" last>
      <div class="history">
        <div class="history-toolbar">
          <p v-if="historyError" role="alert" class="error">{{ historyError }}</p>
          <p v-else-if="!deliveries" role="status" class="muted">{{ $t('profile.emailDelivery.historyLoading') }}</p>
          <p v-else-if="!deliveries.length" class="muted">{{ $t('profile.emailDelivery.empty') }}</p>
          <AppButton size="sm" variant="secondary" :disabled="refreshing" @click="refreshHistory">
            {{ $t('profile.emailDelivery.refresh') }}
          </AppButton>
        </div>
        <ul v-if="deliveries?.length" class="deliveries" :aria-label="$t('profile.emailDelivery.history')">
          <li v-for="delivery in deliveries" :key="delivery.id" class="delivery">
            <div class="delivery-detail">
              <span class="delivery-status" :data-status="delivery.status">{{ $t(`profile.emailDelivery.statuses.${delivery.status}`) }}</span>
              <span class="muted">{{ $t(`profile.emailDelivery.triggers.${delivery.trigger}`) }}<template v-if="delivery.sources.length"> · {{ categoryNames(delivery.sources) }}</template></span>
            </div>
            <time :datetime="delivery.updated_at" class="muted tabular">{{ timeFormat.format(new Date(delivery.updated_at)) }}</time>
          </li>
        </ul>
      </div>
    </AppRow>
  </AppSection>
</template>

<style scoped src="./email-choice.css"></style>

<style scoped>
.address { font-weight: 500; overflow-wrap: anywhere; }
.send-form, .sign-in, .history-toolbar, .delivery {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-4);
}
.send-form, .feedback, .history { width: 100%; }
.feedback p, .history-toolbar p, p.error { margin: 0; }
.muted, .feedback, .error { font-size: var(--fs-small); line-height: var(--lh-body); }
.muted { color: var(--text-muted); }
.error, .delivery-status[data-status='failed'] { color: var(--danger); }
.delivery-status[data-status='sent'] { color: var(--success); }
.delivery-status[data-status='unknown'] { color: var(--warn); }
.deliveries { margin: var(--space-3) 0 0; padding: 0; list-style: none; }
.delivery { justify-content: space-between; align-items: baseline; padding: var(--space-2) 0; border-top: 1px solid var(--border); }
.delivery-detail { display: grid; gap: var(--space-1); }
.delivery-status { font-weight: 500; }
</style>
