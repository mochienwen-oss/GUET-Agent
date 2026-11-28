<template>
  <div class="ppt-page">
    <section v-if="!taskId && !creating" class="list">
      <header class="list__head">
        <div>
          <h1 class="list__title">{{ $t('presentation.title') }}</h1>
          <p class="list__sub">{{ $t('presentation.subtitle') }}</p>
        </div>
        <AppButton variant="primary" icon="plus" @click="newPresentation">{{ $t('presentation.newTask') }}</AppButton>
      </header>

      <div class="list__toolbar">
        <div class="search">
          <AppInput
            v-model="search"
            icon="search"
            :aria-label="$t('presentation.list.search')"
            :placeholder="$t('presentation.list.search')"
          />
        </div>
        <AppButton variant="ghost" size="sm" icon="refresh" :disabled="ppt.listLoading" @click="ppt.loadList()">
          {{ $t('presentation.list.refresh') }}
        </AppButton>
      </div>

      <p v-if="ppt.listError" class="list__error" role="alert">
        {{ ppt.listError }}
        <button type="button" class="link" @click="ppt.loadList()">{{ $t('presentation.list.retry') }}</button>
      </p>
      <p v-else-if="ppt.listLoading && !ppt.tasks.length" class="state" role="status">
        {{ $t('presentation.list.loading') }}
      </p>

      <div v-else-if="!ppt.tasks.length" class="state state--empty">
        <Icon name="presentation" :size="40" />
        <h2>{{ $t('presentation.empty.title') }}</h2>
        <p>{{ $t('presentation.empty.hint') }}</p>
        <AppButton variant="primary" @click="newPresentation">{{ $t('presentation.newTask') }}</AppButton>
      </div>

      <div v-else class="rows">
        <div class="rows__labels">
          <span>{{ $t('presentation.list.columnName') }}</span>
          <span>{{ $t('presentation.list.columnStage') }}</span>
          <span>{{ $t('presentation.list.columnUpdated') }}</span>
          <span />
        </div>
        <div v-for="item in filtered" :key="item.task_id" class="row-wrap ppt-action-row">
          <RouterLink :to="`/presentations/${item.task_id}`" class="row">
            <div class="row__name">
              <Icon name="presentation" :size="24" />
              <div class="row__text">
                <strong>{{ item.title }}</strong>
                <small>{{ metaLabel(item) }}</small>
              </div>
            </div>
            <span class="row__stage">{{ stageLabel(item) }}</span>
            <time class="row__time">{{ dateLabel(item.updated_at) }}</time>
            <Icon class="row__chevron" name="chevronRight" :size="17" />
          </RouterLink>
          <PresentationActions :task="item" />
        </div>
        <p v-if="!filtered.length" class="state state--empty">{{ $t('presentation.list.emptyMatch') }}</p>
      </div>
    </section>

    <PptChatWorkspace v-else :key="workspaceKey" :task-id="taskId" @created="openCreated" />
  </div>
</template>

<script setup lang="ts">
// PresentationsPage —— 演示文稿列表 / 工作区二选一。
// 列表只承担「找到那份稿子」，真正的制作过程全在工作区里。
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { usePresentationStore } from '@/features/presentation/store'
import type { PptTaskSummary } from '@/features/presentation/types'
import PptChatWorkspace from '@/features/presentation/components/PptChatWorkspace.vue'
import PresentationActions from '@/features/presentation/components/PresentationActions.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import Icon from '@/components/common/Icon.vue'

const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()
const ppt = usePresentationStore()
const search = ref('')
const workspaceKey = ref(0)
let createdTaskId = ''

const taskId = computed(() => String(route.params.taskId || ''))
const creating = computed(() => route.query.new === '1')
const filtered = computed(() =>
  ppt.tasks.filter((task) => task.title.toLowerCase().includes(search.value.trim().toLowerCase())),
)

watch(
  () => [taskId.value, creating.value],
  () => {
    if (!taskId.value && !creating.value) void ppt.loadList()
  },
  { immediate: true },
)

watch(taskId, (id, previousId) => {
  // 新稿首次拿到 ID 时沿用正在提交消息的工作区，其余切换重新创建工作区。
  if (previousId || id !== createdTaskId) workspaceKey.value++
  createdTaskId = ''
})

function newPresentation() {
  if (!taskId.value && creating.value) workspaceKey.value++
  else void router.push('/presentations?new=1')
}
function openCreated(id: string) {
  createdTaskId = id
  void router.replace(`/presentations/${id}`)
}

const STAGE_KEYS: Record<string, string> = {
  await_materials: 'awaitMaterials',
  brief_changed: 'briefChanged',
  await_design: 'awaitDesign',
  draft: 'draft',
  ready: 'ready',
  generating: 'generating',
  master_continue: 'masterContinue',
  paused: 'paused',
  failed: 'failed',
  materials_changed: 'materialsChanged',
  await_clarify: 'awaitClarify',
}
function stageLabel(task: PptTaskSummary) {
  if (task.background_running) return t('presentation.list.backgroundRunning')
  const key = STAGE_KEYS[task.stage]
  return key ? t(`presentation.stage.${key}`) : t('presentation.list.fallbackStage')
}

