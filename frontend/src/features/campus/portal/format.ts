// features/portal/format.ts —— 门户条目的时间格式化
//
// 后端回的一律是 UTC ISO 字符串；这里只负责转本地时间，以及「今天 / 明天 / 昨天」
// 这类相对日。相对日的**文案**由组件从 locales 取 —— locale 切换时视图要跟着变，
// 所以不能在这里写死中文。

const pad = (value: number) => String(value).padStart(2, '0')

export function parseAt(value?: string | null): Date | null {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** 与今天相差的日历天数；只在 -1 / 0 / 1 时有相对说法，其余返回 null。 */
export function dayOffset(date: Date, now = new Date()): number | null {
  const left = new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
  const right = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const days = Math.round((left - right) / 86_400_000)
  return Math.abs(days) <= 1 ? days : null
}

export function clockText(date: Date): string {
  return pad(date.getHours()) + ':' + pad(date.getMinutes())
}

export function dateText(date: Date): string {
  return pad(date.getMonth() + 1) + '-' + pad(date.getDate())
}

/** 已过截止时间。 */
export function isOverdue(value?: string | null): boolean {
  const date = parseAt(value)
  return !!date && date.getTime() < Date.now()
}

/** 24 小时内截止 —— 值得在条目上标一笔。 */
export function isSoon(value?: string | null): boolean {
  const date = parseAt(value)
  if (!date) return false
  const left = date.getTime() - Date.now()
  return left >= 0 && left <= 86_400_000
}
