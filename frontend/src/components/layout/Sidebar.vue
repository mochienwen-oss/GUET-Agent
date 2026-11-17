<template>
  <aside class="sidebar">
    <div class="side-top">
      <div class="brand">
        <BrandLogo :size="32" />
        <div class="brand-text">
          <div class="brand-name">SAI</div>
          <div class="brand-sub">桂林电子科技大学</div>
        </div>
        <button class="mobile-close" aria-label="关闭侧边栏" @click="emit('close')"><Icon name="close" :size="18" /></button>
      </div>
      <nav class="primary-nav" aria-label="主要功能">
        <RouterLink to="/" :class="{ selected: route.path === '/' && !profileOpen }" @click="emit('navigate')"><Icon name="chat" :size="18" />对话</RouterLink>
        <RouterLink to="/presentations" :class="{ selected: isPpt && !profileOpen }" @click="emit('navigate')"><Icon name="presentation" :size="18" />我的演示文稿</RouterLink>
      </nav>
      <button class="new-btn" :disabled="chat.streaming" @click="onNew">
        <Icon name="plus" :size="15" /> {{ isPpt ? '新建演示文稿' : '新对话' }}
      </button>
    </div>

    <div class="history-heading">
      <button :aria-expanded="!historyClosed" @click="historyClosed = !historyClosed"><Icon :name="historyClosed ? 'chevronRight' : 'chevronDown'" :size="14" />{{ isPpt ? '最近演示文稿' : '最近对话' }}</button>
      <span>{{ isPpt ? ppt.tasks.length : chat.conversations.length }}</span>
    </div>
    <div v-if="!historyClosed && isPpt" class="conv-list">
      <div v-for="task in ppt.tasks.slice(0, 5)" :key="task.task_id" class="recent-ppt-row ppt-action-row" :class="{ active: route.params.taskId === task.task_id }">
        <RouterLink :to="`/presentations/${task.task_id}`" class="recent-ppt" :class="{ active: route.params.taskId === task.task_id }" @click="emit('navigate')">
          <Icon name="presentation" :size="15" /><span>{{ task.title }}</span>
        </RouterLink>
        <PresentationActions :task="task" compact />
      </div>
      <p v-if="ppt.listLoading" class="no-conv">正在读取…</p>
      <p v-else-if="ppt.listError" class="no-conv">{{ ppt.listError }}</p>
      <p v-else-if="!ppt.tasks.length" class="no-conv">从材料开始，制作第一份演示文稿</p>
      <RouterLink class="history-more" to="/presentations" @click="emit('navigate')">查看全部演示文稿 <Icon name="chevronRight" :size="14" /></RouterLink>
    </div>
    <div v-else-if="!historyClosed" class="conv-list">
      <template v-for="g in groups" :key="g.key">
        <div class="group-label">
          <Icon v-if="g.pinned" name="pin" :size="11" />
          {{ g.pinned ? '置顶' : g.label }}
        </div>
        <div
          v-for="c in g.items"
          :key="c.id"
          :class="['conv-item', { active: c.id === chat.currentId }]"
          tabindex="0" role="button" @keydown.enter.self="select(c)" @keydown.space.self.prevent="select(c)"
          @click="select(c)"
        >
          <span class="conv-title" :title="c.title">{{ c.title }}</span>
          <span class="conv-actions">
            <button
              :class="['pin', { pinned: g.pinned }]"
              :title="g.pinned ? '取消置顶' : '置顶'"
              @click.stop="onPin(c)"
            >
              <Icon name="pin" :size="13" />
            </button>
            <button title="重命名" @click.stop="openRename(c)"><Icon name="edit" :size="13" /></button>
            <button title="删除" @click.stop="openRemove(c)"><Icon name="trash" :size="13" /></button>
          </span>
        </div>
      </template>

      <div v-if="chat.conversations.length === 0" class="no-conv">暂无会话，开始提问吧</div>
      <button v-if="chat.conversations.length > 5" class="history-more" @click="showAll = !showAll">{{ showAll ? '收起历史记录' : '查看全部对话' }}<Icon :name="showAll ? 'chevronDown' : 'chevronRight'" :size="14" /></button>
    </div>

    <div class="side-foot">
      <!-- ★ 身份条即入口：点击就地弹出**栏目条**菜单，而不是居中弹窗。
           弹窗会打断视线（整屏变暗、要移动鼠标到中央）；栏目条贴着触发点展开，
           从「我」到「我的设置」只隔一次点击。 -->
      <div class="id-wrap">
        <button
          class="id-bar"
          :class="{ open: menuOpen }"
          type="button"
          aria-haspopup="menu"
          :aria-expanded="menuOpen"
          @click="toggleMenu"
        >
          <img v-if="auth.user?.avatar" :src="auth.user.avatar" alt="" class="id-avatar" />
          <span v-else class="id-avatar id-avatar--text">{{ initial }}</span>
          <span class="id-meta">
            <span class="id-name">{{ auth.user?.name || '未登录' }}</span>
            <span class="id-sub">{{ auth.user?.username || '—' }}</span>
          </span>
          <Icon name="chevronDown" :size="15" class="id-caret" />
        </button>

        <div v-if="menuOpen" ref="menuEl" class="id-menu" role="menu" aria-label="账号菜单">
          <div class="menu-id">
            <div class="menu-id-main">
              <img v-if="auth.user?.avatar" :src="auth.user.avatar" alt="" class="menu-avatar" />
              <span v-else class="menu-avatar menu-avatar--text">{{ initial }}</span>
              <span class="menu-id-text">
                <span class="menu-id-name">{{ auth.user?.name || '未登录' }}</span>
                <span class="menu-id-sub">{{ maskedUsername }} · {{ roleLabel }}</span>
              </span>
            </div>
            <div class="menu-school" :class="{ off: schoolState && !schoolState.has_session }">
              <i class="menu-dot" :class="{ off: schoolState && !schoolState.has_session }" />
              <span class="menu-school-text">{{ schoolLabel }}</span>
              <button class="menu-inline" type="button" @click="onSchoolInline">
                {{ schoolState && !schoolState.has_session ? '去登录' : '管理' }}
              </button>
            </div>
          </div>

          <div class="menu-body">
            <button class="menu-row" type="button" role="menuitem" @click="openSection('sec-identity')">
              <Icon name="user" :size="16" />
              <span class="row-label">个人中心</span>
              <Icon name="chevronRight" :size="14" class="row-end" />
            </button>
            <button class="menu-row" type="button" role="menuitem" @click="openSection('sec-memory')">
              <Icon name="bot" :size="16" />
              <span class="row-label">长期记忆</span>
              <span class="row-note">它记住的事</span>
            </button>
            <button class="menu-row" type="button" role="menuitem" @click="openSection('sec-school')">
              <Icon name="check" :size="16" />
              <span class="row-label">学校账号与安全</span>
              <span class="row-note" :class="{ warn: schoolState && !schoolState.has_session }">
                {{ schoolState === null ? '—' : schoolState.has_session ? '有效' : '未登录' }}
              </span>
            </button>
          </div>

          <div class="menu-rule" role="separator"></div>
          <div class="menu-theme">
            <span class="menu-theme-label">外观</span>
            <div class="theme-chips" role="radiogroup" aria-label="主题">
              <button
                v-for="opt in themeOptions"
                :key="opt.value"
                class="theme-chip"
                :class="{ on: theme.pref === opt.value }"
                type="button"
                role="radio"
                :aria-checked="theme.pref === opt.value"
                :title="opt.label"
                :aria-label="opt.label"
                @click="theme.set(opt.value)"
              >
                <Icon :name="opt.icon" :size="15" />
              </button>
            </div>
          </div>

          <div class="menu-rule" role="separator"></div>
          <div class="menu-body">
            <button class="menu-row" type="button" role="menuitem" @click="openSection('sec-about')">
              <Icon name="external" :size="16" />
              <span class="row-label">帮助与关于</span>
              <Icon name="chevronRight" :size="14" class="row-end" />
            </button>
            <button v-if="auth.isAdmin" class="menu-row" type="button" role="menuitem" @click="go('/admin')">
              <Icon name="settings" :size="16" />
              <span class="row-label">管理后台</span>
              <Icon name="chevronRight" :size="14" class="row-end" />
            </button>
          </div>

          <div class="menu-rule" role="separator"></div>
          <div class="menu-body">
            <button class="menu-row logout-row" type="button" role="menuitem" @click="onLogout">
              <Icon name="logout" :size="16" />
              <span class="row-label">退出登录</span>
            </button>
          </div>
        </div>
      </div>
      <p class="foot-version">桂电 · SAI v1.4</p>
    </div>

    <!-- 重命名弹窗 -->
    <div v-if="renaming" class="modal-mask" @click.self="cancelRename">
      <div class="modal">
        <div class="modal-title">重命名会话</div>
        <input
          v-model="renameInput"
          class="modal-input"
          autofocus
          @keydown.enter.prevent="confirmRename"
          @keydown.esc="cancelRename"
        />
        <div class="modal-actions">
          <button class="modal-btn cancel" @click="cancelRename">取消</button>
          <button class="modal-btn ok" @click="confirmRename" :disabled="!renameInput.trim()">确定</button>
        </div>
      </div>
    </div>

    <!-- 删除确认弹窗 -->
    <div v-if="removing" class="modal-mask" @click.self="cancelRemove">
      <div class="modal">
        <div class="modal-title">删除会话</div>
        <div class="modal-desc">确定要删除「{{ removing.title }}」吗？删除后不可恢复。</div>
        <div class="modal-actions">
          <button class="modal-btn cancel" @click="cancelRemove">取消</button>
          <button class="modal-btn danger" @click="confirmRemove">删除</button>
        </div>
      </div>
    </div>
  </aside>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../../store/auth'
