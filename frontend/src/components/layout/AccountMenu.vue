<template>
  <div class="acct">
    <button
      type="button"
      class="acct__bar"
      :class="{ 'is-open': open }"
      aria-haspopup="menu"
      :aria-expanded="open"
      @click="toggle"
    >
      <img v-if="auth.user?.avatar" :src="auth.user.avatar" alt="" class="acct__avatar" />
      <span v-else class="acct__avatar acct__avatar--text">{{ initial }}</span>
      <span class="acct__meta">
        <span class="acct__name">{{ auth.user?.name || $t('common.nav.account') }}</span>
        <span class="acct__sub">{{ maskedUsername }}</span>
      </span>
      <Icon name="chevronDown" :size="14" class="acct__caret" />
    </button>

    <Transition name="pop">
      <div v-if="open" ref="menuEl" class="menu" role="menu" :aria-label="$t('common.nav.account')">
        <div class="menu__id">
          <img v-if="auth.user?.avatar" :src="auth.user.avatar" alt="" class="menu__avatar" />
          <span v-else class="menu__avatar menu__avatar--text">{{ initial }}</span>
          <span class="menu__id-text">
            <span class="menu__name">{{ auth.user?.name }}</span>
            <span class="menu__sub">{{ maskedUsername }} · {{ roleLabel }}</span>
          </span>
        </div>

        <div class="menu__school">
          <i class="dot" :class="schoolDot" />
          <span class="menu__school-text">{{ schoolLabel }}</span>
          <button type="button" class="menu__inline" @click="onSchool">{{ schoolAction }}</button>
        </div>

        <div class="menu__rule" role="separator" />
        <button type="button" class="menu__row" role="menuitem" @click="go('/profile')">
          <Icon name="user" :size="16" /><span>{{ $t('common.nav.profile') }}</span>
          <Icon name="chevronRight" :size="14" class="menu__row-end" />
        </button>
        <button v-if="auth.isAdmin" type="button" class="menu__row" role="menuitem" @click="go('/admin')">
          <Icon name="settings" :size="16" /><span>{{ $t('common.nav.admin') }}</span>
          <Icon name="chevronRight" :size="14" class="menu__row-end" />
        </button>

        <div class="menu__rule" role="separator" />
        <div class="menu__theme">
          <span class="menu__theme-label">{{ $t('common.theme.label') }}</span>
          <div class="chips" role="radiogroup" :aria-label="$t('common.theme.label')">
            <button
              v-for="opt in themeOptions"
              :key="opt.value"
              type="button"
              class="chip"
              :class="{ 'is-on': theme.pref === opt.value }"
              role="radio"
              :aria-checked="theme.pref === opt.value"
              :aria-label="$t(opt.label)"
              :title="$t(opt.label)"
              @click="theme.set(opt.value)"
            >
              <Icon :name="opt.icon" :size="15" />
            </button>
          </div>
        </div>

        <div class="menu__rule" role="separator" />
        <button type="button" class="menu__row menu__row--danger" role="menuitem" @click="onLogout">
          <Icon name="logout" :size="16" /><span>{{ $t('common.nav.logout') }}</span>
        </button>
      </div>
    </Transition>
  </div>
</template>

<script setup lang="ts">
// AccountMenu —— 身份条 + 就地弹出的栏目菜单。
//
// ★ 贴着触发点走浮层，不用居中弹窗：从「我」到「个人中心」只隔一次点击，
//   视线不必从屏幕角落跳到中央。点外部、按 Esc 都会关闭。
// ★ 学校会话只显示服务端实答的状态。查不到就说「正在检查」，不猜「有效」——
//   猜错的代价是用户点进查询后才发现要重新认证。
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import { useAuthStore } from '@/stores/auth'
import { useThemeStore, type ThemePref } from '@/stores/theme'
import { campusSessionState } from '@/features/campus/api'

const emit = defineEmits<{ schoolLogin: []; logout: [] }>()

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()
const theme = useThemeStore()
const { t } = useI18n()

