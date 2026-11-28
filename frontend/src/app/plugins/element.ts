import type { App } from 'vue'
// 直接从组件子路径导入，而不是 'element-plus' 桶：桶会把整套组件挂着
// install 一起带进包（~920KB），子路径只带这一件。
import { ElConfigProvider } from 'element-plus/es/components/config-provider/index'

/**
 * Element Plus 接入策略：**白名单注册**（见 docs/frontend/02-tech-stack.md）。
 *
 * 只注册「行为复杂、自己写不划算」的组件。视觉基础件（按钮/输入框/标签/
 * 卡片/空状态/骨架屏/提示条/对话框/抽屉/表格/分页）一律用 components/ui 的
 * 自研版本 —— 它们必须由 token 决定长相，EP 的视觉语言会与 01-visual-language
 * 打架。
 *
 * ★ 当前白名单只剩 ElConfigProvider：它不渲染任何视觉，只负责把
 *   locale / 尺寸 / z-index 基线灌给 EP 的内部组件（App.vue 用它联动语言）。
 *
 * ★ 想启用别的 EP 组件（按需，例如虚拟化下拉 ElSelect）要同时做两件事：
 *   1) 在这里把它加回来并 app.use(...)；
 *   2) 在 main.ts 里 **先** import 它的 theme-chalk 样式，再 import
 *      './styles/index.css' —— 顺序反了，EP 的默认色会盖掉 token。
 *
 * ★ 未注册的 EP 组件在模板里会报「Failed to resolve component」，
 *   这正是我们要的围栏：新增组件是有成本的决定，不该随手可得。
 */
const WHITELIST = [ElConfigProvider]

export function installElement(app: App) {
  for (const component of WHITELIST) app.use(component)
}