import { useChatStore } from '../../store/chat'
import type { Conversation } from '../../types/chat'
import BrandLogo from '../common/BrandLogo.vue'
import Icon from '../common/Icon.vue'
import { usePresentationStore } from '../../store/presentation'
import PresentationActions from '../presentation/PresentationActions.vue'
import { useThemeStore, type ThemePref } from '../../store/theme'
import { campusSessionState } from '../../api/campus'

const router = useRouter()
const auth = useAuthStore()
const chat = useChatStore()
const ppt = usePresentationStore(), route = useRoute()
defineProps<{ profileOpen?: boolean }>()
const emit = defineEmits<{ (e: 'navigate'): void; (e: 'close'): void; (e: 'open-profile', section?: string): void; (e: 'school-login'): void }>()
const isPpt = computed(() => route.path.startsWith('/presentations'))
const historyClosed = ref(false), showAll = ref(false)

// —— 身份条菜单 ——
const theme = useThemeStore()
const menuOpen = ref(false)
const menuEl = ref<HTMLElement>()
const initial = computed(() => (auth.user?.name || '用').slice(0, 1))
const roleLabel = computed(() => (auth.user?.role === 'admin' ? '管理员' : '校园用户'))
const maskedUsername = computed(() => {
  const value = auth.user?.username || ''
  return value.length > 4 ? value.slice(0, 2) + '****' + value.slice(-2) : value || '—'
})
const schoolState = ref<{ has_session: boolean; expires_in?: number | null } | null>(null)
// 服务端给出剩余秒数后，本地记一个到期时刻；菜单打开期间每 30 秒刷新显示
const schoolExpiresAt = ref<number | null>(null)
const nowTick = ref(Date.now())
let tickTimer: ReturnType<typeof setInterval> | undefined

