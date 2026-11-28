import type { Router } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { i18n } from '@/locales'

export function installGuards(router: Router) {
  router.beforeEach(async (to) => {
    const auth = useAuthStore()
    // 每次导航都尝试恢复会话（restore 内部用 restored 标记只跑一次），
    // 这样刷新之后的深链接也能拿到 csrf_token 与用户信息。
    await auth.restore()

    if (to.meta.public) {
      // 已登录再访问登录页：直接回首页，避免出现「登录了还停在登录页」。
      return auth.isLoggedIn ? { name: 'chat' } : true
    }
    if (!auth.isLoggedIn) {
      return { name: 'login', query: { redirect: to.fullPath } }
    }
    if (to.meta.admin && !auth.isAdmin) {
      return { name: 'chat' }
    }
    return true
  })

  router.afterEach((to) => {
    const key = to.meta.titleKey as string | undefined
    const appName = i18n.global.t('common.app.name')
    document.title = key ? i18n.global.t(key) + ' · ' + appName : appName
  })
}
