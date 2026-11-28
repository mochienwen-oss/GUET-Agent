<script setup lang="ts">
// IdentityCard —— 个人中心左栏的身份卡。头像本身就是入口：点一下选图，
// 悬停给出「更换」提示，不再额外放一个按钮占一行。
// 账号一律脱敏展示：这页可能被投屏或截图。
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import { useAuthStore } from '@/stores/auth'

const { t } = useI18n()
const auth = useAuthStore()

const fileEl = ref<HTMLInputElement>()
const busy = ref(false)
const error = ref('')

// 没有昵称时用产品名首字母兜底，避免出现一个和用户无关的汉字。
const initial = computed(() => (auth.user?.name || t('common.app.name')).slice(0, 1))
const maskedUsername = computed(() => {
  const value = auth.user?.username || ''
  return value.length > 4 ? value.slice(0, 2) + '****' + value.slice(-2) : value || '—'
})
const roleLabel = computed(() => t(auth.isAdmin ? 'profile.role.admin' : 'profile.role.user'))

async function onAvatar(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  error.value = ''
  busy.value = true
  try {
    await auth.updateAvatar(file)
  } catch (e) {
    error.value = (e as Error)?.message || t('profile.avatar.uploadFailed')
  } finally {
    busy.value = false
    input.value = ''
  }
}

async function removeAvatar() {
  error.value = ''
  busy.value = true
  try {
    await auth.removeAvatar()
  } catch (e) {
    error.value = (e as Error)?.message || t('profile.avatar.removeFailed')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="id-card">
    <button
      class="face"
      type="button"
      :aria-label="$t('profile.avatar.upload')"
      :title="$t('profile.avatar.upload')"
      :disabled="busy"
      @click="fileEl?.click()"
    >
      <img v-if="auth.user?.avatar" :src="auth.user.avatar" alt="" />
      <span v-else class="face__initial">{{ initial }}</span>
      <span class="face__mask" aria-hidden="true">
        <Icon name="edit" :size="15" />
        <em>{{ $t('profile.avatar.upload') }}</em>
      </span>
    </button>
    <input ref="fileEl" class="sr-only" type="file" accept="image/png,image/jpeg" @change="onAvatar" />

    <p class="name">{{ auth.user?.name || '—' }}</p>
    <p class="account tabular">{{ maskedUsername }}</p>
    <p class="role">{{ roleLabel }}</p>

    <button v-if="auth.user?.avatar" class="reset" type="button" :disabled="busy" @click="removeAvatar">
      {{ $t('profile.avatar.restore') }}
    </button>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
  </div>
</template>

<style scoped>
.id-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-6) var(--space-4);
  border: 1px solid var(--border);
  border-radius: var(--radius-2xl);
  background: var(--surface);
  text-align: center;
}

.face {
  position: relative;
  display: grid;
  place-items: center;
  width: 76px;
  height: 76px;
  margin-bottom: var(--space-2);
  padding: 0;
  border: 1px solid var(--accent-border);
  border-radius: var(--radius-lg);
  background: var(--accent-soft);
  color: var(--accent-ink);
  overflow: hidden;
  cursor: pointer;
  transition: border-color var(--fast) var(--ease), transform var(--fast) var(--ease);
}

.face:hover {
  border-color: var(--accent);
}

.face:active {
  transform: scale(0.985);
}

.face img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.face__initial {
  font-size: var(--fs-heading);
  font-weight: 600;
}

.face__mask {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  background: color-mix(in srgb, var(--band-1) 72%, transparent);
  color: var(--text-on-accent);
  opacity: 0;
  transition: opacity var(--fast) var(--ease);
}

.face__mask em {
  font-size: var(--fs-caption);
  font-style: normal;
}

.face:hover .face__mask,
.face:focus-visible .face__mask {
  opacity: 1;
}

.name {
  margin: 0;
  font-size: var(--fs-subtitle);
  font-weight: 600;
  color: var(--text);
}

.account {
  margin: 0;
  font-size: var(--fs-small);
  color: var(--text-muted);
}

.role {
  margin: 0;
  padding: 2px var(--space-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-chip);
  font-size: var(--fs-caption);
  color: var(--text-faint);
}

.reset {
  margin-top: var(--space-2);
  padding: 0;
  border: 0;
  background: none;
  font: inherit;
  font-size: var(--fs-small);
  color: var(--text-muted);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}

.reset:hover {
  color: var(--accent);
}

.error {
  margin: var(--space-2) 0 0;
  font-size: var(--fs-small);
  color: var(--danger);
}
</style>