const open = ref(false)
const menuEl = ref<HTMLElement>()
const initial = computed(() => (auth.user?.name || 'S').slice(0, 1))
const roleLabel = computed(() => t(auth.isAdmin ? 'profile.role.admin' : 'profile.role.user'))
const maskedUsername = computed(() => {
  const value = auth.user?.username || ''
  if (!value) return '—'
  return value.length > 4 ? value.slice(0, 2) + '****' + value.slice(-2) : value
})

const school = ref<{ has_session: boolean; expires_in?: number | null } | null>(null)
const expiresAt = ref<number | null>(null)
const now = ref(Date.now())
let ticker: ReturnType<typeof setInterval> | undefined

// 剩余时间只在菜单打开时算：关着的时候不需要每秒（这里是每 30 秒）走一次计时器。
function remaining(): string {
  if (expiresAt.value === null) return ''
  const ms = expiresAt.value - now.value
  if (ms <= 0) return t('profile.school.expiringSoon')
  const minutes = Math.floor(ms / 60000)
  if (minutes < 1) return t('profile.school.remainLessThanOne')
  if (minutes < 60) return t('profile.school.remainMinutes', { n: minutes })
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  return m ? t('profile.school.remainHoursMinutes', { h, m }) : t('profile.school.remainHours', { h })
}
const schoolLabel = computed(() => {
  if (school.value === null) return t('profile.school.checking')
  if (!school.value.has_session) return t('profile.school.notLoggedIn')
  const rest = remaining()
  return rest ? `${t('profile.school.valid')} · ${rest}` : t('profile.school.valid')
})
const schoolDot = computed(() => (school.value ? (school.value.has_session ? '' : 'dot--off') : 'dot--unknown'))
const schoolAction = computed(() => (school.value && !school.value.has_session ? t('profile.school.login') : t('profile.school.manage')))

const themeOptions: { value: ThemePref; label: string; icon: string }[] = [
  { value: 'light', label: 'common.theme.light', icon: 'sun' },
  { value: 'dark', label: 'common.theme.dark', icon: 'moon' },
  { value: 'system', label: 'common.theme.system', icon: 'monitor' },
]

async function loadSchool() {
  try {
    const state = await campusSessionState()
    school.value = state
    expiresAt.value = state.has_session && state.expires_in ? Date.now() + state.expires_in * 1000 : null
  } catch {
    school.value = null
    expiresAt.value = null
  }
}

function startTicker() {
  stopTicker()
  now.value = Date.now()
  ticker = setInterval(() => { now.value = Date.now() }, 30000)
}
function stopTicker() {
  if (ticker) { clearInterval(ticker); ticker = undefined }
}

function onDocumentPointer(event: PointerEvent) {
  if (!open.value) return
  const target = event.target as Element | null
  if (menuEl.value?.contains(target as Node)) return
  if (target?.closest?.('.acct__bar')) return
  close()
}
function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') close()
}

function toggle() {
  if (open.value) { close(); return }
  open.value = true
  void loadSchool()
  startTicker()
  document.addEventListener('pointerdown', onDocumentPointer, true)
  document.addEventListener('keydown', onKeydown)
}
function close() {
  open.value = false
  stopTicker()
  document.removeEventListener('pointerdown', onDocumentPointer, true)
  document.removeEventListener('keydown', onKeydown)
}
watch(() => route.fullPath, () => { if (open.value) close() })
onBeforeUnmount(close)

function go(path: string) {
  close()
  void router.push(path)
}
// 会话失效时直接弹居中登录卡；有效时去个人中心管理学校账号。
function onSchool() {
  close()
  if (school.value && !school.value.has_session) emit('schoolLogin')
  else void router.push('/profile')
}
function onLogout() {
  close()
  emit('logout')
}
</script>

