import type { RouteLocationRaw } from 'vue-router'

export const desktopPanels = [
  { name: 'campus-chat', path: '/', label: '校园问答', icon: 'chat' },
  { name: 'campus-schedule', path: '/schedule', label: '本学期课表', icon: 'calendar' },
  { name: 'campus-email', path: '/email', label: '邮件通知与发送', icon: 'send' },
  { name: 'campus-profile', path: '/profile', label: '个人中心', icon: 'user' },
] as const
export type DesktopPanel = typeof desktopPanels[number]
export type InboxTab = 'notifications' | 'todos'

export function desktopPanel(name: unknown): DesktopPanel {
  return desktopPanels.find(panel => panel.name === name) ?? desktopPanels[0]
}
export function inboxTab(value: unknown): InboxTab | undefined {
  return value === 'notifications' || value === 'todos' ? value : undefined
}
export function inboxLink(value: InboxTab): RouteLocationRaw {
  return { name: 'campus-chat', query: { inbox: value } }
}
export function loginReturnPanel(from: unknown): DesktopPanel {
  return typeof from === 'string' ? desktopPanels.find(panel => panel.path.slice(1) === from) ?? desktopPanels[0] : desktopPanels[0]
}
export function loginReturnInbox(from: unknown): InboxTab|undefined {
  if(from==='bell-todos'||from==='todos')return 'todos'
  if(from==='bell-notifications'||from==='notifications')return 'notifications'
}
export function loginReturnLocation(from: unknown):RouteLocationRaw {
  const tab=loginReturnInbox(from)
  return tab?inboxLink(tab):{name:loginReturnPanel(from).name}
}
export function desktopLogin(panel: DesktopPanel): RouteLocationRaw {
  return { name: 'campus-login', query: panel.path === '/' ? {} : { from: panel.path.slice(1) } }
}
export function desktopInboxLogin(value:InboxTab):RouteLocationRaw {
  return {name:'campus-login',query:{from:'bell-'+value}}
}
