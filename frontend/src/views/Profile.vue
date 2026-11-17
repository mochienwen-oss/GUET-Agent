<template>
  <div class="profile" :class="{ 'profile--embedded': embedded }">
    <div class="p-scroll" ref="scrollEl" @scroll="onScroll">
      <header class="p-head">
        <div class="head-row">
          <div>
            <h1>个人资料</h1>
            <p class="head-sub">管理你的账号与使用体验</p>
          </div>
          <span class="head-mark">{{ roleLabel }}</span>
        </div>
      </header>

      <div class="p-body">
        <!-- 左栏：身份 + 栏目条索引 -->
        <aside class="p-aside">
          <div class="id-card">
            <!-- 头像本身就是入口：点一下选图，悬停给出「更换」提示 -->
            <button class="id-face" type="button" title="点击更换头像" aria-label="更换头像" @click="fileEl?.click()">
              <img v-if="auth.user?.avatar" :src="auth.user.avatar" alt="" />
              <span v-else class="id-initial">{{ initial }}</span>
              <span class="id-face-mask" aria-hidden="true"><Icon name="edit" :size="15" /><em>更换</em></span>
            </button>
            <input ref="fileEl" class="sr-only" type="file" accept="image/png,image/jpeg" @change="onAvatar" />
            <p class="id-name">{{ auth.user?.name || '未命名' }}</p>
            <p class="id-sub">{{ maskedUsername }}</p>
            <button v-if="auth.user?.avatar" class="id-reset" type="button" @click="removeAvatar">恢复默认头像</button>
          </div>

          <!-- ★ 索引是**栏目条**，不是描述型列表：
               一行一个条目，只放编号与标题，点哪儿去哪儿。描述性文字会让索引
               变成第二份正文，读起来比页面本身还累。 -->
          <nav class="p-index" aria-label="页面索引">
            <button
              v-for="s in sections"
              :key="s.id"
              class="index-row"
              :class="{ on: active === s.id }"
              type="button"
              :aria-current="active === s.id ? 'true' : undefined"
              @click="jump(s.id)"
            >
              <span class="index-no">{{ s.no }}</span>
              <span class="index-label">{{ s.label }}</span>
            </button>
          </nav>
        </aside>

        <!-- 右栏：分节事实 -->
        <div class="p-main">
          <section :id="'sec-identity'" class="p-sec">
            <div class="sec-head">
              <span class="sec-no">01</span>
              <h2>身份</h2>
            </div>

            <div class="row">
              <span class="row-k">昵称</span>
              <div class="row-v">
                <template v-if="!editing">
                  <span class="row-text">{{ auth.user?.name }}</span>
                  <button class="icon-btn" type="button" title="修改昵称" aria-label="修改昵称" @click="startEdit"><Icon name="edit" :size="14" /></button>
                </template>
                <template v-else>
                  <input
                    ref="nameEl"
                    v-model="nameInput"
                    class="inline-input"
                    maxlength="64"
                    aria-label="昵称"
                    @keydown.enter.prevent="saveName"
                    @keydown.esc.prevent="cancelEdit"
                  />
                  <button class="mini-btn" type="button" :disabled="busy" @click="saveName">保存</button>
                  <button class="mini-btn ghost" type="button" @click="cancelEdit">取消</button>
                </template>
              </div>
            </div>

            <div class="row">
              <span class="row-k">登录账号</span>
              <div class="row-v"><span class="row-text tabular">{{ maskedUsername }}</span></div>
            </div>

            <div class="row">
              <span class="row-k">身份</span>
              <div class="row-v"><span class="row-text">{{ roleLabel }}</span></div>
            </div>

            <p v-if="error" class="p-error" role="alert">{{ error }}</p>
          </section>

          <section v-if="!auth.isAdmin" id="sec-school" class="p-sec tint-blue">
            <div class="sec-head">
              <span class="sec-no">{{ sectionNo('sec-school') }}</span>
              <h2>学校账号</h2>
            </div>

            <div class="row">
              <span class="row-k">认证方式</span>
              <div class="row-v"><span class="row-text">桂林电子科技大学统一身份认证（CAS）</span></div>
            </div>
            <div class="row">
              <span class="row-k">会话状态</span>
              <div class="row-v">
                <span class="row-text" :class="{ 'school-off': schoolState && !schoolState.has_session }">
                  {{ schoolState === null ? '—（暂时无法确认）' : schoolState.has_session ? '有效，可直接使用校园查询' : '未登录或已过期' }}
                </span>
              </div>
            </div>
            <div class="row">
              <span class="row-k">校园服务</span>
              <div class="row-v">
                <span class="row-text">支持空教室查询：登录后直接提问，结果会作为一条消息返回</span>
              </div>
            </div>

            <div class="row row-last">
              <span class="row-k">重新认证</span>
              <div class="row-v">
                <button class="mini-btn" type="button" @click="emit('school-login')">重新认证</button>
                <span class="hint">弹出登录卡，不离开当前页面</span>
              </div>
            </div>

            <p class="note">
              学号与密码只用于学校统一身份认证，SAI 不保存你的密码；登录成功后，访问教务所需的会话凭据仅保存在服务端内存中（24 小时后自动失效），不会写入数据库；退出登录会立即清除。需要重新认证时，再次登录学校账号即可。
            </p>
          </section>

          <!-- 长期记忆：列表不套卡片，条目可追溯（类型/状态/来源），删除在原位确认 -->
          <section id="sec-memory" class="p-sec">
            <div class="sec-head">
              <span class="sec-no">{{ sectionNo('sec-memory') }}</span>
              <h2>长期记忆</h2>
              <span class="sec-note">它记住的事，随时可删</span>
            </div>

            <div class="mem-toolbar">
              <label class="mem-search">
                <Icon name="search" :size="14" />
                <input v-model="memoryQuery" class="mem-input" type="search" placeholder="搜索记忆内容" aria-label="搜索记忆内容" />
              </label>
              <div class="seg mem-kind" role="radiogroup" aria-label="记忆类型">
                <button
                  v-for="opt in kindOptions"
                  :key="opt.value"
                  class="seg-btn"
                  type="button"
                  role="radio"
                  :aria-checked="memoryKind === opt.value"
                  :class="{ on: memoryKind === opt.value }"
                  @click="memoryKind = opt.value"
                >{{ opt.label }}</button>
              </div>
              <button class="icon-btn" type="button" title="刷新" aria-label="刷新记忆列表" @click="loadMemories(true)">
                <Icon name="refresh" :size="14" />
              </button>
            </div>

            <div v-if="memoryState === 'loading'" class="mem-state" aria-busy="true">
              <span v-for="n in 3" :key="n" class="mem-skeleton"></span>
            </div>
            <div v-else-if="memoryState === 'error'" class="mem-state">
              <p class="p-error" role="alert">{{ memoryError }}</p>
              <button class="mini-btn ghost" type="button" @click="loadMemories(true)">重试</button>
            </div>
            <div v-else-if="filteredMemories.length === 0" class="mem-state">
              <p class="mem-empty">
                {{ memories.length === 0
                  ? '还没有长期记忆。聊天中提到的偏好与背景，确认后会出现在这里。'
                  : '没有符合筛选条件的记忆。' }}
              </p>
            </div>

            <ul v-else class="mem-list">
              <li v-for="m in filteredMemories" :key="m.id" class="mem-item">
                <div v-if="confirmId === m.id" class="mem-confirm">
                  <span class="mem-confirm-text">删除这条记忆？删除后不可恢复。</span>
                  <button class="mini-btn danger" type="button" :disabled="memoryBusy" @click="doDelete(m)">删除</button>
                  <button class="mini-btn ghost" type="button" @click="confirmId = ''">取消</button>
                </div>
                <template v-else>
                  <div class="mem-row">
                    <div class="mem-tags">
                      <span class="tag" :data-kind="m.kind">{{ kindLabel(m.kind) }}</span>
                      <span class="tag status" :data-status="m.status">{{ statusLabel(m.status) }}</span>
                      <span v-if="m.valid_until" class="tag until" :title="`有效期至 ${m.valid_until}`">至 {{ m.valid_until }}</span>
                    </div>
                    <p class="mem-text">{{ m.text }}</p>
                    <p class="mem-meta">
                      <template v-if="m.source_message_ids?.length">来源消息 #{{ m.source_message_ids.join('、#') }}</template>
                      <template v-else>早期条目，未记录来源</template>
                      <template v-if="m.updated_at"> · 更新于 {{ formatDate(m.updated_at) }}</template>
                    </p>
                  </div>
                  <button class="icon-btn mem-del" type="button" title="删除这条记忆" aria-label="删除这条记忆" @click="askDelete(m)">
                    <Icon name="trash" :size="14" />
                  </button>
                </template>
              </li>
            </ul>

            <div v-if="memoryState === 'ready' && memoryHasMore" class="mem-more">
              <button class="link" type="button" @click="loadMemories(false)">加载更多</button>
            </div>

            <div v-if="memoryState === 'ready' && memories.length" class="mem-danger">
              <div v-if="!confirmAll" class="mem-danger-row">
                <span class="mem-danger-text"><Icon name="alert" :size="14" />全部清除会删除所有长期记忆，之后将不再记得这些事。</span>
                <button class="link danger" type="button" @click="confirmAll = true">清除全部</button>
              </div>
              <div v-else class="mem-confirm">
                <span class="mem-confirm-text">确定清除全部 {{ memories.length }} 条记忆？此操作不可恢复。</span>
                <button class="mini-btn danger" type="button" :disabled="memoryBusy" @click="doForgetAll">确认清除</button>
                <button class="mini-btn ghost" type="button" @click="confirmAll = false">取消</button>
              </div>
            </div>
          </section>

          <section id="sec-look" class="p-sec">
            <div class="sec-head">
              <span class="sec-no">{{ sectionNo('sec-look') }}</span>
              <h2>外观</h2>
            </div>

            <div class="row">
              <span class="row-k">主题</span>
              <div class="row-v">
                <div class="seg" role="radiogroup" aria-label="主题">
                  <button
                    v-for="opt in themeOptions"
                    :key="opt.value"
                    class="seg-btn"
                    type="button"
                    role="radio"
                    :aria-checked="theme.pref === opt.value"
                    :class="{ on: theme.pref === opt.value }"
                    @click="theme.set(opt.value)"
                  >
                    <Icon :name="opt.icon" :size="15" />{{ opt.label }}
                  </button>
                </div>
              </div>
            </div>

            <div class="row">
              <span class="row-k">当前生效</span>
              <div class="row-v"><span class="row-text">{{ theme.theme === 'dark' ? '深色' : '浅色' }}</span></div>
            </div>
          </section>

          <section id="sec-data" class="p-sec">
            <div class="sec-head">
              <span class="sec-no">{{ sectionNo('sec-data') }}</span>
              <h2>会话与登录</h2>
            </div>

            <div class="row">
              <span class="row-k">对话会话</span>
              <div class="row-v">
                <span class="row-count tabular">{{ chat.conversations.length }}</span>
                <span class="hint">个会话</span>
              </div>
            </div>

            <div class="row row-last">
              <span class="row-k">退出</span>
              <div class="row-v">
                <button class="link danger" type="button" @click="onLogout">退出登录</button>
                <span class="hint">清除本机保存的登录状态</span>
              </div>
            </div>
          </section>

          <section id="sec-about" class="p-sec">
            <div class="sec-head">
              <span class="sec-no">{{ sectionNo('sec-about') }}</span>
              <h2>关于</h2>
            </div>

            <div class="row">
              <span class="row-k">版本</span>
              <div class="row-v"><span class="row-text tabular">桂电 · SAI v1.4</span></div>
            </div>
            <div class="row">
              <span class="row-k">隐私</span>
              <div class="row-v">
                <span class="row-text">学号与密码只用于学校统一身份认证，SAI 不保存密码；学校会话凭据仅保存在服务端内存，不写入数据库。</span>
              </div>
            </div>
            <div class="row row-last">
              <span class="row-k">记忆说明</span>
              <div class="row-v">
                <span class="row-text">长期记忆只用于个性化回答，可在上方随时删除；学校制度条文不会进入记忆。</span>
              </div>
            </div>
          </section>

          <p class="p-foot">桂电 · SAI v1.4</p>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
