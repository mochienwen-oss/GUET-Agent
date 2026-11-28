import type { App } from 'vue'
import { i18n, initialLocale } from '@/locales'

/**
 * 安装 i18n 并同步 <html lang>。
 * ★ lang 属性不是装饰：读屏软件用它选发音，浏览器用它断词与标点渲染。
 *   语言文件切换时（stores 或偏好页）必须同步更新，所以这里只在启动时给初值，
 *   真正的同步逻辑在 locales/index.ts 的 setLocale()。
 */
export function installI18n(app: App) {
  app.use(i18n)
  document.documentElement.setAttribute('lang', initialLocale())
}
