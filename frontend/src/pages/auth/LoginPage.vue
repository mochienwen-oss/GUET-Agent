<template>
  <AuthLayout>
    <section class="card" aria-labelledby="login-title">
      <span class="card__rule" aria-hidden="true" />

      <header class="card__head">
        <div class="card__mobile-brand">
          <BrandLogo :size="24" />
          <span>{{ $t('common.app.org') }}</span>
        </div>
        <h1 id="login-title" class="card__title">{{ $t('auth.title') }}</h1>
        <p class="card__sub">{{ $t('auth.subtitle.' + mode) }}</p>
      </header>

      <AppTabs
        class="card__tabs"
        :model-value="mode"
        :items="tabs"
        :aria-label="$t('auth.title')"
        @update:model-value="changeMode"
      />

      <form class="form" novalidate @submit.prevent="submit">
        <AppField :label="usernameLabel" html-for="login-username">
          <AppInput
            id="login-username"
            v-model="username"
            icon="user"
            :placeholder="$t('auth.placeholder.username')"
            :autocomplete="mode === 'school' ? 'username' : 'off'"
            :disabled="loading"
          />
        </AppField>

        <AppField :label="$t('auth.field.password')" html-for="login-password">
          <AppInput
            id="login-password"
            v-model="password"
            :type="showPassword ? 'text' : 'password'"
            :placeholder="$t('auth.placeholder.password')"
            autocomplete="current-password"
            :disabled="loading"
          >
            <template #suffix>
              <button
                type="button"
                class="reveal"
                :aria-label="showPassword ? $t('auth.password.hide') : $t('auth.password.show')"
                :aria-pressed="showPassword"
                @click="showPassword = !showPassword"
              >
                <Icon :name="showPassword ? 'eyeOff' : 'eye'" :size="16" />
              </button>
            </template>
          </AppInput>
        </AppField>

        <AppField
          v-if="showCaptcha"
          :label="$t('auth.field.captcha')"
          :hint="$t('auth.captcha.alt')"
          html-for="login-captcha"
        >
          <div class="pair">
            <AppInput
              id="login-captcha"
              v-model="captcha"
              :placeholder="$t('auth.placeholder.captcha')"
              autocomplete="off"
              :maxlength="8"
              :disabled="loading"
            />
            <button
              type="button"
              class="captcha"
              :title="$t('auth.captcha.refresh')"
              :aria-label="$t('auth.captcha.refresh')"
              @click="refreshChallenge"
            >
              <img v-if="challenge?.captcha_image" :src="challenge.captcha_image" :alt="$t('auth.captcha.alt')" />
              <Icon v-else name="refresh" :size="16" />
            </button>
          </div>
        </AppField>

        <AppField
          v-if="reauth"
          :label="$t('auth.field.code')"
          :hint="reauthNotice || $t('auth.code.channel', { channel: reauth.channel })"
          html-for="login-code"
        >
          <div class="pair">
            <AppInput
              id="login-code"
              v-model="reauthCode"
              inputmode="numeric"
              autocomplete="one-time-code"
              :maxlength="8"
              :placeholder="$t('auth.placeholder.captcha')"
              :disabled="loading"
            />
            <AppButton
              v-if="reauth.can_send_code"
              type="button"
              size="sm"
              :disabled="loading || sendCountdown > 0"
              @click="sendReauthCode"
            >
              {{ sendCountdown > 0 ? $t('auth.code.resendIn', { s: sendCountdown }) : $t('auth.code.send') }}
            </AppButton>
          </div>
        </AppField>

        <p v-if="error" class="form__error" role="alert">{{ error }}</p>

        <AppButton class="form__submit" type="submit" variant="primary" size="lg" block :loading="loading">
          {{ loading ? $t('auth.submit.busy') : $t('auth.submit.idle') }}
        </AppButton>

        <AppButton v-if="isDev" type="button" variant="ghost" block @click="enterPreview">
          {{ $t('auth.preview.action') }}
        </AppButton>
      </form>
    </section>
  </AuthLayout>
</template>

<script setup lang="ts">
// LoginPage —— 学校统一身份认证 / 管理员 / 动态码重认证三态合一登录表单。
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { useAuthStore, type SchoolReauth } from '@/stores/auth'
import { CHALLENGE_EXPIRED } from '@/features/auth/errors'
import { useCampusStore } from '@/features/campus/store'
import { enableDevMock } from '@/mock/devMock'
import AuthLayout from '@/layouts/AuthLayout.vue'
import BrandLogo from '@/components/common/BrandLogo.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppField from '@/components/ui/AppField.vue'
import AppInput from '@/components/ui/AppInput.vue'
import AppTabs from '@/components/ui/AppTabs.vue'
import Icon from '@/components/common/Icon.vue'