/** 「3 页 · 第 2 版」这类次要信息，缺项就整段省略，不留空占位。 */
function metaLabel(task: PptTaskSummary) {
  const parts: string[] = []
  if (task.pages) parts.push(t('presentation.list.pages', { n: task.pages }))
  parts.push(task.revision ? t('presentation.list.revision', { n: task.revision }) : t('presentation.list.noPages'))
  return parts.join(' · ')
}

function dateLabel(value: string) {
  const stamp = new Date(value)
  return stamp.toLocaleString(locale.value, {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}
</script>

<style scoped>
.ppt-page { display: flex; flex: 1; min-width: 0; min-height: 0; }
.list { flex: 1; min-width: 0; overflow-y: auto; padding: var(--space-6) var(--space-8) var(--space-12); }
.list__head {
  display: flex; align-items: center; justify-content: space-between;
  gap: var(--space-6); max-width: 1200px; margin: 0 auto var(--space-8);
}
.list__title { margin: 0; font-size: var(--fs-heading); font-weight: 600; line-height: var(--lh-tight); letter-spacing: -0.02em; color: var(--text); }
.list__sub { margin: var(--space-2) 0 0; font-size: var(--fs-body); color: var(--text-muted); }
.list__toolbar {
  display: flex; align-items: center; justify-content: space-between;
  gap: var(--space-4); max-width: 1200px; margin: 0 auto var(--space-6);
}
.search { width: 320px; }
.list__error { max-width: 1200px; margin: var(--space-4) auto; font-size: var(--fs-body); color: var(--danger); }
.link { padding: 0; border: 0; background: none; color: inherit; font: inherit; text-decoration: underline; cursor: pointer; }

.state { max-width: 1200px; margin: 0 auto; padding: var(--space-16) var(--space-6); text-align: center; color: var(--text-muted); }
.state--empty { display: flex; flex-direction: column; align-items: center; gap: var(--space-3); }
.state--empty > svg { color: var(--text-faint); }
.state--empty h2 { margin: 0; font-size: var(--fs-title); font-weight: 500; color: var(--text); }
.state--empty p { max-width: 480px; margin: 0; font-size: var(--fs-body); line-height: var(--lh-body); }

.rows { max-width: 1200px; margin: 0 auto; }
.rows__labels, .row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 120px 140px 32px;
  gap: var(--space-6);
  align-items: center;
}
.rows__labels {
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border);
  font-size: var(--fs-footnote); color: var(--text-faint);
}
.row-wrap { position: relative; }
.row {
  min-height: 96px;
  padding: var(--space-5) var(--space-4);
  border-bottom: 1px solid var(--border);
  color: var(--text); text-decoration: none;
  transition: background var(--fast) var(--ease);
}
.row:hover { background: var(--surface); }
.row__name { display: flex; align-items: center; gap: var(--space-4); min-width: 0; }
.row__name > svg { flex-shrink: 0; color: var(--text-muted); }
.row__text { min-width: 0; }
.row__text strong {
  display: block; overflow: hidden; white-space: nowrap; text-overflow: ellipsis;
  font-size: var(--fs-subtitle); font-weight: 500;
}
.row__text small { display: block; margin-top: var(--space-1); font-size: var(--fs-footnote); color: var(--text-faint); }
.row__stage { font-size: var(--fs-small); color: var(--accent-ink); }
.row__time { font-size: var(--fs-footnote); color: var(--text-muted); font-variant-numeric: tabular-nums; }
.row__chevron { justify-self: end; color: var(--text-faint); }
/* 悬停时让出右侧位置给行内动作，避免图标与按钮重叠。 */
.row-wrap:hover .row__chevron, .row-wrap:focus-within .row__chevron { opacity: 0; }

@media (max-width: 1100px) {
  .list { padding: var(--space-6); }
  .rows__labels, .row { grid-template-columns: minmax(0, 1fr) 100px 32px; gap: var(--space-3); }
  .rows__labels span:nth-child(3), .row__time { display: none; }
}
@media (max-width: 600px) {
  .list { padding: var(--space-6) var(--space-4) var(--space-10); }
  .list__head { flex-direction: column; align-items: flex-start; gap: var(--space-4); }
  .list__title { font-size: var(--fs-title); }
  .search { width: 100%; }
  .rows__labels { display: none; }
  .row { grid-template-columns: minmax(0, 1fr); padding-right: 108px; }
  .row__stage { margin-left: 40px; font-size: var(--fs-footnote); }
  .row__chevron { display: none; }
  .row__text strong { font-size: var(--fs-body); }
}
</style>
