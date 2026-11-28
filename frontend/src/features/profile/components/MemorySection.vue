<script setup lang="ts">
// MemorySection —— 长期记忆。三条规则都写在这里：
// 1) 懒加载：滚到这一节（或直接定位过来）才请求，不让每个打开个人中心的人白拉一次；
// 2) 删除就地确认：弹窗会把「删一条」变成一次页面跳转感，原位确认更轻；
// 3) 类型筛选走原生 select（少量固定选项），不堆一排胶囊按钮抢视觉权。
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppEmpty from '@/components/ui/AppEmpty.vue'
import AppInput from '@/components/ui/AppInput.vue'
import AppSelect from '@/components/ui/AppSelect.vue'
import AppSection from '@/components/ui/AppSection.vue'
import AppSpinner from '@/components/ui/AppSpinner.vue'
import AppTag from '@/components/ui/AppTag.vue'
import {
  forgetAllMemories,
  forgetMemories,
  listMemories,
  type MemoryItem,
  type MemoryKind,
} from '@/features/memory/api'

const props = defineProps<{ no: string; active?: boolean }>()

const { t, locale } = useI18n()

const state = ref<'idle' | 'loading' | 'ready' | 'error'>('idle')
const errorText = ref('')
const items = ref<MemoryItem[]>([])
const hasMore = ref(false)
const nextOffset = ref(0)
const loaded = ref(false)
const query = ref('')
const kind = ref<'all' | MemoryKind>('all')
const busy = ref(false)
const confirmId = ref('')
const confirmAll = ref(false)

const KIND_TONE: Record<string, 'accent' | 'data' | 'neutral'> = {
  profile: 'accent',
  preference: 'data',
  ongoing_goal: 'accent',
  reference: 'neutral',
}
const STATUS_TONE: Record<string, 'success' | 'neutral' | 'seal'> = {
  active: 'success',
  legacy: 'neutral',
  disputed: 'seal',
  expired: 'neutral',
}

const kindOptions = computed(() => [
  { value: 'all', label: t('profile.memory.kind.all') },
  { value: 'profile', label: t('profile.memory.kind.profile') },
  { value: 'preference', label: t('profile.memory.kind.preference') },
  { value: 'ongoing_goal', label: t('profile.memory.kind.ongoing_goal') },
  { value: 'reference', label: t('profile.memory.kind.reference') },
])

function kindLabel(value: string) {
  return KIND_TONE[value] ? t('profile.memory.kind.' + value) : value
}
function statusLabel(value: string) {
  return STATUS_TONE[value] ? t('profile.memory.status.' + value) : value
}

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  return items.value.filter((m) => {
    if (kind.value !== 'all' && m.kind !== kind.value) return false
    return !q || m.text.toLowerCase().includes(q)
  })
})

function formatDate(value?: string | null) {
  if (!value) return ''
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleDateString(locale.value, { month: 'short', day: 'numeric' })
}

function sourceText(item: MemoryItem) {
  const ids = item.source_message_ids || []
  return ids.length ? t('profile.memory.sourceFrom', { ids: ids.map((id) => '#' + id).join(' ') }) : t('profile.memory.sourceLegacy')
}

async function load(reset = true) {
  if (reset) state.value = 'loading'
  errorText.value = ''
  try {
    const page = await listMemories(reset ? 0 : nextOffset.value, 50)
    if (page.status !== 'success') throw new Error(t('profile.memory.error'))
    items.value = reset ? page.memories : [...items.value, ...page.memories]
    hasMore.value = page.has_more
    nextOffset.value = page.next_offset
    state.value = 'ready'
  } catch (e) {
    errorText.value = (e as Error)?.message || t('profile.memory.error')
    state.value = 'error'
  }
}

async function ensure() {
  if (loaded.value) return
  loaded.value = true
  await load(true)
}

// 只有真正被看到时才请求：active 由外层 scroll-spy / 直接定位驱动
watch(
  () => props.active,
  (on) => {
    if (on) void ensure()
  },
  { immediate: true },
)

async function remove(item: MemoryItem) {
  if (busy.value) return
  busy.value = true
  try {
    const res = await forgetMemories([item.id])
    if (res.status !== 'success') throw new Error(t('profile.memory.deleteFailed'))
    items.value = items.value.filter((m) => m.id !== item.id)
    confirmId.value = ''
  } catch (e) {
    errorText.value = (e as Error)?.message || t('profile.memory.deleteFailed')
  } finally {
    busy.value = false
  }
}