function startTicker() {
  if (tickTimer) return
  tickTimer = setInterval(() => { nowTick.value = Date.now() }, 30000)
}
function stopTicker() {
  if (tickTimer) { clearInterval(tickTimer); tickTimer = undefined }
}

function remainingLabel(): string {
  if (schoolExpiresAt.value === null) return ''
  const ms = schoolExpiresAt.value - nowTick.value
  if (ms <= 0) return '即将过期'
  const minutes = Math.floor(ms / 60000)
  if (minutes < 1) return '剩不足 1 分钟'
  if (minutes < 60) return `剩 ${minutes} 分钟`
  const h = Math.floor(minutes / 60), m = minutes % 60
  return m ? `剩 ${h} 小时 ${m} 分` : `剩 ${h} 小时`
}

const schoolLabel = computed(() => {
  if (schoolState.value === null) return '正在检查学校登录'
  if (!schoolState.value.has_session) return '未登录学校账号'
  const rest = remainingLabel()
  return rest ? `学校会话有效 · ${rest}` : '学校会话有效'
})
const themeOptions: { value: ThemePref; label: string; icon: string }[] = [
  { value: 'light', label: '浅色', icon: 'sun' },
  { value: 'dark', label: '深色', icon: 'moon' },
  { value: 'system', label: '跟随系统', icon: 'monitor' },
]