// Profile.vue —— 个人资料页
//
// 结构：左侧「身份 + 栏目条索引」，右侧四段事实。索引是**栏目条**（点哪去哪、
// 滚动时高亮跟随），不是描述型目录 —— 描述会让索引变成第二份正文。
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import Icon from '../components/common/Icon.vue'
import { listMemories, forgetMemories, forgetAllMemories, type MemoryItem, type MemoryKind } from '../api/memories'
import { campusSessionState } from '../api/campus'
import { useAuthStore } from '../store/auth'
import { useChatStore } from '../store/chat'
import { useThemeStore, type ThemePref } from '../store/theme'

const props = defineProps<{ embedded?: boolean; initialSection?: string; schoolVersion?: number }>()
const emit = defineEmits<{ (e: 'logout'): void; (e: 'school-login'): void }>()
const auth = useAuthStore()
const chat = useChatStore()
const theme = useThemeStore()
const router = useRouter()

const initial = computed(() => (auth.user?.name || '用').slice(0, 1))
const roleLabel = computed(() => (auth.user?.role === 'admin' ? '管理员' : '校园用户'))
const maskedUsername = computed(() => {
  const value = auth.user?.username || ''
  return value.length > 4 ? value.slice(0, 2) + '****' + value.slice(-2) : value || '—'
})

