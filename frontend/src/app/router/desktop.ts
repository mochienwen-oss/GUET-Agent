import { createRouter, createWebHashHistory, START_LOCATION, type RouteRecordRaw } from 'vue-router'
import { campusScope, initializeCampus } from '@/features/campus-desktop/runtime'
import { desktopPanel, inboxLink, loginReturnLocation } from '@/features/campus-desktop/desktop-panels'

const campusServices = () => import('@/features/campus-desktop/CampusServices.vue')
const routes: RouteRecordRaw[] = [
  {
    path: '/', name: 'campus-chat',
    component: () => import('@/features/campus-desktop/CampusChatPage.vue'),
    children: [
      { path: '/login', name: 'campus-login', props: { embedded: true }, component: () => import('@/features/campus-desktop/CampusLoginPage.vue') },
      { path: '/schedule', name: 'campus-schedule', component: () => import('@/features/campus-desktop/CampusSchedulePage.vue') },
      { path: '/email', name: 'campus-email', component: campusServices },
      { path: '/profile', name: 'campus-profile', component: () => import('@/features/campus-desktop/CampusProfilePage.vue') },
    ],
  },
  { path: '/notifications', redirect: () => inboxLink('notifications') },
  { path: '/todos', redirect: () => inboxLink('todos') },
  { path: '/classrooms', redirect: { name: 'campus-chat' } },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]
const router = createRouter({ history: createWebHashHistory(), routes })
router.beforeEach(async (to, from) => {
  // Initial launch always shows a usable home. An explicit action can open the
  // login form during this process and return only to a known desktop panel.
  await initializeCampus()
  if (to.name === 'campus-login') {
    if (from === START_LOCATION) return { name: 'campus-chat', replace: true }
    if (campusScope.value === 'school') {
      return { ...router.resolve(loginReturnLocation(to.query.from)), replace: true }
    }
  }
  return true
})
router.afterEach((to, _from, failure) => {
  if (!failure) document.title = (to.name === 'campus-login' ? '校园登录' : desktopPanel(to.name).label) + ' | SAI'
})
export default router