async function loadSchoolState() {
  try {
    const state = await campusSessionState()
    schoolState.value = state
    schoolExpiresAt.value = state.has_session && state.expires_in
      ? Date.now() + state.expires_in * 1000
      : null
  } catch {
    // 状态未知时不猜「有效」；菜单显示"—"，由学校账号页提供重新认证。
    schoolState.value = null
    schoolExpiresAt.value = null
  }
}

function toggleMenu() {
  menuOpen.value = !menuOpen.value
  if (menuOpen.value) {
    void loadSchoolState()
    startTicker()
  } else {
    stopTicker()
  }
}
function closeMenu() {
  menuOpen.value = false
  stopTicker()
}
function openSection(section?: string) {
  closeMenu()
  emit('open-profile', section)
}
// 会话失效时「去登录」直接弹居中登录卡；有效时「管理」进个人中心的学校账号节
function onSchoolInline() {
  if (schoolState.value && !schoolState.value.has_session) {
    closeMenu()
    emit('school-login')
  } else {
    openSection('sec-school')
  }
}
function go(path: string) {
  closeMenu()
  emit('navigate')
  void router.push(path)
}
// 点到外面关闭。用捕获阶段 + pointerdown：比在浮层上盖一层透明遮罩更轻，
// 也不会因为遮罩层级问题挡住别的浮层（比如引用预览）。
function onDocumentPointer(event: PointerEvent) {
  if (!menuOpen.value) return
  const target = event.target as HTMLElement | null
  if (menuEl.value?.contains(target)) return
  if (target?.closest?.('.id-bar')) return
  closeMenu()
}
function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') closeMenu()
}
onMounted(() => {
  document.addEventListener('pointerdown', onDocumentPointer, true)
  document.addEventListener('keydown', onKeydown)
})
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onDocumentPointer, true)
  document.removeEventListener('keydown', onKeydown)
  stopTicker()
})

interface ConvGroup {
  key: string
  label: string
  pinned?: boolean
  items: Conversation[]
}

function dateLabel(updatedAt?: string): string {
  if (!updatedAt) return '更早'
  const d = new Date(updatedAt)
  if (isNaN(d.getTime())) return '更早'
  const now = new Date()
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const startOfDay = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
  if (startOfDay >= startOfToday) return '今天'
  if (startOfDay >= startOfToday - 86400000) return '昨天'
  return '更早'
}

// 后端已按 updated_at 倒序返回；置顶组置顶，其余按日期分组
const groups = computed<ConvGroup[]>(() => {
  const result: ConvGroup[] = []
  const ordered = [...chat.conversations].sort((a, b) => Number(chat.pinnedIds.includes(b.id)) - Number(chat.pinnedIds.includes(a.id)))
  const visible = showAll.value ? ordered : ordered.slice(0, 5)
  const pinned = visible.filter((c) => chat.pinnedIds.includes(c.id))
  if (pinned.length) result.push({ key: 'pinned', label: '置顶', pinned: true, items: pinned })

  const unpinned = visible.filter((c) => !chat.pinnedIds.includes(c.id))
  for (const c of unpinned) {
    const label = dateLabel(c.updated_at)
    const last = result[result.length - 1]
    if (last && !last.pinned && last.label === label) {
      last.items.push(c)
    } else {
      result.push({ key: label, label, items: [c] })
    }
  }
  return result
})

async function select(c: Conversation) {
  if (chat.streaming) return
  await chat.loadMessages(c.id)
  await router.push('/')
  emit('navigate')
}

function onNew() {
  if (chat.streaming) return
  if (isPpt.value) router.push('/presentations?new=1')
  else { chat.newConversation(); router.push('/') }
  emit('navigate')
}

function onPin(c: Conversation) {
  chat.togglePin(c.id)
}

const renaming = ref<Conversation | null>(null)
const renameInput = ref('')
const removing = ref<Conversation | null>(null)

function openRename(c: Conversation) {
  renaming.value = c
  renameInput.value = c.title
}

function cancelRename() {
  renaming.value = null
  renameInput.value = ''
}