// 编号随渲染顺序生成：管理员少了学校账号一节时不再跳号
const sections = computed(() => {
  const list: { id: string; label: string }[] = [{ id: 'sec-identity', label: '身份' }]
  if (!auth.isAdmin) list.push({ id: 'sec-school', label: '学校账号' })
  list.push({ id: 'sec-memory', label: '长期记忆' })
  list.push({ id: 'sec-look', label: '外观' })
  list.push({ id: 'sec-data', label: '会话与登录' })
  list.push({ id: 'sec-about', label: '关于' })
  return list.map((s, i) => ({ ...s, no: String(i + 1).padStart(2, '0') }))
})
function sectionNo(id: string) {
  return sections.value.find((s) => s.id === id)?.no || ''
}
const active = ref(sections.value[0].id)
const scrollEl = ref<HTMLElement>()

function jump(id: string) {
  const el = document.getElementById(id)
  if (!el) return // 管理员没有学校账号小节，菜单里点了就落空
  active.value = id
  el.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

// scroll-spy：用相对容器的位置判断，不用 offsetTop（offsetParent 未必是滚动容器）
function onScroll() {
  const root = scrollEl.value
  if (!root) return
  const rootTop = root.getBoundingClientRect().top
  let current = sections.value[0].id
  for (const s of sections.value) {
    const el = document.getElementById(s.id)
    if (!el) continue
    if (el.getBoundingClientRect().top - rootTop <= 96) current = s.id
  }
  active.value = current
}

// —— 昵称行内编辑 ——
const editing = ref(false)
const nameInput = ref('')
const nameEl = ref<HTMLInputElement>()
const busy = ref(false)
const error = ref('')

async function startEdit() {
  nameInput.value = auth.user?.name || ''
  editing.value = true
  error.value = ''
  await nextTick()
  nameEl.value?.focus()
  nameEl.value?.select()
}
function cancelEdit() {
  editing.value = false
  error.value = ''
}
async function saveName() {
  const value = nameInput.value.trim()
  if (!value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await auth.updateProfile(value)
    editing.value = false
  } catch (e: any) {
    error.value = e?.message || '保存昵称失败'
  } finally {
    busy.value = false
  }
}

// —— 头像 ——
const fileEl = ref<HTMLInputElement>()
async function onAvatar(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  error.value = ''
  try {
    await auth.updateAvatar(file)
  } catch (e: any) {
    error.value = e?.message || '上传头像失败'
  } finally {
    input.value = ''
  }
}
async function removeAvatar() {
  error.value = ''
  try {
    await auth.removeAvatar()
  } catch (e: any) {
    error.value = e?.message || '更换头像失败'
  }
}

// —— 学校会话状态：打开页面时查一次；重新认证成功后由外层 bump schoolVersion 触发刷新 ——
const schoolState = ref<{ has_session: boolean } | null>(null)
async function loadSchoolState() {
  if (auth.isAdmin) return
  try {
    schoolState.value = await campusSessionState()
  } catch {
    schoolState.value = null // 未知不猜「有效」
  }
}
watch(() => props.schoolVersion, () => { void loadSchoolState() })

// —— 长期记忆：懒加载（首次滚到/直接定位到该节才请求），删除在原位确认 ——
const memoryState = ref<'loading' | 'ready' | 'error'>('loading')
const memoryError = ref('')
const memories = ref<MemoryItem[]>([])
const memoryHasMore = ref(false)
const memoryNext = ref(0)
const memoryLoaded = ref(false)
const memoryQuery = ref('')
const memoryKind = ref<'all' | MemoryKind>('all')
const memoryBusy = ref(false)
const confirmId = ref('')
const confirmAll = ref(false)

const kindOptions: { value: 'all' | MemoryKind; label: string }[] = [
  { value: 'all', label: '全部' },
  { value: 'profile', label: '档案' },
  { value: 'preference', label: '偏好' },
  { value: 'ongoing_goal', label: '目标' },
  { value: 'reference', label: '参考' },
]
function kindLabel(kind: string) {
  return KIND_LABEL[kind] || kind
}
function statusLabel(status: string) {
  return STATUS_LABEL[status] || status
}
const KIND_LABEL: Record<string, string> = {
  profile: '档案', preference: '偏好', ongoing_goal: '目标', reference: '参考',
}
const STATUS_LABEL: Record<string, string> = {
  active: '生效', legacy: '早期', disputed: '冲突', expired: '过期',
}

const filteredMemories = computed(() => {
  const q = memoryQuery.value.trim().toLowerCase()
  return memories.value.filter((m) => {
    if (memoryKind.value !== 'all' && m.kind !== memoryKind.value) return false
    return !q || m.text.toLowerCase().includes(q)
  })
})

async function loadMemories(reset = true) {
  if (reset) memoryState.value = 'loading'
  memoryError.value = ''
  try {
    const page = await listMemories(reset ? 0 : memoryNext.value, 50)
    if (page.status !== 'success') throw new Error('读取记忆列表失败')
    memories.value = reset ? page.memories : [...memories.value, ...page.memories]
    memoryHasMore.value = page.has_more
    memoryNext.value = page.next_offset
    memoryState.value = 'ready'
  } catch (e: any) {
    memoryError.value = e?.message || '读取记忆列表失败'
    memoryState.value = 'error'
  }
}

async function ensureMemories() {
  if (memoryLoaded.value) return
  memoryLoaded.value = true
  await loadMemories(true)
}

// 滚动到该节才请求，避免每个打开个人中心的人都白拉一次列表
watch(active, (id) => {
  if (id === 'sec-memory') void ensureMemories()
})

function askDelete(item: MemoryItem) {
  confirmAll.value = false
  confirmId.value = item.id
}

async function doDelete(item: MemoryItem) {
  if (memoryBusy.value) return
  memoryBusy.value = true
  try {
    const res = await forgetMemories([item.id])
    if (res.status !== 'success') throw new Error('删除失败，请重试')
    memories.value = memories.value.filter((m) => m.id !== item.id)
    confirmId.value = ''
  } catch (e: any) {
    memoryError.value = e?.message || '删除失败'
  } finally {
    memoryBusy.value = false
  }
}

async function doForgetAll() {
  if (memoryBusy.value) return
  memoryBusy.value = true
  try {
    const res = await forgetAllMemories()
    if (res.status !== 'success') throw new Error('清除失败，请重试')
    memories.value = []
    memoryHasMore.value = false
    memoryNext.value = 0
    confirmAll.value = false
  } catch (e: any) {
    memoryError.value = e?.message || '清除失败'
  } finally {
    memoryBusy.value = false
  }
}

function formatDate(value?: string | null) {
  if (!value) return ''
  const d = new Date(value)
  return isNaN(d.getTime()) ? value : d.toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' })
}

// —— 退出 ——
async function onLogout() {
  await auth.logout()
  emit('logout')
  void router.push('/login')
}

const themeOptions: { value: ThemePref; label: string; icon: string }[] = [
  { value: 'light', label: '浅色', icon: 'sun' },
  { value: 'dark', label: '深色', icon: 'moon' },
  { value: 'system', label: '跟随系统', icon: 'monitor' },
]

onMounted(() => {
  void chat.loadConversations()
  void loadSchoolState()
  void nextTick(onScroll)
  // 从头像菜单直接定位到某节：跳过去；目标是长期记忆时顺带触发懒加载
  if (props.initialSection) {
    jump(props.initialSection)
    if (props.initialSection === 'sec-memory') void ensureMemories()
  }
})
onBeforeUnmount(() => {
  /* 无全局监听，占位以保持生命周期显式 */
})
</script>

<style scoped>
.profile {
  flex: 1;
  min-height: 0;
  display: flex;
  overflow: hidden;
}
.p-scroll {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
  padding: 0 0 64px;
}

/* —— 页头：色带 + 标题 + 身份标记 —— */
.p-head {
  padding: 0 40px;
}
.head-row {
  max-width: 1040px;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  padding-bottom: 18px;
  border-bottom: 1px solid var(--border-strong);
}
.head-row h1 {
  font-size: 24px;
  font-weight: 600;
  letter-spacing: -0.015em;
  line-height: 1.25;
}
.head-sub {
  margin-top: 4px;
  font-size: 13px;
  color: var(--text-muted);
}
.head-mark {
  font-size: 11px;
  letter-spacing: 0.1em;
  color: var(--seal);
  border: 1px solid var(--seal);
  border-radius: 4px;
  padding: 3px 8px;
  flex-shrink: 0;
}

/* —— 双栏 —— */
.p-body {
  max-width: 1040px;
  padding: 24px 40px 0;
  display: grid;
  grid-template-columns: 186px minmax(0, 1fr);
  gap: 40px;
  align-items: start;
}
.p-aside {
  position: sticky;
  top: 8px;
}
.id-card {
  padding-bottom: 16px;
  border-bottom: 1px solid var(--border);
}
/* 头像本身就是「更换头像」的入口：整块可点，悬停出现遮罩提示 */
.id-face {
  position: relative;
  width: 56px;
  height: 56px;
  padding: 0;
  border-radius: 14px;
  overflow: hidden;
  border: 1px solid var(--border-strong);
  display: grid;
  place-items: center;
  background: var(--accent-soft);
  cursor: pointer;
}
.id-face img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.id-initial {
  font-size: 20px;
  font-weight: 600;
  color: var(--accent-ink);
}
.id-face-mask {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  background: color-mix(in srgb, var(--text) 62%, transparent);
  color: #fff;
  font-size: 10px;
  letter-spacing: 0.04em;
  opacity: 0;
  transition: opacity var(--fast) var(--ease);
}
.id-face-mask em { font-style: normal; }
.id-face:hover .id-face-mask,
.id-face:focus-visible .id-face-mask { opacity: 1; }
.id-face:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.id-reset {
  margin-top: 8px;
  padding: 0;
  border: 0;
  background: none;
  color: var(--text-faint);
  font-size: 11px;
  cursor: pointer;
}
.id-reset:hover { color: var(--danger); text-decoration: underline; text-underline-offset: 3px; }

/* 行内图标按钮：把「修改」两个字换成可识别的编辑动作 */
.icon-btn {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: var(--surface);
  color: var(--text-muted);
  cursor: pointer;
  transition: color var(--fast) var(--ease), border-color var(--fast) var(--ease), background var(--fast) var(--ease);
}
.icon-btn:hover {
  color: var(--accent-ink);
  border-color: var(--accent-border);
  background: var(--accent-soft);
}
.icon-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

/* 编辑态的保存/取消：小实心按钮，比文字链更明确 */
.mini-btn {
  height: 26px;
  padding: 0 12px;
  border: 1px solid var(--brand-navy);
  border-radius: 7px;
  background: var(--brand-navy);
  color: #fff;
  font-size: 12px;
  cursor: pointer;
}
.mini-btn:hover { background: var(--brand-navy-hover); border-color: var(--brand-navy-hover); }
.mini-btn:disabled { opacity: 0.5; cursor: default; }
.mini-btn.ghost {
  background: transparent;
  color: var(--text-muted);
  border-color: var(--border);
}
.mini-btn.ghost:hover { background: var(--surface-2); color: var(--text); border-color: var(--border-strong); }
.mini-btn.danger {
  background: var(--danger);
  border-color: var(--danger);
}
.mini-btn.danger:hover { filter: brightness(0.94); }
.mini-btn.danger:disabled { opacity: 0.5; filter: none; cursor: default; }
.id-name {
  margin-top: 10px;
  font-size: 14px;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.id-sub {
  margin-top: 2px;
  font-size: 11px;
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}

/* 栏目条索引 */
.p-index {
  margin-top: 14px;
  display: grid;
  gap: 1px;
}
.index-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 38px;
  padding: 0 8px;
  border-radius: 8px;
  color: var(--text-muted);
  font-size: 13px;
  text-align: left;
}
.index-row:hover {
  background: var(--surface);
  color: var(--text);
}
.index-row.on {
  background: var(--surface);
  color: var(--accent-ink);
  font-weight: 500;
  box-shadow: 0 1px 2px rgba(16, 22, 51, 0.07);
}
.index-no {
  font-size: 10px;
  letter-spacing: 0.08em;
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
.index-row.on .index-no {
  color: var(--accent);
}
.index-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* —— 分区 —— */
.p-main {
  min-width: 0;
}
.p-sec {
  padding: 18px 20px 8px;
  border-radius: 12px;
  scroll-margin-top: 12px;
}
.p-sec + .p-sec {
  margin-top: 8px;
}
/* 分区淡彩：6% 浓度，只铺底色，不抢文字（颜色的第二层） */
.tint-blue {
  background: var(--tint-blue);
}
.school-off { color: var(--danger); }
.sec-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border);
}
.sec-head h2 {
  font-size: 15px;
  font-weight: 600;
  letter-spacing: -0.01em;
}
.row {
  display: grid;
  grid-template-columns: 96px minmax(0, 1fr);
  gap: 16px;
  padding: 13px 0;
  border-bottom: 1px solid var(--border);
  align-items: center;
}
.row-last {
  border-bottom: none;
}
.row-k {
  font-size: 12px;
  color: var(--text-faint);
  letter-spacing: 0.02em;
}
.row-v {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  min-width: 0;
}
.row-text {
  font-size: 14px;
  color: var(--text);
}
.row-count {
  font-size: 24px;
  font-weight: 500;
  line-height: 1;
  color: var(--data);
  letter-spacing: -0.02em;
}
.hint {
  font-size: 11px;
  color: var(--text-faint);
}
.link {
  font-size: 12px;
  color: var(--accent);
  text-decoration: none;
  padding: 4px 2px;
}
.link:hover {
  color: var(--accent-hover);
  text-decoration: underline;
  text-underline-offset: 3px;
}
.link.quiet {
  color: var(--text-faint);
}
.link.danger {
  color: var(--danger);
}
.inline-input {
  min-width: 180px;
  height: 32px;
  padding: 0 10px;
  font-size: 14px;
  color: var(--text);
  background: var(--surface);
  border: 1px solid var(--accent);
  border-radius: 8px;
  box-shadow: 0 0 0 3px var(--accent-soft);
}
.note {
  padding: 12px 0 10px;
  font-size: 12px;
  line-height: 1.75;
  color: var(--text-muted);
  max-width: 62ch;
}
.p-error {
  padding: 6px 0 10px;
  font-size: 12px;
  color: var(--danger);
}

