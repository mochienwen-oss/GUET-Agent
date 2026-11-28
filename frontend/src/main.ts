import { createApp } from 'vue'
import App from './App.vue'

// ★ 样式引入顺序是硬要求：
//   1) Element Plus 的样式（当前只用 ElConfigProvider，不需要任何 EP 样式；
//      启用 EP 组件时，把对应 theme-chalk 样式 import 到这一行之前）；
//   2) 再加载我们的 token 层 —— element-bridge.css 靠后加载才能覆盖 EP 变量。
//   反过来写，EP 的默认色会盖掉 token，且深色主题下的浮层会是白的。
import './styles/index.css'

import { bootstrap } from './app/bootstrap'

bootstrap(createApp(App))