async function confirmRename() {
  const title = renameInput.value.trim()
  if (!renaming.value || !title) return
  await chat.rename(renaming.value.id, title)
  cancelRename()
}

function openRemove(c: Conversation) {
  removing.value = c
}

function cancelRemove() {
  removing.value = null
}

async function confirmRemove() {
  if (!removing.value) return
  await chat.remove(removing.value.id)
  removing.value = null
}

async function onLogout() {
  await auth.logout()
  router.push('/login')
}
</script>

<style scoped>
/* 侧栏比主区低一档：淡蓝底 + 右侧 hairline —— 让主区真的"更像纸"，侧栏退到后面。
   这样即使背景是浅色，也不再是一整块灰白（颜色的第一层：分区淡彩）。 */
.sidebar {
  width: 100%;
  flex-shrink: 0;
  background: var(--sidebar);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  padding: 16px 12px 12px;
}
.side-top {
  padding: 0 4px;
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 4px 16px;
}
.brand-name {
  font-size: 17px;
  font-weight: 600;
  letter-spacing: -0.01em;
  line-height: 1.2;
}
.brand-sub {
  font-size: 11px;
  color: var(--text-faint);
  letter-spacing: 0.02em;
  line-height: 1.4;
}
.new-btn {
  width: 100%;
  height: 42px;
  margin-bottom: 14px;
  background: var(--brand-navy);
  color: #fff;
  border-radius: 10px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  font-size: 14px;
  font-weight: 500;
  letter-spacing: 0.01em;
}
.new-btn:hover:not(:disabled) {
  background: var(--brand-navy-hover);
}
.new-btn:disabled {
  opacity: 0.5;
}

.conv-list {
  flex: 0 1 auto;
  min-height: 0;
  overflow-y: auto;
  margin: 0 -4px;
  padding: 0 4px;
}
.group-label {
  padding: 14px 8px 6px;
  font-size: 11px;
  font-weight: 500;
  color: var(--text-faint);
  letter-spacing: 0.06em;
  display: flex;
  align-items: center;
  gap: 5px;
}
.conv-item {
  position: relative;
  padding: 9px 10px;
  border-radius: 8px;
  cursor: pointer;
  display: flex;
  align-items: center;
  margin-bottom: 1px;
  font-size: 14px;
  color: var(--text-muted);
}
.conv-item:hover {
  background: var(--surface-2);
  color: var(--text);
}
/* ★ 选中项用**淡色底板 + 强调色文字**，不用整块强调色填充，也不加左侧彩色竖条
   —— 后者（卡片/列表项一侧的彩色边）正是 impeccable 点名的头号 AI 痕迹 `side-tab`。 */
.conv-item.active {
  background: var(--surface);
  color: var(--accent-ink);
  font-weight: 500;
  box-shadow: 0 1px 2px rgba(16, 22, 51, 0.07);
}
.conv-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* ★ 操作按钮**绝对定位浮在标题之上**，而不是挤占它的宽度。
   原来它是 flex 里的一项，`display:none` → 悬停变 flex 会**把标题挤窄**，
   于是鼠标一划过，标题就当着用户的面重新折行 —— 正是用户要读它的时候。
   浮起来之后标题宽度恒定，按钮有序地盖住尾部（与 Slack / VS Code 同一手法）。 */
.conv-actions {
  position: absolute;
  right: 6px;
  top: 50%;
  transform: translateY(-50%);
  display: none;
  gap: 0;
  padding: 1px;
  border-radius: 7px;
  background: var(--surface-3);
}
.conv-item:hover .conv-actions,
.conv-item.active .conv-actions {
  display: flex;
}
.conv-item.active .conv-actions {
  background: var(--accent-border);
}
.conv-actions button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 6px;
  color: inherit;
  opacity: 0.6;
  background: transparent;
}
.conv-actions button:hover {
  background: var(--surface-3);
  opacity: 1;
}
.conv-item.active .conv-actions button:hover {
  background: var(--accent-border);
}
.conv-actions button.pin.pinned {
  color: var(--accent);
  opacity: 1;
}
.no-conv {
  color: var(--text-faint);
  text-align: center;
  padding: 20px;
  font-size: 13px;
}

