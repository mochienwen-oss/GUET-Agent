<template>
  <div ref="thinkingEl" class="thinking" role="status" :aria-label="$t('chat.message.generating')">
    <span class="drop"></span><span class="drop"></span><span class="drop"></span>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onMounted, ref } from 'vue'

// —— 等待态：三个点上下跳动（CSS 优先，JS 兜底）——
//
// ★ 为什么还要一层 JS 兜底：CSS keyframes 能不能跑起来，取决于一串外部条件 ——
//   scoped 重写后的动画名是否与引用一致、系统的"减少动效"是否把时长压成 0、
//   合成层是否被禁用。任何一条不满足，用户看到的就是**三个静止的点**；
//   而"静止"与"已经卡死"在视觉上无法区分，这比动画不好看严重得多。
//   所以这里读一次 computed animationName：CSS 没接管就用 WAAPI 补一份等价动画。
//   WAAPI 由合成器直接驱动，不受 CSS 优先级与 scoped 重写影响。
const thinkingEl = ref<HTMLElement>()
const BOUNCE_KEYFRAMES: Keyframe[] = [
  { transform: 'translateY(0) scale(1.16, 0.84)', opacity: 0.82, offset: 0 },
  { transform: 'translateY(-2.5px) scale(0.85, 1.18)', opacity: 0.92, offset: 0.15 },
  { transform: 'translateY(-6.5px) scale(0.92, 1.1)', opacity: 1, offset: 0.4 },
  { transform: 'translateY(-7px) scale(1, 1)', opacity: 1, offset: 0.55 },
  { transform: 'translateY(-3px) scale(0.88, 1.14)', opacity: 0.86, offset: 0.75 },
  { transform: 'translateY(-1px) scale(0.94, 1.07)', opacity: 0.84, offset: 0.9 },
  { transform: 'translateY(0) scale(1.16, 0.84)', opacity: 0.82, offset: 1 },
]

async function ensureBounce() {
  await nextTick()
  const root = thinkingEl.value
  if (!root?.querySelectorAll) return
  root.querySelectorAll<HTMLElement>('.drop').forEach((node, index) => {
    // CSS 已经接管（名字会被 scoped 重写成 dot-bounce-xxxx）就不再插手
    if (getComputedStyle(node).animationName.includes('drop-fall')) return
    if (typeof node.animate !== 'function') return
    // 重复进入时先清掉自己上一次的动画，避免叠加成倍速
    node.getAnimations().filter(a => a.id === 'thinking-fall').forEach(a => a.cancel())
    node.animate(BOUNCE_KEYFRAMES, {
      id: 'thinking-fall',
      duration: 1500,
      delay: index * 160,
      iterations: Infinity,
      easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)',
      fill: 'backwards',
    })
  })
}
onMounted(() => { void ensureBounce() })
</script>

<style scoped>
/* —— 生成中：三个圆点上下跳动 ——
   ★ 形状就是普通圆点（`border-radius: 50%`），不做水滴外形。水的质感靠**弹跳中的
     形变**给：触底压扁（宽而矮）→ 起跳被拉长 → 顶点回圆 → 回落再拉长 → 触底压扁。

   ★ transform 顺序 `translateY() scale()`：CSS 从右往左作用，先 scale 再位移。
     纯圆点没有 rotate，少一个变量；压扁时横向变宽、纵向变矮，体积感才不会塌。

   ★ 0% 与 100% 帧完全一致 ⇒ 循环处无跳变；三个点错开 0.16s 形成波浪接力。

   ★ 缓动写**字面量**而不是 `var(--ease)`：动画简写里嵌 var() 时，各浏览器对
     "变量替换后再拆分简写"的处理并不一致，一旦解析失败整条 animation 声明
     会被丢弃 —— 表现就是"形状对了但完全不动"，且不报任何错误。这类地方不值得赌。 */
.thinking {
  display: inline-flex;
  align-items: flex-end;
  gap: 6px;
  /* 点 6px、上跳 7px：容器 22 足够容纳纵向拉伸后的包围盒（约 4px 余量） */
  height: 22px;
  padding: 0 2px 4px;
}
.thinking .drop {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
  /* backwards：第 2、3 滴有 delay，delay 期间直接套用 0% 帧，避免先露出未形变的样子 */
  animation: drop-fall 1.5s cubic-bezier(0.2, 0.8, 0.2, 1) 0s infinite backwards;
  will-change: transform, opacity;
}
.thinking .drop:nth-child(2) {
  animation-delay: 0.16s;
}
.thinking .drop:nth-child(3) {
  animation-delay: 0.32s;
}
@keyframes drop-fall {
  /* 触底：压扁、略暗 */
  0%,
  100% {
    transform: translateY(0) scale(1.16, 0.84);
    opacity: 0.82;
  }
  /* 起跳：拉长 */
  15% {
    transform: translateY(-2.5px) scale(0.85, 1.18);
    opacity: 0.92;
  }
  /* 接近顶点 */
  40% {
    transform: translateY(-6.5px) scale(0.92, 1.1);
    opacity: 1;
  }
  /* 顶点：回圆、最亮 */
  55% {
    transform: translateY(-7px) scale(1, 1);
    opacity: 1;
  }
  /* 回落：再次拉长 */
  75% {
    transform: translateY(-3px) scale(0.88, 1.14);
    opacity: 0.86;
  }
  /* 将触底 */
  90% {
    transform: translateY(-1px) scale(0.94, 1.07);
    opacity: 0.84;
  }
}
</style>
