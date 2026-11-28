import { createI18n } from 'vue-i18n'
import zhCN from './zh-CN'
import enUS from './en-US'
import type { Locale } from './types'

export const SUPPORTED_LOCALES: Locale[] = ['zh-CN', 'en-US']
const LOCALE_KEY = 'locale'

/** 首选语言：用户显式选择 > 浏览器语言 > 中文（非浏览器环境直接退回中文）。 */
export function initialLocale(): Locale {
  if (typeof localStorage !== 'undefined') {
    const saved = localStorage.getItem(LOCALE_KEY)
    if (saved && SUPPORTED_LOCALES.includes(saved as Locale)) return saved as Locale
  }
  const language = typeof navigator === 'undefined' ? '' : navigator.language ?? ''
  return language.toLowerCase().startsWith('en') ? 'en-US' : 'zh-CN'
}

export const i18n = createI18n({
  legacy: false,
  // 模板里直接用 $t('...')，避免每个 SFC 都注入 t 并与 v-for 变量名撞名。
  globalInjection: true,
  locale: initialLocale(),
  fallbackLocale: 'zh-CN',
  messages: { 'zh-CN': zhCN, 'en-US': enUS },
})

/** 切换语言：持久化 + 同步 <html lang>（读屏与断词都依赖它）。 */
export function setLocale(locale: Locale) {
  i18n.global.locale.value = locale
  if (typeof localStorage !== 'undefined') localStorage.setItem(LOCALE_KEY, locale)
  if (typeof document !== 'undefined') document.documentElement.setAttribute('lang', locale)
}

export function currentLocale(): Locale {
  return i18n.global.locale.value as Locale
}

/** 脚本域取词（Pinia store、工具函数等拿不到 useI18n 的场景）。 */
export const t = (key: string, named?: Record<string, unknown>): string =>
  named ? i18n.global.t(key, named) : i18n.global.t(key)

export { zhCN, enUS }
export type { MessageSchema, Locale } from './types'
