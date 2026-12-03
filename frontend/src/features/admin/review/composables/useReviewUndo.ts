import { computed, ref, type Ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  decide as apiDecide,
  type QueueItem,
  type ReviewAction,
  type ReviewScope,
} from '@/features/admin/review/api'

/** 裁决附带字段：correct 用 field/value，reject 用 reason，批量正确按内容哈希 */
export interface DecidePayload {
  field?: string
  value?: number | string
  reason?: string
  byContentHash?: boolean
}

/** 一次「已从列表乐观移除、尚未落库」的裁决 */
interface Pending {
  id: number
  action: ReviewAction
  items: QueueItem[]
  /** 移除前在 items 里的位置，撤销时原位插回 */
  spots: number[]
  payload: DecidePayload
  timer: number
  deadline: number
  label: string
}

const UNDO_MS = 5000

/**
 * 审核台的「乐观移除 + 后悔窗」：裁决先在本地移除并开始倒计时，
 * 超时（或离开页签）才真正请求后端；期间可一键撤销、原位插回。
 * 状态仍归本 composable 所有，父组件只负责把结果渲染出去。
 */
export function useReviewUndo(opts: {
  /** 当前队列（会被乐观移除与撤销插回） */
  items: Ref<QueueItem[]>
  /** 当前光标位置，移除后夹紧到合法范围 */
  idx: Ref<number>
  /** 移除后可见队列长度（需读父组件的 filteredItems，故用取值函数） */
  filteredLen: () => number
  /** 当前裁决 scope，项内未带 scope 时兜底 */
  scope: Ref<ReviewScope>
  sessionReviewed: Ref<number>
  /** 落库成功后刷新资产清单（父组件持有请求） */
  reload: () => void
}) {
  const { t } = useI18n()
  const pendings = ref<Pending[]>([])
  const now = ref(Date.now())
  let ticker = 0
  let pendingSeq = 0

  const latestPending = computed(() => pendings.value[pendings.value.length - 1] ?? null)
  const pendingPct = computed(() => {
    const p = latestPending.value
    return p ? Math.max(0, Math.min(100, (p.deadline - now.value) / UNDO_MS * 100)) : 0
  })

  function ensureTicker() {
    if (!ticker) ticker = window.setInterval(() => { now.value = Date.now() }, 200)
  }
  function stopTickerIfIdle() {
    if (!pendings.value.length && ticker) { clearInterval(ticker); ticker = 0 }
  }

  const itemKey = (it: QueueItem) => it.pk != null ? `pk:${it.pk}` : `sha:${it.chunk_sha256}`

  function restoreItems(p: Pending) {
    const arr = [...opts.items.value]
    const existing = new Set(arr.map(itemKey))
    p.items.forEach((it, i) => {
      if (existing.has(itemKey(it))) return
      arr.splice(Math.min(p.spots[i], arr.length), 0, it)
      existing.add(itemKey(it))
    })
    opts.items.value = arr
  }

  async function commitPending(p: Pending) {
    pendings.value = pendings.value.filter((x) => x.id !== p.id)
    stopTickerIfIdle()
    try {
      await apiDecide({
        scope: p.items[0]?.scope ?? opts.scope.value,
        action: p.action,
        items: p.items,
        field: p.payload.field,
        value: p.payload.value,
        reason: p.payload.reason,
        by_content_hash: p.payload.byContentHash,
      })
      opts.sessionReviewed.value += p.items.length
      opts.reload()
    } catch (e) {
      restoreItems(p)
      window.alert(e instanceof Error ? e.message : t('adminReview.error.decideRestore'))
    }
  }

  /** 乐观移除 + 5 秒后悔窗；超时或离开页签时真正落库。 */
  function scheduleCommit(
    action: ReviewAction, targets: QueueItem[], payload: DecidePayload, label: string,
  ) {
    if (!targets.length) return
    const set = new Set(targets.map(itemKey))
    const spots = targets.map((x) => opts.items.value.findIndex((it) => itemKey(it) === itemKey(x)))
    opts.items.value = opts.items.value.filter((it) => !set.has(itemKey(it)))
    opts.idx.value = Math.max(0, Math.min(opts.idx.value, opts.filteredLen() - 1))
    const p: Pending = {
      id: ++pendingSeq, action, items: targets, spots, payload,
      timer: 0, deadline: Date.now() + UNDO_MS, label,
    }
    p.timer = window.setTimeout(() => { void commitPending(p) }, UNDO_MS)
    pendings.value.push(p)
    ensureTicker()
  }

  function undoLast() {
    const p = pendings.value.pop()
    if (!p) return
    clearTimeout(p.timer)
    restoreItems(p)
    stopTickerIfIdle()
  }

  /** 离开页签/卸载：未超时的裁决立即落库，不丢决定。 */
  function flushPendings() {
    const list = [...pendings.value]
    pendings.value = []
    for (const p of list) {
      clearTimeout(p.timer)
      void commitPending(p)
    }
    stopTickerIfIdle()
  }

  return { pendings, latestPending, pendingPct, scheduleCommit, undoLast, flushPendings, itemKey }
}
