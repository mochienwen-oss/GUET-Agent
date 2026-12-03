<template>
  <div class="admin">
    <header class="admin__head">
      <div class="admin__top">
        <div class="admin__titles">
          <h1 class="admin__title">{{ $t(`admin.nav.${current.key}`) }}</h1>
          <p class="admin__desc">{{ $t(`admin.navDesc.${current.key}`) }}</p>
        </div>
        <AppButton variant="ghost" size="sm" icon="arrowLeft" @click="router.push('/')">
          {{ $t('admin.banner.back') }}
        </AppButton>
      </div>

      <AppTabs
        class="admin__tabs"
        :model-value="active"
        :items="tabItems"
        :aria-label="$t('admin.title')"
        @update:model-value="(value) => (active = value as AdminTab)"
      />
    </header>

    <div
      v-if="uploadQueue.parsingCount || uploadQueue.readyCount"
      class="banner"
      :class="{ 'banner--done': !uploadQueue.parsingCount }"
    >
      <AppSpinner v-if="uploadQueue.parsingCount" :size="13" />
      <Icon v-else name="check" :size="14" />
      <span class="banner__text">
        {{
          uploadQueue.parsingCount
            ? $t('admin.banner.parsing', { n: uploadQueue.parsingCount })
            : $t('admin.banner.ready', { n: uploadQueue.readyCount })
        }}
      </span>
      <button class="banner__go" type="button" @click="goUpload">{{ $t('admin.banner.go') }}</button>
    </div>

    <section class="admin__pane">
      <keep-alive>
        <Overview v-if="active === 'overview'" @navigate="(key) => (active = key as AdminTab)" />
        <DocManager v-else-if="active === 'docs'" @review="goReview" />
        <ReviewWorkbench v-else-if="active === 'review'" :initial-plan-id="reviewTargetPlanId" />
        <RetrievalPlayground v-else />
      </keep-alive>
    </section>
  </div>
</template>

<script setup lang="ts">
// AdminPage —— 扁平化管理控制台：去除嵌套二层侧栏，统一顶部水平页签与全宽审核工作台。
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import DocManager from '@/features/admin/catalog/components/DocManager.vue'
import Overview from '@/features/admin/components/Overview.vue'
import ReviewWorkbench from '@/features/admin/review/components/ReviewWorkbench.vue'
import RetrievalPlayground from '@/features/admin/retrieval/components/RetrievalPlayground.vue'
import { useUploadQueue } from '@/features/admin/review/store/uploadQueue'
import AppButton from '@/components/ui/AppButton.vue'
import AppSpinner from '@/components/ui/AppSpinner.vue'
import AppTabs from '@/components/ui/AppTabs.vue'
import Icon from '@/components/common/Icon.vue'

type AdminTab = 'overview' | 'docs' | 'review' | 'retrieval'

const { t } = useI18n()
const router = useRouter()
const uploadQueue = useUploadQueue()
const active = ref<AdminTab>('overview')
const reviewTargetPlanId = ref<number | null>(null)

const nav: { key: AdminTab }[] = [
  { key: 'overview' },
  { key: 'docs' },
  { key: 'review' },
  { key: 'retrieval' },
]
const tabItems = computed(() => nav.map((item) => ({ key: item.key, label: t(`admin.nav.${item.key}`) })))
const current = computed(() => nav.find((item) => item.key === active.value) ?? nav[0])

function goReview(asset: { kind: string; id: number }) {
  reviewTargetPlanId.value = asset.kind === 'plan' ? asset.id : null
  active.value = 'review'
}
function goUpload() {
  active.value = 'review'
  uploadQueue.requestUploadTab++
}
</script>

<style scoped>
.admin {
  --admin-side-w: 0px;
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  background: var(--bg);
}
.admin__head {
  flex-shrink: 0;
  padding: var(--space-6) var(--space-8) 0;
  background: var(--surface);
  border-bottom: 1px solid var(--border);
}
.admin__top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  margin-bottom: var(--space-3);
}
.admin__titles { min-width: 0; }
.admin__title {
  margin: 0;
  font-size: var(--fs-heading);
  font-weight: 600;
  color: var(--text);
}
.admin__desc {
  margin: var(--space-1) 0 0;
  font-size: var(--fs-small);
  color: var(--text-muted);
}
.admin__tabs {
  border-bottom: 0;
}

.admin__pane {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow-y: auto;
  scrollbar-gutter: stable;
  padding: var(--space-6) var(--space-8) var(--space-10);
}

.banner {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: var(--space-3) var(--space-8) 0;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--data-fill);
  border-radius: var(--radius-md);
  background: var(--tint-orange);
  color: var(--data);
  font-size: var(--fs-footnote);
}
.banner--done {
  border-color: color-mix(in srgb, var(--success) 40%, transparent);
  background: color-mix(in srgb, var(--success) 8%, transparent);
  color: var(--success);
}
.banner__text { flex: 1; min-width: 0; }
.banner__go {
  flex-shrink: 0;
  height: 26px;
  padding: 0 var(--space-3);
  border: 1px solid currentColor;
  border-radius: var(--radius-sm);
  background: transparent;
  color: inherit;
  font-size: var(--fs-footnote);
}
.banner__go:hover { background: color-mix(in srgb, var(--surface) 60%, transparent); }

@media (max-width: 820px) {
  .admin__head { padding: var(--space-4) var(--space-4) 0; }
  .admin__pane { padding: var(--space-4); }
  .banner { margin: var(--space-3) var(--space-4) 0; }
}
</style>
