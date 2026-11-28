import type { RouteRecordRaw } from 'vue-router'

/**
 * 路由表：一律**懒加载**（除登录页外的页面首次访问时才下载）。
 *
 * meta 约定：
 *   public   —— 未登录可访问（只有登录页）
 *   admin    —— 需要管理员角色
 *   titleKey —— i18n key，guards 里据此设置 document.title
 */
export const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/pages/auth/LoginPage.vue'),
    meta: { public: true, titleKey: 'common.nav.login' },
  },
  {
    path: '/',
    component: () => import('@/layouts/AppLayout.vue'),
    children: [
      {
        path: '',
        name: 'chat',
        component: () => import('@/pages/chat/ChatPage.vue'),
        meta: { titleKey: 'common.nav.chat' },
      },
      {
        path: 'presentations/:taskId?',
        name: 'presentations',
        component: () => import('@/pages/presentations/PresentationsPage.vue'),
        meta: { titleKey: 'common.nav.presentations' },
      },
      {
        path: 'profile',
        name: 'profile',
        component: () => import('@/pages/profile/ProfilePage.vue'),
        meta: { titleKey: 'common.nav.profile' },
      },
      {
        path: 'admin',
        name: 'admin',
        component: () => import('@/pages/admin/AdminPage.vue'),
        meta: { titleKey: 'common.nav.admin', admin: true },
      },
    ],
  },
  // 未知路径回首页：旧链接（如 /chat）不该白屏。
  { path: '/:pathMatch(.*)*', redirect: '/' },
]
