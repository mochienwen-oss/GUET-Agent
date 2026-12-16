// features/portal/store.ts —— 公告与待办的实时同步（推，不轮询）
//
// 传输事实（见 docs/frontend/10-portal-tronclass-crawl.md）：
//   学校门户自己用 Atmosphere pub/sub 推送「有变化」的信号，消息体不带内容；
//   本项目后端起一条 WebSocket 订阅它，再转成本项目的 SSE（/api/portal/stream）。
//   所以前端只挂一条 EventSource：收到事件就重拉一次只读接口，**没有定时器**。
//
// 三条边界：
//   · 只读：永远不调用学校侧的「标记已读」接口；
//   · 单人一份连接：订阅者归零时后端主动断开，前端离开外壳就断开；
//   · 会话失效是常态路径（学校票据不会静默续期）：显示「去登录」，不无限重连。
import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'
import { useAuthStore } from '@/stores/auth'
import {
  fetchOverview,
  refreshOverview,
  startPortalMfa,
  verifyPortalMfa,
  type PortalMfaStart,
  type PortalOverview,
} from '@/features/campus/portal/api'

const SEEN_KEY = 'portal_seen_at'
/** 后端把「学校会话缺失 / 过期」写成中文回包；这是前端唯一需要看文案分支的地方。 */
const NEEDS_LOGIN = /登录|会话|login|session/i
/**
 * 教学平台被学校设为「需要多因子认证」时的回包。这一条必须排在 NEEDS_LOGIN
 * 之前判：它不是会话失效，重新登录学校账号也过不去，只能补一次动态码。
 */
const NEEDS_MFA = /二次认证|多因子/

export type StreamState = 'idle' | 'connecting' | 'live' | 'offline' | 'expired'