async function removeAll() {
  if (busy.value) return
  busy.value = true
  try {
    const res = await forgetAllMemories()
    if (res.status !== 'success') throw new Error(t('profile.memory.clearFailed'))
    items.value = []
    hasMore.value = false
    nextOffset.value = 0
    confirmAll.value = false
  } catch (e) {
    errorText.value = (e as Error)?.message || t('profile.memory.clearFailed')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <AppSection
    id="sec-memory"
    :no="no"
    :title="$t('profile.section.memory')"
    :note="$t('profile.memory.note')"
  >
    <div class="tools">
      <AppInput
        v-model="query"
        class="tools__search"
        icon="search"
        :placeholder="$t('profile.memory.search')"
      />
      <AppSelect v-model="kind" :options="kindOptions" :aria-label="$t('profile.memory.kindLabel')" />
      <AppButton variant="ghost" size="sm" icon="refresh" icon-only :aria-label="$t('common.action.refresh')" @click="load(true)" />
    </div>

    <div v-if="state === 'loading'" class="loading">
      <AppSpinner :size="18" />
      <span>{{ $t('profile.memory.loading') }}</span>
    </div>

    <div v-else-if="state === 'error'" class="fail">
      <p class="fail__text" role="alert">{{ errorText }}</p>
      <AppButton variant="link" size="sm" @click="load(true)">{{ $t('profile.memory.retry') }}</AppButton>
    </div>

    <AppEmpty
      v-else-if="!items.length"
      :title="$t('profile.memory.emptyAll')"
      icon="bot"
    />

    <AppEmpty
      v-else-if="!filtered.length"
      :title="$t('profile.memory.emptyFilter')"
      icon="search"
    />

    <ul v-else class="list">
      <li v-for="item in filtered" :key="item.id" class="item">
        <div v-if="confirmId === item.id" class="confirm">
          <span class="confirm__text">{{ $t('profile.memory.deleteConfirm') }}</span>
          <button class="mini danger" type="button" :disabled="busy" @click="remove(item)">
            {{ $t('profile.memory.confirmDelete') }}
          </button>
          <button class="mini ghost" type="button" @click="confirmId = ''">{{ $t('profile.memory.cancel') }}</button>
        </div>
        <template v-else>
          <div class="item__tags">
            <AppTag :tone="KIND_TONE[item.kind] || 'neutral'">{{ kindLabel(item.kind) }}</AppTag>
            <AppTag :tone="STATUS_TONE[item.status] || 'neutral'" dashed>{{ statusLabel(item.status) }}</AppTag>
            <AppTag v-if="item.valid_until" tone="neutral" dashed>
              {{ $t('profile.memory.validUntil', { date: formatDate(item.valid_until) }) }}
            </AppTag>
          </div>
          <p class="item__text">{{ item.text }}</p>
          <div class="item__meta">
            <span class="meta">{{ sourceText(item) }}</span>
            <span v-if="item.updated_at" class="meta">{{ $t('profile.memory.updatedAt', { date: formatDate(item.updated_at) }) }}</span>
          </div>
          <button
            class="del"
            type="button"
            :aria-label="$t('profile.memory.delete')"
            :title="$t('profile.memory.delete')"
            @click="confirmAll = false; confirmId = item.id"
          >
            <Icon name="trash" :size="15" />
          </button>
        </template>
      </li>
    </ul>

    <div v-if="state === 'ready' && hasMore" class="more">
      <AppButton variant="link" size="sm" @click="load(false)">{{ $t('profile.memory.loadMore') }}</AppButton>
    </div>

    <div v-if="state === 'ready' && items.length" class="danger">
      <div v-if="!confirmAll" class="danger__row">
        <span class="danger__text">
          <Icon name="alert" :size="14" />
          {{ $t('profile.memory.deleteAllHint') }}
        </span>
        <AppButton variant="link" size="sm" @click="confirmAll = true; confirmId = ''">
          {{ $t('profile.memory.deleteAll') }}
        </AppButton>
      </div>
      <div v-else class="confirm">
        <span class="confirm__text">{{ $t('profile.memory.deleteAllConfirm', { n: items.length }) }}</span>
        <button class="mini danger" type="button" :disabled="busy" @click="removeAll">
          {{ $t('profile.memory.confirmClear') }}
        </button>
        <button class="mini ghost" type="button" @click="confirmAll = false">{{ $t('profile.memory.cancel') }}</button>
      </div>
    </div>
  </AppSection>
</template>

<style scoped>
.tools {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-4);
}

.tools__search {
  flex: 1 1 240px;
  max-width: 320px;
}

.loading {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-4) 0;
  font-size: var(--fs-small);
  color: var(--text-muted);
}

.fail {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-4) 0;
}

.fail__text {
  margin: 0;
  font-size: var(--fs-small);
  color: var(--danger);
}

.list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.item {
  position: relative;
  padding: var(--space-4) 0;
  border-top: 1px solid var(--border);
}

.item:first-child {
  border-top: 0;
}

.item__tags {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-2);
}

.item__text {
  margin: 0;
  max-width: 70ch;
  font-size: var(--fs-body);
  line-height: var(--lh-body);
  color: var(--text);
}

.item__meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  margin-top: var(--space-2);
}

.meta {
  font-size: var(--fs-caption);
  color: var(--text-faint);
}

.del {
  position: absolute;
  top: var(--space-3);
  right: 0;
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: none;
  color: var(--text-faint);
  cursor: pointer;
  opacity: 0;
  transition: opacity var(--fast) var(--ease), color var(--fast) var(--ease);
}

.item:hover .del,
.del:focus-visible {
  opacity: 1;
}

.del:hover {
  background: var(--seal-soft);
  color: var(--danger);
}

.more {
  margin-top: var(--space-3);
}

.danger {
  margin-top: var(--space-6);
  padding-top: var(--space-4);
  border-top: 1px solid var(--border);
}

.danger__row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}

.danger__text {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  max-width: 64ch;
  font-size: var(--fs-small);
  color: var(--text-muted);
}

.confirm {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) 0;
}

.confirm__text {
  font-size: var(--fs-small);
  color: var(--text);
}

.mini {
  height: 30px;
  padding: 0 var(--space-3);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-md);
  background: var(--surface);
  font: inherit;
  font-size: var(--fs-small);
  color: var(--text-muted);
  cursor: pointer;
}

.mini.danger {
  border-color: var(--seal);
  background: var(--seal-soft);
  color: var(--danger);
}

.mini:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

@media (max-width: 640px) {
  .del {
    opacity: 1;
  }
}
</style>
