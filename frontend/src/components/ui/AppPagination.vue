<template>
  <nav v-if="totalPages > 1" class="pager" :aria-label="ariaLabel">
    <button type="button" class="pager__step" :disabled="page <= 1" :aria-label="$t('common.action.prev')" @click="go(page - 1)">
      <Icon name="chevronRight" :size="14" class="pager__flip" />
    </button>
    <button
      v-for="entry in entries"
      :key="entry.key"
      type="button"
      class="pager__num num"
      :class="{ 'is-active': entry.page === page, 'is-gap': entry.page === null }"
      :disabled="entry.page === null"
      :aria-current="entry.page === page ? 'page' : undefined"
      @click="entry.page && go(entry.page)"
    >
      {{ entry.page === null ? '…' : entry.page }}
    </button>
    <button type="button" class="pager__step" :disabled="page >= totalPages" :aria-label="$t('common.action.next')" @click="go(page + 1)">
      <Icon name="chevronRight" :size="14" />
    </button>
  </nav>
</template>

<script setup lang="ts">
// AppPagination —— 页码超过 7 页时折叠成「1 … 4 5 6 … 20」，
// 避免长列表把整行按钮撑出屏幕。
import { computed } from 'vue'
import Icon from '@/components/common/Icon.vue'

const props = withDefaults(
  defineProps<{ page: number; total: number; pageSize?: number; ariaLabel?: string }>(),
  { pageSize: 20, ariaLabel: 'pagination' },
)
const emit = defineEmits<{ 'update:page': [page: number] }>()

const totalPages = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))

const entries = computed(() => {
  const last = totalPages.value
  const cur = props.page
  const out: { key: string; page: number | null }[] = []
  if (last <= 7) {
    for (let i = 1; i <= last; i++) out.push({ key: 'p' + i, page: i })
    return out
  }
  out.push({ key: 'p1', page: 1 })
  if (cur > 3) out.push({ key: 'gap-a', page: null })
  for (let i = Math.max(2, cur - 1); i <= Math.min(last - 1, cur + 1); i++) out.push({ key: 'p' + i, page: i })
  if (cur < last - 2) out.push({ key: 'gap-b', page: null })
  out.push({ key: 'p' + last, page: last })
  return out
})

function go(next: number) {
  if (next < 1 || next > totalPages.value || next === props.page) return
  emit('update:page', next)
}
</script>

<style scoped>
.pager { display: flex; align-items: center; gap: var(--space-1); }
.pager__flip { transform: rotate(180deg); }
.pager__step {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
}
.pager__step:hover:not(:disabled) { background: var(--surface-2); color: var(--text); }
.pager__step:disabled { opacity: 0.4; cursor: not-allowed; }
.pager__num {
  min-width: 28px;
  height: 28px;
  padding: 0 var(--space-2);
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-muted);
  font-family: var(--font);
  font-size: var(--fs-small);
  cursor: pointer;
}
.pager__num:hover:not(:disabled):not(.is-active) { background: var(--surface-2); color: var(--text); }
.pager__num.is-active { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent-ink); font-weight: 600; }
.pager__num.is-gap { cursor: default; color: var(--text-faint); }
</style>