export const usePortalStore = defineStore('portal', () => {
  const auth = useAuthStore()

  const overview = ref<PortalOverview | null>(null)
  const loading = ref(false)
  /** '' | 'needLogin' | 'needMfa' | 'network' —— 存 key，不存文案。 */
  const error = ref<'' | 'needLogin' | 'needMfa' | 'network'>('')
  const streamState = ref<StreamState>('idle')
  const lastSync = ref(0)
  /** 自增信号：外壳判定「该弹了」时 +1，铃铛收到就展开面板（autoOpened 保证一个会话只弹一次）。 */
  const autoOpenRequest = ref(0)
  let autoOpened = false
  /** 上次看过面板的时间戳：比它新的条目算「新提醒」。 */
  const seenAt = ref(0)

  let source: EventSource | null = null
  let reloadTimer = 0
  let failures = 0
  let queued = false
  let unwatch: (() => void) | null = null
  let inFlight: Promise<void> | undefined
  let entry = 0
  let requests = new AbortController()

  const todos = computed(() => overview.value?.todos ?? [])
  const bulletins = computed(() => overview.value?.bulletins ?? [])

  /** 还没到截止时间的待办才值得计数（过期条目留在列表里，但不再催）。 */
  const pendingTodos = computed(() => {
    const now = Date.now()
    return todos.value.filter((item) => {
      const due = item.due ? new Date(item.due).getTime() : Number.NaN
      return Number.isNaN(due) || due >= now
    })
  })

  /** 上次查看之后发布的公告。 */
  const freshBulletins = computed(() => bulletins.value.filter((item) => {
    const at = item.at ? new Date(item.at).getTime() : 0
    return at > seenAt.value
  }))

  const badge = computed(() => pendingTodos.value.length + freshBulletins.value.length)

  /**
   * 进首页时请求自动展开一次面板。
   * 只在「有比 seenAt 更新的公告」且本会话还没弹过时才发信号：
   * 关面板会 markSeen，所以弹一次之后条件自然不再成立，不需要额外计时器。
   */
  function requestAutoOpen() {
    if (autoOpened) return
    if (error.value === 'needLogin' || error.value === 'needMfa') return
    if (!freshBulletins.value.length) return
    autoOpened = true
    autoOpenRequest.value += 1
  }

  function seenKey() {
    if (auth.sessionMarker === 'preview') return SEEN_KEY + ':preview'
    return auth.sessionMarker && auth.user ? SEEN_KEY + ':' + auth.user.id : ''
  }

  function markSeen() {
    const key = seenKey()
    if (!key) return
    // 用户已经看过了：把自动弹窗的闩重新挂上，
    // 下一次「有新公告」还能再弹一次（此时 freshBulletins 已清零，不会原地重弹）。
    autoOpened = false
    seenAt.value = Date.now()
    try { localStorage.setItem(key, String(seenAt.value)) } catch { /* 隐私模式写入失败不影响计数 */ }
  }

  /** 重拉一次只读数据。并发时只记一个「待补拉」，避免同一刻打三次学校接口。 */
  async function fetchData(refresh: boolean, requestEntry: number) {
    loading.value = true
    try {
      const signal = requests.signal
      const data = await (refresh ? refreshOverview(signal) : fetchOverview(signal))
      if (requestEntry !== entry) return
      overview.value = data
      error.value = ''
      lastSync.value = Date.now()
    } catch (err) {
      if (requestEntry !== entry) return
      const message = (err as Error)?.message || ''
      // 顺序有意义：二次认证的回包里也可能出现「登录」，必须先判 MFA。
      error.value = NEEDS_MFA.test(message) ? 'needMfa'
        : NEEDS_LOGIN.test(message) ? 'needLogin'
        : 'network'
      // 只有「学校会话真失效」才把通道标成过期；等验证码期间通道还是好的。
      if (error.value === 'needLogin') streamState.value = 'expired'
    } finally {
      if (requestEntry === entry) {
        loading.value = false
        inFlight = undefined
        if (queued) {
          queued = false
          schedule(800)
        }
      }
    }
  }

  async function reload(refresh = false) {
    if (!auth.sessionMarker) return
    const requestEntry = entry
    while (inFlight) {
      if (!refresh) { queued = true; return inFlight }
      await inFlight
      if (requestEntry !== entry) return
    }
    inFlight = fetchData(refresh, requestEntry)
    await inFlight
  }

  function schedule(delay = 400) {
    const requestEntry = entry
    window.clearTimeout(reloadTimer)
    reloadTimer = window.setTimeout(() => {
      if (requestEntry === entry) void reload()
    }, delay)
  }

  function connect() {
    if (auth.sessionMarker === 'preview') { streamState.value = 'live'; return }
    if (source || !auth.sessionMarker) return
    failures = 0
    streamState.value = 'connecting'
    const stream = new EventSource('/api/portal/stream')
    source = stream

    stream.addEventListener('open', () => {
      if (source === stream) failures = 0
    })

    // 后端所有事件都挂在 portal 这一个事件名下，用 data.kind 区分类型。
    stream.addEventListener('portal', (event) => {
      if (source !== stream) return
      let message: { kind?: string; state?: string }
      try { message = JSON.parse((event as MessageEvent).data) } catch { return }
      if (message.kind === 'expired' || message.state === 'expired') {
        streamState.value = 'expired'
        error.value = 'needLogin'
        disconnect()
        return
      }
      if (message.kind === 'status') {
        if (message.state === 'live') {
          if (streamState.value !== 'live') schedule()
          streamState.value = 'live'
        } else {
          streamState.value = message.state === 'retry' ? 'offline' : 'connecting'
        }
        return
      }
      // resync = 断线期间可能漏了事件，立刻补拉；普通事件稍微延后合并抖动。
      if (message.kind === 'resync') schedule(0)
      if (message.kind === 'portal') schedule()
    })

    stream.addEventListener('error', () => {
      if (source !== stream) return
      failures += 1
      // EventSource 自带重连；连续失败 5 次（多为会话失效）就停，避免无意义打点。
      if (failures >= 5 || stream.readyState === EventSource.CLOSED) disconnect()
      streamState.value = 'offline'
    })
  }

  function disconnect() {
    if (source) {
      source.close()
      source = null
    }
    window.clearTimeout(reloadTimer)
    if (streamState.value !== 'expired') streamState.value = 'idle'
  }

  /**
   * 「先问数据，再连通道」。
   *
   * ★ 学校会话缺失时直接开 SSE 只会拿到 428（EventSource 读不到响应体），
   *   界面就卡在「重连中…／未连接」——用户看到的是一句没有信息量的连接故障，
   *   而不是「去登录学校账号 / 补一次动态码」。所以顺序固定：先 reload，
   *   成功才连通道；失败就把通道标成对应状态，把原因留给面板上的提示说。
   */
  async function sync(refresh = false) {
    const requestEntry = entry
    await reload(refresh)
    if (requestEntry !== entry || !unwatch) return
    if (!error.value) {
      connect()
      return
    }
    // 先断开再标状态：disconnect() 会把非 expired 的状态归位成 idle。
    disconnect()
    streamState.value = error.value === 'needLogin' ? 'expired' : 'idle'
  }

  /** 进入应用外壳时调用：有登录会话就同步一次（reload + connect）。 */
  function invalidateRequests() {
    entry += 1
    requests.abort()
    requests = new AbortController()
    inFlight = undefined
    loading.value = false
    queued = false
    disconnect()
  }

  watch(() => auth.sessionMarker, () => {
    invalidateRequests()
    overview.value = null
    error.value = ''
    lastSync.value = 0
    streamState.value = 'idle'
    autoOpened = false
    const key = seenKey()
    seenAt.value = 0
    try { if (key) seenAt.value = Number(localStorage.getItem(key) || 0) } catch { /* Storage unavailable. */ }
  }, { immediate: true, flush: 'sync' })

  function start(prepareEntry: () => Promise<void>) {
    if (unwatch) return
    unwatch = watch(() => auth.sessionMarker, async (marker) => {
      if (!marker) return
      const requestEntry = entry
      const campusEntry = marker !== 'preview' && !auth.isAdmin
      if (campusEntry) await prepareEntry()
      if (requestEntry === entry) await sync(campusEntry)
    }, { immediate: true })
  }

  function stop() {
    unwatch?.()
    unwatch = null
    invalidateRequests()
  }

  /**
   * 补一次教学平台二次认证（学校把教学平台设成需要多因子认证时）。
   *
   * ★ 只在 needMfa 时由对话框调用：发码 → 用户回填 → 学校记住本设备，之后就和平常
   *   一样静默换票。验证码本身不经过 store，也不落任何本地存储。
   */
  async function currentMfa<T>(request: (signal: AbortSignal) => Promise<T>): Promise<T | null> {
    if (!auth.sessionMarker) return null
    const requestEntry = entry
    try {
      const result = await request(requests.signal)
      return requestEntry === entry ? result : null
    } catch (error) {
      if (requestEntry === entry) throw error
      return null
    }
  }

  function startMfa(): Promise<PortalMfaStart | null> {
    return currentMfa(startPortalMfa)
  }

  /** 回填验证码：通过后后端已经清掉旧换票结果，这里立刻重拉一次数据并重连通道。 */
  async function verifyMfa(code: string) {
    const requestEntry = entry
    const result = await currentMfa(signal => verifyPortalMfa(code, signal))
    if (requestEntry !== entry || !result) return null
    error.value = ''
    await reload()
    if (requestEntry !== entry) return null
    if (!error.value) connect()
    return result
  }

  return { overview, todos, bulletins, pendingTodos, freshBulletins, badge, loading, error,
    streamState, lastSync, seenAt, autoOpenRequest, markSeen, requestAutoOpen,
    reload, sync, connect, disconnect, start, stop, startMfa, verifyMfa }
})
