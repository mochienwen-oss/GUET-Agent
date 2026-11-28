// stores/ui.ts —— 全局界面状态：toast 队列、左目录栏折叠、以及顶栏灵动课表/待办浮层。
//
// ★ 只放「跨页面的界面状态」。业务数据一律在 features/<域>/store.ts。
import { defineStore } from 'pinia'

export type ToastTone = 'info' | 'success' | 'error'
export type CampusSheetTab = 'today' | 'week' | 'portal'

export interface Toast {
  id: number
  text: string
  tone: ToastTone
}

let seq = 0

export const useUiStore = defineStore('ui', {
  state: () => ({
    toasts: [] as Toast[],
    /** 桌面端左目录栏是否折叠（持久化）；与移动端抽屉独立。 */
    sidebarCollapsed: localStorage.getItem('sidebar_collapsed') === '1',
    mobileNavOpen: false,
    /** 灵动课表/待办统合弹层开关（桌面右上角轻气泡，移动端可拖拽底部抽屉）。 */
    campusSheetOpen: false,
    /** 当前激活分段：今日课程 / 全周矩阵 / 校园待办。 */
    campusSheetTab: 'today' as CampusSheetTab,
  }),
  actions: {
    toast(text: string, tone: ToastTone = 'info', timeout = 2600) {
      const id = ++seq
      this.toasts.push({ id, text, tone })
      // 同屏最多 3 条：再多的反馈用户也读不过来，挤掉最早的。
      if (this.toasts.length > 3) this.toasts.splice(0, this.toasts.length - 3)
      window.setTimeout(() => this.dismiss(id), timeout)
      return id
    },
    success(text: string) {
      return this.toast(text, 'success')
    },
    error(text: string) {
      return this.toast(text, 'error', 3600)
    },
    dismiss(id: number) {
      const index = this.toasts.findIndex((t) => t.id === id)
      if (index >= 0) this.toasts.splice(index, 1)
    },
    toggleSidebar() {
      this.sidebarCollapsed = !this.sidebarCollapsed
      localStorage.setItem('sidebar_collapsed', this.sidebarCollapsed ? '1' : '0')
    },
    setMobileNav(open: boolean) {
      this.mobileNavOpen = open
    },
    openCampusSheet(tab: CampusSheetTab = 'today') {
      this.campusSheetTab = tab
      this.campusSheetOpen = true
    },
    toggleCampusSheet(tab: CampusSheetTab = 'today') {
      if (this.campusSheetOpen && this.campusSheetTab === tab) {
        this.campusSheetOpen = false
      } else {
        this.campusSheetTab = tab
        this.campusSheetOpen = true
      }
    },
    closeCampusSheet() {
      this.campusSheetOpen = false
    },
  },
})
