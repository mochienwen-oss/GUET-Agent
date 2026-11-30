<template>
  <!-- 重新认证的居中弹窗登录卡：不跳登录页，只保留品牌图标与登录输入。
       流程与登录页一致：先试后端留存的学校票据，失败走密码 + 图形验证码 + 二次验证。 -->
  <div class="slm-overlay" @click.self="emit('close')">
    <div ref="cardEl" class="slm-card" role="dialog" aria-modal="true" :aria-label="$t('auth.modal.aria')" tabindex="-1" @keydown.tab="trapFocus">
      <button class="slm-close" type="button" :aria-label="$t('auth.modal.close')" @click="emit('close')"><Icon name="close" :size="17" /></button>

      <div class="slm-brand">
        <BrandLogo :size="30" />
        <div class="slm-brand-text">
          <strong>SAI</strong>
          <span>{{ $t('auth.modal.brand') }}</span>
        </div>
      </div>

      <form autocomplete="off" @submit.prevent="submit">
        <label class="slm-control floating-field">
          <input
            id="slm-username"
            ref="usernameEl"
            v-model="username"
            class="slm-field floating-field__control"
            :disabled="!!reauth"
            placeholder=" "
            autocomplete="off"
          />
          <span class="floating-field__label">{{ $t('auth.field.username') }}</span>
        </label>

        <div class="slm-password slm-control floating-field">
          <input
            id="slm-password"
            v-model="password"
            class="slm-field floating-field__control"
            :disabled="!!reauth"
            :type="showPassword ? 'text' : 'password'"
            placeholder=" "
            autocomplete="off"
          />
          <label class="floating-field__label" for="slm-password">{{ $t('auth.field.password') }}</label>
          <button type="button" class="slm-eye" :aria-label="showPassword ? $t('auth.password.hide') : $t('auth.password.show')" :title="showPassword ? $t('auth.password.hide') : $t('auth.password.show')" @click="showPassword = !showPassword">
            <Icon :name="showPassword ? 'eyeOff' : 'eye'" :size="17" />
          </button>
        </div>

        <template v-if="!reauth && challenge?.captcha_required">
          <div class="slm-captcha">
            <label class="slm-control floating-field">
              <input id="slm-captcha" v-model="captcha" class="slm-field floating-field__control" autocomplete="off" placeholder=" " />
              <span class="floating-field__label">{{ $t('auth.field.captcha') }}</span>
            </label>
            <button type="button" class="slm-captcha-img" :title="$t('auth.captcha.refresh')" @click="refreshChallenge">
              <img v-if="challenge.captcha_image" :src="challenge.captcha_image" :alt="$t('auth.captcha.alt')" />
            </button>
          </div>
        </template>

        <template v-if="reauth">
          <p id="slm-code-channel" class="slm-channel">{{ $t('auth.code.channel', { channel: reauth.channel }) }}</p>
          <div class="slm-captcha">
            <label class="slm-control floating-field">
              <input id="slm-reauth-code" v-model="reauthCode" class="slm-field floating-field__control" inputmode="numeric"
                autocomplete="one-time-code" aria-describedby="slm-code-channel" placeholder=" " />
              <span class="floating-field__label">{{ $t('auth.field.code') }}</span>
            </label>
            <button v-if="reauth.can_send_code" type="button" class="slm-send" :disabled="loading || sendCountdown > 0" @click="sendReauthCode">
              {{ sendCountdown > 0 ? $t('auth.code.resendIn', { s: sendCountdown }) : $t('auth.code.send') }}
            </button>
          </div>
          <button type="button" class="slm-reset" :disabled="loading" @click="resetSchoolLogin">{{ $t('auth.modal.back') }}</button>
        </template>

        <p v-if="reauthNotice" class="slm-notice" role="status">{{ reauthNotice }}</p>
        <p v-else-if="resumeNotice" class="slm-notice" role="status">{{ resumeNotice }}</p>
        <p v-if="error" class="slm-error" role="alert"><Icon name="alert" :size="13" /> {{ error }}</p>

        <button class="slm-submit" type="submit" :disabled="loading">{{ loading ? $t('auth.submit.busy') : $t('auth.submit.idle') }}</button>
      </form>

      <p class="slm-foot">{{ $t('auth.modal.foot') }}</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useAuthStore, type SchoolReauth } from '@/stores/auth'
import { CHALLENGE_EXPIRED } from '@/features/auth/errors'
import BrandLogo from '@/components/common/BrandLogo.vue'
import Icon from '@/components/common/Icon.vue'
import { useI18n } from 'vue-i18n'

const emit = defineEmits<{ (e: 'close'): void; (e: 'success'): void }>()
const { t } = useI18n()
const auth = useAuthStore()