/* —— 长期记忆 —— */
.sec-note {
  margin-left: auto;
  font-size: 11px;
  color: var(--text-faint);
}
.mem-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 0 4px;
  flex-wrap: wrap;
}
.mem-search {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 10px;
  min-width: 180px;
  flex: 1 1 200px;
  max-width: 320px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface-2);
  color: var(--text-faint);
  transition: border-color var(--fast) var(--ease), background var(--fast) var(--ease);
}
.mem-search:focus-within {
  border-color: var(--accent);
  background: var(--surface);
}
.mem-input {
  flex: 1;
  min-width: 0;
  border: 0;
  background: none;
  font-size: 13px;
  color: var(--text);
  outline: none;
}
.mem-kind { flex-shrink: 0; }
.mem-state {
  display: grid;
  gap: 8px;
  padding: 14px 0 12px;
}
.mem-skeleton {
  height: 44px;
  border-radius: 8px;
  background: linear-gradient(90deg, var(--surface-2) 25%, var(--surface) 50%, var(--surface-2) 75%);
  background-size: 200% 100%;
  animation: mem-shimmer 1.4s ease infinite;
}
@keyframes mem-shimmer {
  from { background-position: 200% 0; }
  to { background-position: -200% 0; }
}
.mem-empty {
  font-size: 13px;
  color: var(--text-muted);
  max-width: 46ch;
}
.mem-list {
  list-style: none;
  margin: 4px 0 0;
  padding: 0;
}
.mem-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 0;
  border-bottom: 1px solid var(--border);
}
.mem-row { flex: 1; min-width: 0; }
.mem-tags {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}
.tag {
  font-size: 10px;
  letter-spacing: 0.04em;
  padding: 2px 7px;
  border-radius: 999px;
  border: 1px solid var(--border);
  color: var(--text-muted);
  background: var(--surface-2);
}
.tag.status[data-status='active'] { color: var(--accent-ink); border-color: var(--accent-border); background: var(--accent-soft); }
.tag.status[data-status='disputed'] { color: var(--warn-ink, var(--danger)); border-color: color-mix(in srgb, var(--danger) 30%, transparent); background: color-mix(in srgb, var(--danger) 8%, transparent); }
.tag.status[data-status='expired'] { color: var(--text-faint); text-decoration: line-through; }
.mem-text {
  font-size: 14px;
  line-height: 1.6;
  color: var(--text);
  overflow-wrap: anywhere;
}
.mem-meta {
  margin-top: 4px;
  font-size: 11px;
  color: var(--text-faint);
}
.mem-del { flex-shrink: 0; opacity: 0; transition: opacity var(--fast) var(--ease); }
.mem-item:hover .mem-del,
.mem-item:focus-within .mem-del { opacity: 1; }
@media (pointer: coarse) {
  .mem-del { opacity: 1; }
}
.mem-confirm {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.mem-confirm-text { font-size: 13px; color: var(--text); }
.mem-more { padding: 10px 0 2px; text-align: center; }
.mem-danger {
  margin-top: 12px;
  padding: 10px 12px;
  border: 1px solid color-mix(in srgb, var(--danger) 28%, transparent);
  border-radius: 10px;
  background: color-mix(in srgb, var(--danger) 5%, transparent);
}
.mem-danger-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.mem-danger-text {
  flex: 1;
  min-width: 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-muted);
}
.mem-danger-text svg { color: var(--danger); flex-shrink: 0; }
.p-foot {
  margin-top: 20px;
  padding-left: 4px;
  font-size: 11px;
  color: var(--text-faint);
  letter-spacing: 0.03em;
}

