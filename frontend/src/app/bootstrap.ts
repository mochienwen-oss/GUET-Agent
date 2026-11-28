import type { App } from 'vue'
import { createPinia } from 'pinia'
import router from './router'
import { installI18n } from './plugins/i18n'
import { installElement } from './plugins/element'
import { useThemeStore } from '@/stores/theme'
import { initDevMock } from '@/mock/devMock'
import { installCampus } from '@/features/campus/store'

/**
 * 应用装配顺序是有理由的，改动前先读这里：
 *
 * 1. pinia 必须最先装 —— 后面的 store 初始化都依赖它；
 * 2. 主题要尽早应用（在任何页面渲染前），否则深色用户会看到一帧白屏；
 * 3. i18n 在路由守卫之前装 —— 守卫里要用 i18n.t 设置 document.title；
 * 4. Element Plus 白名单最后装，它只影响模板解析，不影响上面三步；
 * 5. devMock 与校园服务的初始化放在最后：它们是副作用（读写 localStorage、
 *    起 watch），失败也不应该阻止应用挂载。
 */
export function bootstrap(app: App) {
  const pinia = createPinia()
  app.use(pinia)

  useThemeStore(pinia).init()

  installI18n(app)
  installElement(app)
  app.use(router)

  initDevMock()
  installCampus(pinia)

  app.mount('#app')
}
