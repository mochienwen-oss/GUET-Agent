<template>
  <AppDialog
    :model-value="modelValue"
    :title="$t('portal.mfa.title')"
    width="480px"
    @update:model-value="onUpdate"
  >
    <div class="mfa">
      <p class="mfa__intro">
        <Icon name="shield" :size="15" />
        <span>{{ $t('portal.mfa.intro') }}</span>
      </p>

      <p v-if="info?.required" class="mfa__channel">{{ channelText }}</p>

      <div ref="codeBox" class="mfa__code">
        <AppField :label="$t('portal.mfa.code')" :error="error || undefined" :html-for="fieldId">
          <AppInput
            :id="fieldId"
            v-model="code"
            autocomplete="one-time-code"
            :maxlength="8"
            :placeholder="$t('portal.mfa.codePlaceholder')"
            :invalid="!!error"
            :disabled="sending || submitting"
            @enter="submit"
          />
        </AppField>
      </div>

      <p class="mfa__note">{{ $t('portal.mfa.note') }}</p>
    </div>

    <template #footer>
      <AppButton variant="ghost" @click="close">{{ $t('portal.mfa.cancel') }}</AppButton>
      <AppButton
        variant="secondary"
        :loading="sending"
        :disabled="countdown > 0 || submitting"
        @click="send"
      >
        {{ countdown > 0 ? $t('portal.mfa.resendIn', { s: countdown }) : $t('portal.mfa.resend') }}
      </AppButton>
      <AppButton variant="primary" :loading="submitting" :disabled="sending" @click="submit">
        {{ $t('portal.mfa.submit') }}
      </AppButton>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
// PortalMfaDialog —— 教学平台的一次性二次认证（短信动态码 + 信任本设备）。
//
// ★ 只在「后端说教学平台要求二次认证」时出现，是唯一一个需要用户动手的环节；
//   通过后学校会记住本设备，之后的公告与待办读取和空教室查询一样静默。
// ★ 验证码只提交给后端，不写 localStorage / sessionStorage，也不进日志。
// ★ 重发按钮自带 60s 倒计时：学校侧对同一账号的短信有频率限制，狂点只会失败。
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppDialog from '@/components/ui/AppDialog.vue'
import AppField from '@/components/ui/AppField.vue'
import AppInput from '@/components/ui/AppInput.vue'
import { usePortalStore } from '@/features/portal/store'
import type { PortalMfaStart } from '@/features/portal/api'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; verified: [] }>()

const { t } = useI18n()
const portal = usePortalStore()

const fieldId = 'portal-mfa-code'
/** 发码期间输入框是 disabled 的，所以焦点要等发码结束再给（AppDialog 只能管到打开那一刻）。 */
const codeBox = ref<HTMLElement | null>(null)
const code = ref('')
const info = ref<PortalMfaStart | null>(null)
const error = ref('')
const sending = ref(false)
const submitting = ref(false)
const countdown = ref(0)
let timer: ReturnType<typeof setInterval> | null = null

const channelText = computed(() => {
  const account = info.value?.account
  if (!account) return t('portal.mfa.channelUnknown')
  return t('portal.mfa.channel', { account, channel: info.value?.channel || t('portal.mfa.channelFallback') })
})

function stopTimer() {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

function startTimer() {
  stopTimer()
  countdown.value = 60
  timer = setInterval(() => {
    countdown.value -= 1
    if (countdown.value <= 0) stopTimer()
  }, 1000)
}

function onUpdate(value: boolean) {
  emit('update:modelValue', value)
}

function close() {
  emit('update:modelValue', false)
}

/** 发码：走到这里说明后端已经确认「学校要求二次认证」。 */
async function send() {
  if (sending.value || submitting.value || countdown.value > 0) return
  sending.value = true
  error.value = ''
  let ready = false
  try {
    const result = await portal.startMfa()
    info.value = result
    if (!result.required) {
      // 学校已经信任本设备（可能刚在别处验证过）：不必再麻烦用户。
      emit('verified')
      close()
      return
    }
    startTimer()
    ready = true
  } catch (err) {
    error.value = (err as Error)?.message || t('portal.mfa.failed')
  } finally {
    sending.value = false
  }
  if (!ready) return
  // 发码期间输入框是 disabled 的，必须等 disabled 解除之后再抢焦点。
  await nextTick()
  codeBox.value?.querySelector<HTMLInputElement>('input')?.focus()
}

async function submit() {
  if (submitting.value || sending.value) return
  const value = code.value.trim()
  if (!/^\d{4,8}$/.test(value)) {
    error.value = t('portal.mfa.invalid')
    return
  }
  submitting.value = true
  error.value = ''
  try {
    await portal.verifyMfa(value)
    code.value = ''
    emit('verified')
    close()
  } catch (err) {
    error.value = (err as Error)?.message || t('portal.mfa.failed')
  } finally {
    submitting.value = false
  }
}

// 打开就发码（用户点「完成认证」时已经明确表示要验证）；关闭清掉一切残留。
watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      code.value = ''
      error.value = ''
      info.value = null
      countdown.value = 0
      stopTimer()
      void send()
    } else {
      stopTimer()
      countdown.value = 0
    }
  },
)

onBeforeUnmount(stopTimer)
</script>

<style scoped>
.mfa {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.mfa__intro {
  display: flex;
  gap: var(--space-2);
  margin: 0;
  font-size: var(--fs-small);
  line-height: 1.65;
  color: var(--text-muted);
}
.mfa__intro :deep(svg) {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--accent);
}

/* 渠道提示是「已发生的事实」，用信息色底，不要用警告色——这步不是错误。 */
.mfa__channel {
  margin: 0;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--tint-blue);
  font-size: var(--fs-footnote);
  line-height: 1.6;
  color: var(--text-muted);
}

.mfa__note {
  margin: 0;
  font-size: var(--fs-footnote);
  line-height: 1.6;
  color: var(--text-faint);
}
</style>