const router = useRouter()
const auth = useAuthStore()
const campus = useCampusStore()
const { t } = useI18n()
const isDev = import.meta.env.DEV

const mode = ref<'school' | 'admin'>('school')
const credentials = reactive({
  school: { username: '', password: '' },
  admin: { username: '', password: '' },
})
const username = computed({
  get: () => credentials[mode.value].username,
  set: (value) => { credentials[mode.value].username = value },
})
const password = computed({
  get: () => credentials[mode.value].password,
  set: (value) => { credentials[mode.value].password = value },
})
const showPassword = ref(false)
const captcha = ref('')
const challenge = ref<{ challenge_id: string; captcha_required: boolean; captcha_image: string | null } | null>(null)
const reauth = ref<SchoolReauth | null>(null)
const reauthCode = ref('')
const reauthNotice = ref('')
const error = ref('')
const loading = ref(false)

const tabs = computed(() => [
  { key: 'school', label: t('auth.tab.school') },
  { key: 'admin', label: t('auth.tab.admin') },
])
const usernameLabel = computed(() => (mode.value === 'school' ? t('auth.field.username') : t('auth.field.usernameAdmin')))
// 图形验证码只在「后端要求且尚未进入动态码态」时出现，避免两套验证码同时占屏。
const showCaptcha = computed(() => !reauth.value && !!challenge.value?.captcha_required)

watch(username, () => resetChallengeState())

function resetChallengeState() {
  challenge.value = null
  captcha.value = ''
  reauth.value = null
  reauthCode.value = ''
  reauthNotice.value = ''
}

// 发码限频：学校接口按次触发短信，前端 60 秒内只放行一次。
const SEND_INTERVAL = 60
const sendCountdown = ref(0)
let sendTimer: ReturnType<typeof setInterval> | undefined

function startSendCountdown() {
  sendCountdown.value = SEND_INTERVAL
  if (sendTimer) return
  sendTimer = setInterval(() => {
    sendCountdown.value = Math.max(0, sendCountdown.value - 1)
    if (sendCountdown.value === 0 && sendTimer) {
      clearInterval(sendTimer)
      sendTimer = undefined
    }
  }, 1000)
}
onBeforeUnmount(() => {
  if (sendTimer) {
    clearInterval(sendTimer)
    sendTimer = undefined
  }
})

onMounted(async () => {
  if (auth.isLoggedIn) return
  const saved = localStorage.getItem('sai_school_user')
  if (!saved) return
  credentials.school.username = saved
  loading.value = true
  const resumed = await auth.resumeSchool(saved)
  loading.value = false
  if (resumed) await router.replace('/')
})

function changeMode(value: string) {
  if (loading.value) return
  mode.value = value === 'admin' ? 'admin' : 'school'
  resetChallengeState()
  error.value = ''
  showPassword.value = false
}

async function sendReauthCode() {
  if (!reauth.value || loading.value || sendCountdown.value > 0) return
  loading.value = true
  error.value = ''
  reauthNotice.value = ''
  try {
    await auth.sendSchoolReauthCode(username.value.trim(), reauth.value.challenge_id)
    reauthNotice.value = t('auth.code.sent')
    startSendCountdown()
  } catch (e: unknown) {
    error.value = e instanceof Error && e.message ? e.message : t('auth.code.sendFailed')
  } finally {
    loading.value = false
  }
}

async function refreshChallenge() {
  if (!username.value.trim() || loading.value) return
  loading.value = true
  error.value = ''
  captcha.value = ''
  try {
    challenge.value = await auth.schoolChallenge(username.value.trim())
  } catch (e: unknown) {
    challenge.value = null
    error.value = e instanceof Error && e.message ? e.message : t('common.state.error')
  } finally {
    loading.value = false
  }
}

