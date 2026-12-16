import { createApp } from 'vue'
import CampusDesktopApp from './features/campus-desktop/CampusDesktopApp.vue'
import { createI18n } from 'vue-i18n'
import router from './app/router/desktop'
import auth from './features/auth/locales/zh-CN'
import common from './locales/zh-CN/common'
import campus from './features/campus/locales/zh-CN'
import chat from './features/chat/locales/zh-CN'
import portal from './features/campus/portal/locales/zh-CN'
import './styles/index.css'
import './features/campus-desktop/desktop-controls.css'
import { bindDesktopActionMotion } from './features/campus-desktop/desktop-motion'

document.body.setAttribute('data-campus-desktop', '')
bindDesktopActionMotion()
const root = document.documentElement
root.lang = 'zh-CN'
root.dataset.theme = 'light'
root.style.colorScheme = 'light'
if (window.location.protocol === 'guet:') {
  try { localStorage.removeItem('theme') } catch { /* storage may be unavailable */ }
}

// Shared campus copy; the Electron renderer has no browser app entry.
const i18n = createI18n({
  legacy: false, locale: 'zh-CN', fallbackLocale: 'zh-CN', messages: { 'zh-CN': { auth, common, campus, portal, chat:{campus:chat.campus} } },
})
createApp(CampusDesktopApp).use(i18n).use(router).mount('#app')
