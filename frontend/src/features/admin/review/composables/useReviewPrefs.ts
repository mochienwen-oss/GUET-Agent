import { watch, type Ref } from 'vue'
import type { ContentType } from '@/features/admin/review/api'

/** 审核台当前选择：一份预备文件，或一个已入库资产（方案 / 语料） */
export type ReviewSelection =
  | { kind: 'staging'; key: string }
  | { kind: 'plan' | 'corpus'; id: number }

const PREFS_KEY = 'guet-review-wb-prefs'

/**
 * 会话偏好持久化：上次审到哪、用什么视图/过滤，刷新后原样恢复。
 * 读取时逐字段校验，写入失败（隐私模式）静默忽略，不打扰审核。
 */
export function useReviewPrefs(opts: {
  selected: Ref<ReviewSelection | null>
  filterKind: Ref<string>
  viewMode: Ref<'cards' | 'groups'>
  contentType: Ref<'' | ContentType>
}) {
  function loadPrefs() {
    try {
      const raw = localStorage.getItem(PREFS_KEY)
      if (!raw) return
      const p = JSON.parse(raw) as Record<string, unknown>
      if (p.viewMode === 'cards' || p.viewMode === 'groups') opts.viewMode.value = p.viewMode
      if (typeof p.filterKind === 'string') opts.filterKind.value = p.filterKind
      if (p.contentType === 'table' || p.contentType === 'text' || p.contentType === 'image') {
        opts.contentType.value = p.contentType
      }
      const sel = p.sel as ReviewSelection | undefined
      if (sel && (sel.kind === 'staging' ? typeof sel.key === 'string' : typeof sel.id === 'number')) {
        opts.selected.value = sel
      }
    } catch { /* 损坏的偏好直接忽略，用默认值 */ }
  }
  watch([opts.selected, opts.filterKind, opts.viewMode, opts.contentType], () => {
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify({
        sel: opts.selected.value, filterKind: opts.filterKind.value,
        viewMode: opts.viewMode.value, contentType: opts.contentType.value,
      }))
    } catch { /* 隐私模式等写不进去也不影响审核 */ }
  })
  return { loadPrefs }
}