const username = ref(auth.user?.username || localStorage.getItem('sai_school_user') || '')
const password = ref('')
const showPassword = ref(false)
const captcha = ref('')
const challenge = ref<{ challenge_id: string; captcha_required: boolean; captcha_image: string | null } | null>(null)
const reauth = ref<SchoolReauth | null>(null)
const reauthCode = ref('')
const reauthNotice = ref('')
const resumeNotice = ref('')
const error = ref('')
const loading = ref(false)
const usernameEl = ref<HTMLInputElement>()
const cardEl = ref<HTMLElement>()

// 发码限频：学校接口按次触发短信，前端 60 秒内只放行一次
const SEND_INTERVAL = 60
const sendCountdown = ref(0)
let sendTimer: ReturnType<typeof setInterval> | undefined

function startSendCountdown() {
  sendCountdown.value = SEND_INTERVAL
  if (sendTimer) return
  sendTimer = setInterval(() => {
    sendCountdown.value = Math.max(0, sendCountdown.value - 1)
    if (sendCountdown.value === 0 && sendTimer) { clearInterval(sendTimer); sendTimer = undefined }
  }, 1000)
}

// 学号变了就作废在途的验证码/二次验证，与登录页行为一致
watch(username, () => {
  challenge.value = null; captcha.value = ''; reauth.value = null
  reauthCode.value = ''; reauthNotice.value = ''
})

// 学校会话过期多半只是后端内存里的票据丢了，落盘的 .enc 还能免密换一次票：
// 打开弹窗就先静默试一次，成功直接把人送回应用，不用再输密码。
async function autoResume() {
  const saved = username.value.trim()
  if (!saved || loading.value) return
  loading.value = true; error.value = ''; resumeNotice.value = t('auth.modal.resuming')
  let ok = false
  try { ok = await auth.resumeSchool(saved) } finally { loading.value = false }
  if (ok) { resumeNotice.value = ''; finish(); return }
  resumeNotice.value = t('auth.modal.resumeFailed')
  await nextTick()
  usernameEl.value?.select()
}

onMounted(async () => {
  await nextTick()
  usernameEl.value?.focus()
  if (username.value) usernameEl.value?.select()
  void autoResume()
})
onBeforeUnmount(() => {
  if (sendTimer) { clearInterval(sendTimer); sendTimer = undefined }
})

function resetSchoolLogin() {
  challenge.value = null; captcha.value = ''; reauth.value = null
  reauthCode.value = ''; reauthNotice.value = ''; password.value = ''; error.value = ''
}

async function sendReauthCode() {
  if (!reauth.value || loading.value || sendCountdown.value > 0) return
  loading.value = true; error.value = ''; reauthNotice.value = ''
  try {
    await auth.sendSchoolReauthCode(username.value.trim(), reauth.value.challenge_id)
    reauthNotice.value = t('auth.code.sent')
    startSendCountdown()
  } catch (e: any) {
    error.value = e.message || t('auth.code.sendFailed')
  } finally {
    loading.value = false
  }
}

async function refreshChallenge() {
  if (!username.value.trim() || loading.value) return
  loading.value = true; error.value = ''; captcha.value = ''
  try {
    challenge.value = await auth.schoolChallenge(username.value.trim())
  } catch (e: any) {
    challenge.value = null
    error.value = e.message || t('auth.modal.captchaFailed')
  } finally {
    loading.value = false
  }
}

function finish() {
  password.value = ''; captcha.value = ''; challenge.value = null
  reauth.value = null; reauthCode.value = ''; reauthNotice.value = ''
  emit('success')
}

async function submit() {
  error.value = ''
  loading.value = true
  try {
    // 学校会话过期多半只是票据失效，先静默试一次恢复，命中就不必再走密码。
    if (username.value.trim() && !reauth.value && await auth.resumeSchool(username.value.trim())) {
      finish()
      return
    }
    if (!username.value.trim() || !password.value) throw new Error(t('auth.error.missingCredentials'))
    if (!challenge.value && !reauth.value) {
      challenge.value = await auth.schoolChallenge(username.value.trim())
      if (challenge.value.captcha_required) return // 等用户填图形验证码后再提交
    }
    if (reauth.value && !reauthCode.value.trim()) { error.value = t('auth.error.missingCode'); return }
    if (!reauth.value && challenge.value?.captcha_required && !captcha.value.trim()) throw new Error(t('auth.error.missingCaptcha'))
    const challengeId = reauth.value?.challenge_id || challenge.value?.challenge_id
    if (!challengeId) throw new Error(t('auth.error.expiredChallenge'))
    const next = await auth.schoolLogin(username.value.trim(), password.value, challengeId, captcha.value.trim(), reauthCode.value.trim())
    if (next) { reauth.value = next; reauthCode.value = ''; return }
    finish()
  } catch (e: any) {
    error.value = e.message || t('auth.modal.failed')
    // ★ 只在学校说「challenge 本身失效」时才把表单推倒重来。
    //   动态码填错、图形验证码看错这类错误，学校侧的 challenge 还在有效期内：
    //   以前一律清空，等于逼用户重输密码、重新过图形验证码、重新发一次短信码，
    //   用户会觉得「登录了但没成功」。原地改了再提交就行。
    if (!reauth.value || CHALLENGE_EXPIRED.test(error.value)) {
      challenge.value = null; captcha.value = ''; reauth.value = null
      reauthCode.value = ''; reauthNotice.value = ''; password.value = ''
    }
  } finally {
    loading.value = false
  }
}