.side-foot {
  padding-top: 12px;
  margin-top: auto;
  border-top: 1px solid var(--border);
}
.primary-nav { display: grid; gap: 4px; margin: 8px 0 24px; }
.primary-nav a { display: flex; gap: 12px; align-items: center; min-height: 46px; padding: 10px 12px; color: var(--text-muted); text-decoration: none; text-align: left; border-radius: 10px; font-size: 14px; }
.primary-nav a:hover { color: var(--text); background: var(--surface-2); }
.primary-nav a.selected { background: var(--accent-soft); color: var(--accent-ink); font-weight: 600; box-shadow: none; }
.sidebar { padding-inline: 14px; }
.brand { padding: 8px 4px 22px; }
.brand-name { font-size: 20px; }
.new-btn { border-radius: 10px; }
.history-heading { display: flex; justify-content: space-between; align-items: center; margin: 12px 8px 4px; color: var(--text-faint); font-size: 12px; }
.history-heading button { display: flex; align-items: center; gap: 4px; min-height: 44px; font-size: inherit; color: inherit; }
.history-more { min-height: 44px; width: 100%; padding: 8px 10px; color: var(--text-muted); font-size: 12px; text-decoration: none; display: flex; align-items: center; gap: 4px; }
.history-more:hover { color: var(--accent-ink); }
.recent-ppt { min-height: 44px; display: flex; gap: 8px; align-items: center; padding: 8px 10px; text-decoration: none; color: var(--text-muted); border-radius: 6px; font-size: 13px; }
.recent-ppt span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.recent-ppt svg { flex-shrink: 0; }
.recent-ppt:hover { background: var(--surface-2); }
.recent-ppt.active { background: var(--accent-soft); color: var(--accent-ink); }
.recent-ppt-row { position: relative; }
.recent-ppt-row:hover .recent-ppt, .recent-ppt-row:focus-within .recent-ppt { background: var(--surface-2); }
.recent-ppt-row.active:hover .recent-ppt, .recent-ppt-row.active:focus-within .recent-ppt { background: var(--accent-soft); }
@media (hover: none), (pointer: coarse) { .recent-ppt { padding-right: 108px; } }
@media (hover: none), (pointer: coarse) { .conv-actions { display: flex; } .conv-title { padding-right: 82px; } }
.mobile-close { display: none; }
.conv-item { min-height: 44px; }
.conv-item:focus-within .conv-actions { display: flex; }
@media(max-width: 820px) { .mobile-close { display: grid; place-items: center; width: 44px; height: 44px; margin-left: auto; flex-shrink: 0; } }
/* ── 身份条 + 栏目条菜单 ──
   ★ 身份条是「我是谁」的锚点：方形头像（证件照语感，不用圆形社交头像）+
   昵称 + 学号。点击就地展开栏目条，而不是弹居中弹窗。 */
