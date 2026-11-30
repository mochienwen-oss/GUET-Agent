---
version: 4
name: SAI 校园问答 · 移动优先工作台
colors:
  # 清透纯白微灰 + OLED 深邃炭青 + 桂电钴蓝（Crisp Native Mobile System）
  bg:            { light: "#f4f5f7", dark: "#0b0d11" }
  sidebar:       { light: "#eef0f4", dark: "#101319" }
  surface:       { light: "#ffffff", dark: "#161b24" }
  surface-2:     { light: "#f1f3f6", dark: "#1e2430" }
  surface-3:     { light: "#e5e8ef", dark: "#272f3e" }
  border:        { light: "#e3e7ee", dark: "#232a37" }
  border-strong: { light: "#cdd4e0", dark: "#333d4f" }
  text:          { light: "#11141a", dark: "#f2f5f9" }
  text-muted:    { light: "#4c5565", dark: "#a3aec0" }
  text-faint:    { light: "#667185", dark: "#8490a3" }
  accent:        { light: "#1e4078", dark: "#3162b5" }
  accent-hover:  { light: "#29549c", dark: "#29549c" }
  accent-soft:   { light: "#eaf0fa", dark: "#182336" }
  accent-ink:    { light: "#183566", dark: "#8cb4fa" }
  accent-border: { light: "#c3d5f2", dark: "#283e61" }
  brand-navy:    { light: "#1e4078", dark: "#3162b5" }
  data:          { light: "#b35900", dark: "#f08c00" }
  data-fill:     { light: "#f08c00", dark: "#f08c00" }
  data-soft:     { light: "#fff3e0", dark: "#2b1f0e" }
  seal:          { light: "#d9383a", dark: "#f26d6f" }
  seal-soft:     { light: "#feeceb", dark: "#33181a" }
  danger:        { light: "#d9383a", dark: "#f26d6f" }
  success:       { light: "#167c5b", dark: "#2bb67d" }
  warn:          { light: "#b35900", dark: "#f08c00" }
brand:
  source: "桂林电子科技大学 · 人工智能学院"
  navy:   "#1e4078"
  red:    "#d9383a"
  orange: "#f08c00"
type:
  family-ui:  "Outfit, -apple-system, 'SF Pro Text', 'PingFang SC', 'Noto Sans SC', sans-serif"
  family-num: "Outfit, ui-monospace, 'SF Mono', Menlo, monospace"
  size: [11, 12, 13, 14, 15, 16, 20, 24, 32]
  weight: [400, 500, 600, 700]
  leading: { tight: 1.25, body: 1.65, reading: 1.78 }
  measure: "72ch"
space: [4, 8, 12, 16, 20, 24, 32, 40, 48, 64]
radius: [6, 8, 10, 12, 16, 20, 999]
motion:
  ease: "cubic-bezier(0.16, 1, 0.3, 1)"
  ease-sheet: "cubic-bezier(0.32, 0.72, 0, 1)"
  fast: "150ms"
  base: "230ms"
  slow: "320ms"
elevation:
  md: "0 6px 20px -4px rgba(15, 20, 30, 0.08)"
  lg: "0 18px 44px -10px rgba(15, 20, 30, 0.14)"
---

# SAI 校园问答 · 移动优先工作台设计系统（v4）

面向桂林电子科技大学师生的移动端原生体验架构：清透纯白与 OLED 深黑体系、拇指友好底置操作区，以及精准小巧的灵动课表胶囊与微缩周矩阵。

## Overview

- **清透双色体系**：去掉泛黄暖白纸色、全屏胶片噪点与衬线报刊标题，改用接近 iOS `systemGroupedBackground` / Android Material 3 的清透微冷灰白与 OLED 深黑基座。
- **移动优先布局（iOS & Android）**：支持 `viewport-fit=cover` 与 `env(safe-area-inset-*)` 安全区、44px+ 触控热区、16px 移动端防自动放大输入字号，以及全时段底置拇指区输入框与可拖拽底部抽屉。
- **灵动课表胶囊 + 微缩周矩阵**：取消常驻 304px 右侧栏与 960px 大抽屉；改为顶栏 34px Live 胶囊 + 桌面轻量气泡 / 移动可拖拽底部抽屉（`今日 | 全周 | 待办` 滑动分段），全周 10 节一屏免横滑直观呈现，点按任意课程格原地展开详细课程卡片。
- **克制精细的组件微交互**：滑动分段胶囊指示器、Bottom Sheet 1:1 跟随指尖拖拽关闭、M3 底部导航药丸缩放激活、以及 `grid-template-rows: 0fr -> 1fr` 零抖动详情展开。