<style scoped>
.acct { position: relative; }
.acct__bar {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  padding: var(--space-2);
  border: 1px solid transparent;
  border-radius: var(--radius-lg);
  background: transparent;
  color: inherit;
  font-family: var(--font);
  cursor: pointer;
  transition: background var(--fast) var(--ease), border-color var(--fast) var(--ease);
}
.acct__bar:hover, .acct__bar.is-open { background: var(--surface); border-color: var(--border); }
.acct__avatar { width: 30px; height: 30px; border-radius: var(--radius-sm); object-fit: cover; flex-shrink: 0; }
.acct__avatar--text {
  display: grid;
  place-items: center;
  background: var(--brand-navy);
  color: var(--text-on-accent);
  font-size: var(--fs-footnote);
  font-weight: 600;
}
.acct__meta { display: flex; flex-direction: column; min-width: 0; text-align: left; line-height: 1.35; }
.acct__name { font-size: var(--fs-small); font-weight: 600; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.acct__sub { font-size: var(--fs-caption); color: var(--text-faint); font-variant-numeric: tabular-nums; }
.acct__caret { margin-left: auto; color: var(--text-faint); }

.menu {
  position: absolute;
  left: 0;
  bottom: calc(100% + var(--space-2));
  z-index: var(--z-overlay);
  display: flex;
  flex-direction: column;
  width: 260px;
  padding: var(--space-2);
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  box-shadow: var(--shadow-lg);
}
.menu__id { display: flex; align-items: center; gap: var(--space-3); padding: var(--space-2) var(--space-2) var(--space-3); }
.menu__avatar { width: 36px; height: 36px; border-radius: var(--radius-sm); object-fit: cover; }
.menu__avatar--text {
  display: grid;
  place-items: center;
  background: var(--brand-navy);
  color: var(--text-on-accent);
  font-weight: 600;
}
.menu__id-text { display: flex; flex-direction: column; min-width: 0; line-height: 1.4; }
.menu__name { font-size: var(--fs-body); font-weight: 600; color: var(--text); }
.menu__sub { font-size: var(--fs-caption); color: var(--text-muted); }
.menu__school {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--surface-2);
  font-size: var(--fs-footnote);
  color: var(--text-muted);
}
.dot { width: 6px; height: 6px; border-radius: 50%; background: var(--success-fill); flex-shrink: 0; }
.dot--off { background: var(--seal); }
.dot--unknown { background: var(--text-faint); }
.menu__school-text { flex: 1; min-width: 0; }
.menu__inline {
  flex-shrink: 0;
  border: 0;
  background: transparent;
  color: var(--accent);
  font-family: var(--font);
  font-size: var(--fs-footnote);
  cursor: pointer;
}
.menu__inline:hover { text-decoration: underline; }
.menu__rule { height: 1px; margin: var(--space-2) 0; background: var(--border); }
.menu__row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  width: 100%;
  padding: var(--space-2) var(--space-3);
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text);
  font-family: var(--font);
  font-size: var(--fs-small);
  text-align: left;
  cursor: pointer;
}
.menu__row:hover { background: var(--surface-2); }
.menu__row-end { margin-left: auto; color: var(--text-faint); }
.menu__row--danger { color: var(--text-muted); }
.menu__row--danger:hover { background: var(--seal-soft); color: var(--seal); }
.menu__theme { display: flex; align-items: center; justify-content: space-between; padding: var(--space-1) var(--space-3); }
.menu__theme-label { font-size: var(--fs-small); color: var(--text-muted); }
.chips { display: inline-flex; gap: var(--space-1); }
.chip {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
  color: var(--text-muted);
  cursor: pointer;
  transition: background var(--fast) var(--ease), border-color var(--fast) var(--ease), color var(--fast) var(--ease);
}
.chip:hover { border-color: var(--accent-border); color: var(--accent-ink); }
.chip.is-on { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent-ink); }
.pop-enter-active, .pop-leave-active { transition: opacity var(--fast) var(--ease), transform var(--fast) var(--ease); }
.pop-enter-from, .pop-leave-to { opacity: 0; transform: translateY(4px); }
@media (prefers-reduced-motion: reduce) {
  .pop-enter-active, .pop-leave-active { transition: none; }
}
</style>