.id-wrap {
  position: relative;
}
.id-bar {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 48px;
  padding: 6px 8px;
  border-radius: 10px;
  color: var(--text);
  text-align: left;
}
.id-bar:hover,
.id-bar.open {
  background: var(--surface);
  box-shadow: 0 1px 2px rgba(16, 22, 51, 0.07);
}
.id-avatar {
  width: 32px;
  height: 32px;
  border-radius: 9px;
  object-fit: cover;
  flex-shrink: 0;
  border: 1px solid var(--border-strong);
  background: var(--surface);
}
.id-avatar--text {
  display: grid;
  place-items: center;
  font-size: 13px;
  font-weight: 600;
  color: var(--accent-ink);
  background: var(--accent-soft);
  border-color: var(--accent-border);
}
.id-meta {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
  gap: 1px;
}
.id-name {
  font-size: 13px;
  font-weight: 500;
  line-height: 1.3;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.id-sub {
  font-size: 11px;
  line-height: 1.3;
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
.id-caret {
  color: var(--text-faint);
  transition: transform var(--fast) var(--ease);
}
.id-bar.open .id-caret {
  transform: rotate(180deg);
}

.id-menu {
  position: absolute;
  left: 0;
  right: 0;
  bottom: calc(100% + 6px);
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-radius: 12px;
  padding: 0;
  overflow: hidden;
  box-shadow: var(--shadow-lg);
  z-index: 60;
}
.menu-id {
  padding: 10px 10px 8px;
  border-bottom: 1px solid var(--border);
}
.menu-id-main {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  text-align: left;
}
.menu-avatar {
  width: 32px;
  height: 32px;
  flex: 0 0 32px;
  border-radius: 9px;
  object-fit: cover;
  background: var(--surface-3);
}
.menu-avatar--text {
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  color: var(--accent-ink);
}
.menu-id-text {
  min-width: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.menu-id-name {
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
  line-height: 1.3;
}
.menu-id-sub {
  font-size: 11px;
  color: var(--text-faint);
  line-height: 1.3;
  font-variant-numeric: tabular-nums;
}
.menu-school {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-top: 7px;
  font-size: 11px;
  color: var(--text-muted);
}
.menu-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--success);
}
.menu-dot.off {
  background: var(--warn);
}
.menu-school.off .menu-school-text {
  color: var(--warn);
}
.menu-inline {
  margin-left: auto;
  font-size: 11px;
  color: var(--accent);
}
.menu-inline:hover {
  text-decoration: underline;
}
.menu-body {
  padding: 4px 6px;
}
.menu-theme {
  height: 34px;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 12px;
}
.menu-theme-label {
  font-size: 11px;
  color: var(--text-faint);
}
.theme-chips {
  margin-left: auto;
  display: flex;
  gap: 4px;
}
.theme-chip {
  width: 28px;
  height: 23px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 5px;
  color: var(--text-muted);
}
.theme-chip:hover {
  background: var(--surface-2);
}
.theme-chip.on {
  background: var(--accent-soft);
  border: 1px solid var(--accent-border);
  color: var(--accent-ink);
}
.menu-row {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 9px;
  min-height: 34px;
  padding: 0 8px;
  border-radius: 7px;
  font-size: 12.5px;
  color: var(--text);
  text-align: left;
  text-decoration: none;
}
.menu-row:hover {
  background: var(--surface-2);
}
.menu-row > svg:first-child {
  color: var(--text-muted);
}
.menu-row:hover > svg:first-child {
  color: var(--accent);
}
.row-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.row-end {
  color: var(--text-faint);
}
.row-note {
  font-size: 11px;
  color: var(--text-faint);
  white-space: nowrap;
}
.row-note.warn {
  color: var(--warn);
}
.row-check {
  color: var(--accent);
}
.menu-label {
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.12em;
  color: var(--text-faint);
  padding: 8px 10px 4px;
}
.menu-rule {
  height: 1px;
  background: var(--border);
  margin: 6px 4px;
}
/* 危险操作默认中性，hover 才转红 —— 不让"退出"在静止时就抢注意力 */
.logout-row:hover,
.logout-row:hover > svg:first-child {
  color: var(--danger);
}
.foot-version {
  padding: 8px 10px 0;
  font-size: 11px;
  color: var(--text-faint);
  letter-spacing: 0.03em;
}

/* —— 弹窗 —— */
.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(12, 14, 22, 0.42);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: var(--z-modal);
}
[data-theme='dark'] .modal-mask {
  background: rgba(0, 0, 0, 0.6);
}
.modal {
  width: 340px;
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 20px;
  padding: 22px;
  box-shadow: var(--shadow-lg);
}
.modal-title {
  font-weight: 600;
  font-size: 15px;
  margin-bottom: 14px;
}
.modal-desc {
  font-size: 13px;
  color: var(--text-muted);
  margin-bottom: 16px;
  line-height: 1.7;
}
.modal-input {
  width: 100%;
  height: 42px;
  padding: 0 13px;
  border: 1px solid var(--border-strong);
  border-radius: 10px;
  background: var(--surface);
  color: var(--text);
  font-size: 14px;
  margin-bottom: 16px;
}
.modal-input:focus {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft);
}
.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.modal-btn {
  height: 38px;
  padding: 0 16px;
  border-radius: 8px;
  font-size: 14px;
}
.modal-btn.cancel {
  background: var(--surface-2);
  color: var(--text);
}
.modal-btn.cancel:hover {
  background: var(--surface-3);
}
.modal-btn.ok {
  background: var(--accent);
  color: #fff;
}
.modal-btn.ok:hover {
  background: var(--accent-hover);
}
.modal-btn.ok:disabled {
  background: var(--surface-2);
  color: var(--text-faint);
}
.modal-btn.danger {
  background: var(--danger);
  color: #fff;
}
</style>