/* 分段控件（主题三档） */
.seg {
  display: inline-flex;
  padding: 2px;
  border: 1px solid var(--border);
  border-radius: 9px;
  background: var(--surface-2);
}
.seg-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 30px;
  padding: 0 10px;
  border-radius: 7px;
  font-size: 12px;
  color: var(--text-muted);
}
.seg-btn:hover {
  color: var(--text);
}
.seg-btn.on {
  background: var(--surface);
  color: var(--accent-ink);
  font-weight: 500;
  box-shadow: 0 1px 2px rgba(16, 22, 51, 0.08);
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

/* 个人资料与对话区共用浅蓝底色和白色内容面。 */
.profile { background: var(--bg); }
.p-scroll { padding-top: 32px; }
.p-head, .p-body { max-width: 1120px; margin-inline: auto; }
.head-row { max-width: none; padding-bottom: 22px; }
.head-row h1 { font-size: 26px; }
.head-mark { color: var(--accent-ink); border-color: var(--accent-border); background: var(--accent-soft); border-radius: 999px; padding: 5px 10px; letter-spacing: 0; }
.p-body { grid-template-columns: 230px minmax(0, 1fr); gap: 24px; }
.id-card { padding: 26px 18px 20px; border: 1px solid var(--border); border-radius: 16px; background: var(--surface); text-align: center; }
.id-face { width: 76px; height: 76px; margin: auto; border-radius: 50%; }
.id-name { margin-top: 14px; font-size: 16px; font-weight: 600; }
.id-sub { margin-top: 5px; font-size: 12px; }
.p-index { padding: 8px; border: 1px solid var(--border); border-radius: 14px; background: var(--surface); }
.index-row.on { background: var(--accent-soft); box-shadow: none; }
.p-sec { padding: 20px 24px 8px; background: var(--surface); border: 1px solid var(--border); border-radius: 16px; }
.p-sec + .p-sec { margin-top: 12px; }
.sec-head { align-items: center; }
.row-count { font-size: 18px; color: var(--accent-ink); }
.inline-input { max-width: 100%; }
/* 嵌入弹窗：保持与整页一致的双栏档案版式；紧凑项只调页头，
   窄屏折叠交给下方 880px 媒体查询（弹窗在窄屏下接近全宽）。 */
.profile--embedded .p-scroll { padding-top: 24px; }
.profile--embedded .p-head, .profile--embedded .p-body { padding-left: 24px; padding-right: 24px; }
.profile--embedded .head-row { padding-right: 48px; }
.profile--embedded .head-row h1 { font-size: 22px; }
.profile--embedded .head-mark { display: none; }

@media (max-width: 880px) {
  .p-head,
  .p-body {
    padding-left: 20px;
    padding-right: 20px;
  }
  .p-body {
    grid-template-columns: minmax(0, 1fr);
    gap: 20px;
  }
  .p-aside {
    position: static;
  }
  .p-index {
    display: flex;
    overflow-x: auto;
    gap: 6px;
  }
  .p-scroll { padding-top: 20px; }
  .id-card { padding: 20px; }
  .p-sec { padding: 18px 16px 8px; }
  .index-row { min-height: 44px; }
  .index-row {
    flex-shrink: 0;
    border: 1px solid var(--border);
  }
  .row {
    grid-template-columns: minmax(0, 1fr);
    gap: 6px;
    align-items: start;
  }
}
</style>