async function submit() {
  error.value = ''
  loading.value = true
  try {
    // 先试后端留存的学校票据：命中就不必再走密码 + 二次验证。
    if (mode.value === 'school' && username.value.trim() && !reauth.value) {
      if (await auth.resumeSchool(username.value.trim())) {
        password.value = ''
        captcha.value = ''
        challenge.value = null
        void campus.syncTable()
        router.push('/')
        return
      }
    }
    if (!username.value.trim() || !password.value) throw new Error(t('auth.error.missingCredentials'))

    if (mode.value === 'admin') {
      await auth.login(username.value, password.value)
    } else {
      if (!challenge.value && !reauth.value) {
        challenge.value = await auth.schoolChallenge(username.value.trim())
        // 后端要求图形验证码时先落到表单，等用户填完再提交一次。
        if (challenge.value.captcha_required) return
      }
      if (reauth.value && !reauthCode.value.trim()) throw new Error(t('auth.error.missingCode'))
      if (!reauth.value && challenge.value?.captcha_required && !captcha.value.trim()) {
        throw new Error(t('auth.error.missingCaptcha'))
      }
      const challengeId = reauth.value?.challenge_id || challenge.value?.challenge_id
      if (!challengeId) throw new Error(t('auth.error.expiredChallenge'))
      const next = await auth.schoolLogin(
        username.value.trim(),
        password.value,
        challengeId,
        captcha.value.trim(),
        reauthCode.value.trim(),
      )
      if (next) {
        reauth.value = next
        reauthCode.value = ''
        return
      }
    }

    resetChallengeState()
    password.value = ''
    // 登录成功 → 自动同步一次课表：学校会话刚建立，服务端可直接代发请求。
    // 放后台跑，不阻塞跳转；失败只在课表卡片上留提示。
    void campus.syncTable()
    router.push('/')
  } catch (e: unknown) {
    error.value = e instanceof Error && e.message ? e.message : t('common.state.error')
    // 同主页登录弹窗：动态码/图形验证码填错不重置表单（challenge 仍有效），
    // 只有学校明确说挑战本身失效时才推倒重来。
    if (!reauth.value || CHALLENGE_EXPIRED.test(error.value)) {
      resetChallengeState()
      password.value = ''
    }
  } finally {
    loading.value = false
  }
}

function enterPreview() {
  enableDevMock()
  auth.setAuth('preview', { id: 0, username: 'preview', name: t('auth.preview.user'), role: 'admin' })
  void campus.loadCourseTable()
  router.push('/')
}
</script>

<style scoped>
.card {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: var(--space-6);
  width: 100%;
  max-width: 430px;
  padding: var(--space-8);
  overflow: hidden;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-md);
}
.card__rule {
  position: absolute; inset: 0 0 auto 0; height: 2px;
  background: var(--brand-navy);
}
.card__head { display: flex; flex-direction: column; gap: var(--space-2); }
.card__mobile-brand {
  display: none;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-1);
  font-size: var(--fs-footnote);
  font-weight: 500;
  color: var(--text-muted);
}
.card__title {
  margin: 0; font-size: var(--fs-heading); font-weight: 600;
  line-height: var(--lh-tight); color: var(--text);
}
@media (max-width: 980px) {
  .card__mobile-brand { display: inline-flex; }
}
@media (max-width: 600px) {
  .card { padding: var(--space-6) var(--space-5); gap: var(--space-5); }
}
.card__sub { margin: 0; font-size: var(--fs-small); line-height: var(--lh-body); color: var(--text-muted); }
.form { display: flex; flex-direction: column; gap: var(--space-4); }
.form__error {
  margin: 0; padding: var(--space-3);
  background: var(--seal-soft);
  border: 1px solid color-mix(in srgb, var(--seal) 32%, transparent);
  border-radius: var(--radius-md);
  font-size: var(--fs-small); line-height: 1.5; color: var(--seal);
}
.form__submit { margin-top: var(--space-2); }
.reveal {
  display: inline-flex; align-items: center; justify-content: center;
  width: 28px; height: 28px; padding: 0; border: 0; border-radius: var(--radius-chip);
  background: transparent; color: var(--text-faint); cursor: pointer;
}
.reveal:hover { color: var(--text); background: var(--surface-2); }
.pair { display: flex; align-items: center; gap: var(--space-2); }
.pair > :first-child { flex: 1; min-width: 0; }
.captcha {
  flex-shrink: 0; display: inline-flex; align-items: center; justify-content: center;
  width: 112px; height: 40px; padding: 0; overflow: hidden;
  border: 1px solid var(--border-strong); border-radius: var(--radius-md);
  background: var(--surface-2); color: var(--text-faint); cursor: pointer;
}
.captcha img { width: 100%; height: 100%; object-fit: cover; }
</style>
