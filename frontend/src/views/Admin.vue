<template>
  <div class="admin-layout">
    <aside class="admin-side">
      <div class="side-brand">
        <BrandLogo :size="30" />
        <span>管理后台</span>
      </div>

      <nav class="side-nav">
        <button
          v-for="item in nav"
          :key="item.key"
          :class="['nav-item', { active: active === item.key }]"
          @click="active = item.key"
        >
          <Icon :name="item.icon" :size="16" />
          <span>{{ item.label }}</span>
        </button>
      </nav>

      <div class="side-foot">
        <button class="back" @click="router.push('/')">
          <Icon name="arrowLeft" :size="15" /> 返回聊天
        </button>
      </div>
    </aside>

    <main class="admin-body">
      <header class="admin-header">
        <h1>{{ currentTitle }}</h1>
        <p>{{ currentDesc }}</p>
      </header>

      <!-- 后台解析指示：队列在应用级 store 运行，所有管理页签可见、切页不中断 -->
      <div v-if="uploadQueue.parsingCount || uploadQueue.readyCount" class="parse-banner" :class="{ done: !uploadQueue.parsingCount }">
        <span v-if="uploadQueue.parsingCount" class="pb-spinner" aria-hidden="true" />
        <Icon v-else name="check" :size="14" />
        <span v-if="uploadQueue.parsingCount">后台解析中 <b class="num">{{ uploadQueue.parsingCount }}</b> 份——切页不中断，完成后自动进入待入库</span>
        <span v-else><b class="num">{{ uploadQueue.readyCount }}</b> 份已解析完成，待确认入库</span>
        <button class="pb-go" @click="goUpload">前往上传解析</button>
      </div>

      <section class="pane">
        <!-- keep-alive：页签切换不卸载，避免每次重复拉取 documents/stats -->
        <keep-alive>
          <Overview v-if="active === 'overview'" @navigate="active = $event" />
          <DocManager v-else-if="active === 'docs'" @review="goReview" />
          <ReviewWorkbench v-else-if="active === 'review'" :initial-plan-id="reviewTargetPlanId" />
          <RetrievalPlayground v-else />
        </keep-alive>
      </section>
    </main>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import DocManager from '../components/admin/DocManager.vue'
import Overview from '../components/admin/Overview.vue'
import ReviewWorkbench from '../components/admin/ReviewWorkbench.vue'
import RetrievalPlayground from '../components/admin/RetrievalPlayground.vue'
import BrandLogo from '../components/common/BrandLogo.vue'
import Icon from '../components/common/Icon.vue'
import { useUploadQueue } from '../store/uploadQueue'

const router = useRouter()
const uploadQueue = useUploadQueue()
const active = ref<'overview' | 'docs' | 'review' | 'retrieval'>('overview')
const reviewTargetPlanId = ref<number | null>(null)

function goReview(asset: { kind: string; id: number }) {
  reviewTargetPlanId.value = asset.kind === 'plan' ? asset.id : null
  active.value = 'review'
}

function goUpload() {
  active.value = 'review'
  uploadQueue.requestUploadTab++
}

const nav = [
  { key: 'overview', label: '总览', icon: 'overview', desc: '知识库规模与最近入库情况' },
  { key: 'docs', label: '知识库', icon: 'docs', desc: '维护已入库文档（添加文件在「数据审核」）' },
  { key: 'review', label: '数据审核', icon: 'check', desc: '培养方案与文本切块的人工裁决' },
  { key: 'retrieval', label: '检索调试', icon: 'search', desc: '查看某个问题实际召回了哪些内容' },
] as const

const current = computed(() => nav.find((n) => n.key === active.value) ?? nav[0])
const currentTitle = computed(() => current.value.label)
const currentDesc = computed(() => current.value.desc)
</script>

<style scoped>
.admin-layout {
  display: flex;
  height: 100dvh;
  background: var(--bg);
}
/* 保留左侧栏（本次不改后台动线），只重做它的视觉 */
.admin-side {
  width: 236px;
  flex-shrink: 0;
  background: var(--bg);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  padding: 16px 12px;
}
.side-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 15px;
  font-weight: 600;
  letter-spacing: -0.01em;
  padding: 2px 6px 16px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 12px;
}
.side-nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1;
}
.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 11px;
  border-radius: 8px;
  color: var(--text-muted);
  font-size: 14px;
  text-align: left;
  background: transparent;
}
.nav-item:hover {
  background: var(--surface-2);
  color: var(--text);
}
/* 与聊天侧栏同一套选中态：淡色底板 + 强调色文字（不加左侧彩色竖条） */
.nav-item.active {
  background: var(--accent-soft);
  color: var(--accent-ink);
  font-weight: 500;
}
.side-foot {
  padding-top: 12px;
  border-top: 1px solid var(--border);
}
.back {
  width: 100%;
  height: 34px;
  background: transparent;
  color: var(--text);
  border: 1px solid var(--border-strong);
  border-radius: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  font-size: 13px;
}
.back:hover {
  background: var(--surface-2);
}

.admin-body {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
}
.admin-header {
  padding: 26px 32px 20px;
}
.admin-header h1 {
  font-size: 24px;
  font-weight: 600;
  letter-spacing: -0.02em;
}
.admin-header p {
  font-size: 14px;
  color: var(--text-muted);
  margin-top: 4px;
}
.pane {
  padding: 0 32px 40px;
}

/* ── 后台解析指示条：琥珀=进行中，绿=已完成待确认 ── */
.parse-banner {
  display: flex; align-items: center; gap: 9px;
  margin: 0 32px 12px;
  padding: 8px 14px;
  border-radius: 9px;
  font-size: 12.5px; color: var(--data);
  background: var(--tint-orange);
  border: 1px solid var(--data-fill);
}
.parse-banner b { font-size: 13.5px; }
.parse-banner.done { color: var(--success); background: color-mix(in srgb, var(--success) 8%, transparent); border-color: color-mix(in srgb, var(--success) 40%, transparent); }
.pb-spinner {
  width: 13px; height: 13px; flex-shrink: 0;
  border: 2px solid var(--data-fill); border-top-color: transparent;
  border-radius: 50%;
  animation: pb-spin 0.8s linear infinite;
}
@keyframes pb-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) {
  .pb-spinner { animation-duration: 2s; }
}
.pb-go {
  margin-left: auto;
  height: 26px; padding: 0 12px;
  border-radius: 6px; border: 1px solid currentColor;
  background: transparent; color: inherit;
  font-size: 12px; font-family: var(--font); cursor: pointer;
}
.pb-go:hover { background: rgb(255 255 255 / 40%); }

@media (max-width: 820px) {
  .admin-side {
    display: none;
  }
  .admin-header,
  .pane {
    padding-left: 20px;
    padding-right: 20px;
  }
}
</style>