// 焦点圈定：Tab 在卡内循环，Esc 由 AppShell 统一拦截
function trapFocus(event: KeyboardEvent) {
  const controls = Array.from(cardEl.value?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), a[href]') || [])
    .filter(el => el.offsetParent !== null)
  if (!controls.length) return
  const first = controls[0], last = controls[controls.length - 1]
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
}
</script>

<style scoped>
.slm-overlay {
  position: fixed;
  inset: 0;
  z-index: 110;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: rgb(15 23 42 / 30%);
  animation: slm-fade var(--fast) var(--ease);
}
.slm-card {
  position: relative;
  width: min(360px, 100%);
  padding: 22px 22px 16px;
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: 16px;
  box-shadow: var(--shadow-lg);
  outline: none;
  animation: slm-pop var(--fast) var(--ease);
}
@keyframes slm-fade { from { opacity: 0; } }
@keyframes slm-pop { from { opacity: 0; transform: translateY(6px) scale(0.99); } }
@media (prefers-reduced-motion: reduce) {
  .slm-overlay, .slm-card { animation: none; }
}
.slm-close {
  position: absolute;
  top: 10px;
  right: 10px;
  width: 36px;
  height: 36px;
  display: grid;
  place-items: center;
  border-radius: 9px;
  color: var(--text-muted);
}
.slm-close:hover { background: var(--surface-2); color: var(--text); }
.slm-close:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.slm-brand { display: flex; align-items: center; gap: 10px; margin-bottom: 14px; }
.slm-brand-text { display: flex; flex-direction: column; line-height: 1.3; }
.slm-brand-text strong { font-size: 14px; }
.slm-brand-text span { font-size: 11px; color: var(--text-faint); }
.slm-control { --floating-font: 14px; --floating-inset: 13px; }
.slm-control + .slm-control, .slm-captcha { margin-top: 12px; }
.slm-captcha .slm-control { flex: 1; }
.slm-channel { margin-top: 12px; font-size: 11px; color: var(--text-muted); }
.slm-field {
  width: 100%;
  height: 40px;
  padding: 0 12px;
  font-size: 14px;
  color: var(--text);
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: 8px;
}
.slm-field:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
.slm-field:disabled { opacity: 0.6; }
.slm-password, .slm-captcha { display: flex; align-items: center; gap: 10px; }
.slm-password { --floating-end: 40px; }
.slm-password .slm-field { padding-right: 40px; }
.slm-eye {
  position: absolute;
  right: 6px;
  width: 32px;
  height: 32px;
  display: grid;
  place-items: center;
  border-radius: 7px;
  color: var(--text-muted);
}
.slm-eye:hover { color: var(--text); background: var(--surface-2); }
.slm-captcha-img {
  width: 112px;
  height: 40px;
  flex: none;
  padding: 0;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--paper);
  cursor: pointer;
  overflow: hidden;
}
.slm-captcha-img img { max-width: 100%; max-height: 100%; }
.slm-send {
  flex: none;
  height: 40px;
  padding: 0 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface-2);
  color: var(--text-muted);
  font-size: 12px;
  cursor: pointer;
}
.slm-send:hover { color: var(--text); }
.slm-reset {
  margin-top: 8px;
  padding: 0;
  border: 0;
  background: none;
  color: var(--text-muted);
  font-size: 12px;
  cursor: pointer;
}
.slm-reset:hover { color: var(--text); text-decoration: underline; text-underline-offset: 3px; }
.slm-notice { margin: 8px 0 0; font-size: 12px; color: var(--text-muted); }
.slm-error { margin: 8px 0 0; display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--danger); }
.slm-error svg { flex-shrink: 0; }
.slm-submit {
  width: 100%;
  height: 42px;
  margin-top: 16px;
  border: 1px solid var(--brand-navy);
  border-radius: 9px;
  background: var(--brand-navy);
  color: var(--text-on-accent);
  font-size: 14px;
  cursor: pointer;
}
.slm-submit:hover { background: var(--brand-navy-hover); border-color: var(--brand-navy-hover); }
.slm-submit:disabled { opacity: 0.55; cursor: default; }
.slm-submit:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.slm-foot { margin: 12px 0 0; font-size: 11px; line-height: 1.6; color: var(--text-faint); }
@media (max-width: 480px) {
  .slm-overlay { padding: 12px; }
  .slm-card { padding: 18px 16px 14px; }
}
</style>
