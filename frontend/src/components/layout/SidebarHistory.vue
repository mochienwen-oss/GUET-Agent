<template>
  <section class="hist">
    <header class="hist__head">
      <button type="button" class="hist__toggle" :aria-expanded="!closed" @click="closed = !closed">
        <Icon :name="closed ? 'chevronRight' : 'chevronDown'" :size="13" />
        {{ $t('chat.history.title') }}
      </button>
      <span class="hist__count num">{{ chat.conversations.length }}</span>
    </header>

    <div v-if="!closed" class="hist__body">
      <template v-for="group in groups" :key="group.key">
        <p v-if="group.pinned" class="hist__label">
          <Icon name="pin" :size="11" />{{ $t('chat.history.pinned') }}
        </p>
        <div
          v-for="row in group.items"
          :key="row.id"
          class="row"
          :class="{ 'is-active': row.id === chat.currentId }"
          role="button"
          tabindex="0"
          @click="select(row.id)"
          @keydown.enter.self="select(row.id)"
          @keydown.space.prevent.self="select(row.id)"
        >
          <span class="row__title" :title="row.title">{{ row.title || $t('chat.history.untitled') }}</span>
          <span class="row__tools">
            <button type="button" :title="group.pinned ? $t('chat.history.unpin') : $t('chat.history.pin')" @click.stop="chat.togglePin(row.id)">
              <Icon name="pin" :size="12" />
            </button>
            <button type="button" :title="$t('chat.history.rename')" @click.stop="openRename(row)">
              <Icon name="edit" :size="12" />
            </button>
            <button type="button" :title="$t('chat.history.delete')" @click.stop="pendingRemove = row">
              <Icon name="trash" :size="12" />
            </button>
          </span>
        </div>
      </template>

      <p v-if="!chat.conversations.length" class="hist__empty">{{ $t('chat.history.empty') }}</p>

      <button v-if="rest.length > 5" type="button" class="hist__more" @click="showAll = !showAll">
        {{ showAll ? $t('common.action.collapse') : $t('chat.history.title') + ' · ' + chat.conversations.length }}
        <Icon :name="showAll ? 'chevronDown' : 'chevronRight'" :size="13" />
      </button>
    </div>

    <AppDialog v-model="renameOpen" :title="$t('chat.history.renameTitle')" width="380px">
      <AppInput v-model="renameInput" :placeholder="$t('chat.history.untitled')" @enter="confirmRename" />
      <template #footer>
        <AppButton @click="renameOpen = false">{{ $t('common.action.cancel') }}</AppButton>
        <AppButton :disabled="!renameInput.trim()" :loading="saving" variant="primary" @click="confirmRename">
          {{ $t('common.action.save') }}
        </AppButton>
      </template>
    </AppDialog>

    <AppDialog :model-value="!!pendingRemove" :title="$t('chat.history.delete')" width="400px" @update:model-value="(v) => { if (!v) pendingRemove = null }">
      <p class="confirm">{{ $t('chat.history.deleteConfirm') }}</p>
      <template #footer>
        <AppButton @click="pendingRemove = null">{{ $t('common.action.cancel') }}</AppButton>
        <AppButton variant="danger" :loading="saving" @click="confirmRemove">{{ $t('common.action.delete') }}</AppButton>
      </template>
    </AppDialog>
  </section>
</template>

<script setup lang="ts">
// SidebarHistory —— 侧栏的会话清单：置顶分组 + 最近会话 + 更多。
//
// 置顶用「独立分组 + 分组标题」而不是给行加星标：分组标题能一次说清
// 「为什么这些排在最前」，而星标需要用户自己观察出规律。
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import Icon from '@/components/common/Icon.vue'
import AppDialog from '@/components/ui/AppDialog.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppInput from '@/components/ui/AppInput.vue'
import { useChatStore } from '@/features/chat/store'
import type { Conversation } from '@/features/chat/types'

const chat = useChatStore()
const router = useRouter()
const closed = ref(false)
const showAll = ref(false)
const saving = ref(false)

const pinned = computed(() => chat.conversations.filter((c) => chat.pinnedIds.includes(c.id)))
const rest = computed(() => chat.conversations.filter((c) => !chat.pinnedIds.includes(c.id)))

const groups = computed(() => {
  const out: { key: string; pinned: boolean; items: Conversation[] }[] = []
  if (pinned.value.length) out.push({ key: 'pinned', pinned: true, items: pinned.value })
  const others = showAll.value ? rest.value : rest.value.slice(0, 5)
  if (others.length) out.push({ key: 'recent', pinned: false, items: others })
  return out
})

function select(id: number) {
  if (chat.currentId === id) return
  void router.push('/')
  void chat.loadMessages(id)
}

const renameOpen = ref(false)
const renameInput = ref('')
let renaming: Conversation | null = null
function openRename(row: Conversation) {
  renaming = row
  renameInput.value = row.title
  renameOpen.value = true
}
async function confirmRename() {
  if (!renaming || !renameInput.value.trim()) return
  saving.value = true
  try {
    await chat.rename(renaming.id, renameInput.value.trim())
    renameOpen.value = false
  } finally {
    saving.value = false
  }
}

const pendingRemove = ref<Conversation | null>(null)
async function confirmRemove() {
  if (!pendingRemove.value) return
  saving.value = true
  try {
    await chat.remove(pendingRemove.value.id)
    pendingRemove.value = null
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.hist { display: flex; flex-direction: column; min-height: 0; flex: 1; }
.hist__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-2) var(--space-3);
}
.hist__toggle {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  border: 0;
  background: transparent;
  color: var(--text-faint);
  font-family: var(--font);
  font-size: var(--fs-caption);
  font-weight: 600;
  letter-spacing: 0.06em;
  cursor: pointer;
}
.hist__toggle:hover { color: var(--text-muted); }
.hist__count { font-size: var(--fs-caption); color: var(--text-faint); }
.hist__body { display: flex; flex-direction: column; gap: 1px; min-height: 0; overflow-y: auto; padding: 0 var(--space-2) var(--space-2); }
.hist__label {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  margin: var(--space-2) 0 var(--space-1);
  padding-left: var(--space-2);
  font-size: var(--fs-caption);
  color: var(--text-faint);
}
.row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 7px var(--space-2) 7px var(--space-3);
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  color: var(--text-muted);
  font-size: var(--fs-small);
  cursor: pointer;
  transition: background var(--fast) var(--ease), color var(--fast) var(--ease), border-color var(--fast) var(--ease);
}
.row:hover { background: var(--surface); color: var(--text); }
.row.is-active { background: var(--surface); border-color: var(--border); color: var(--text); font-weight: 500; box-shadow: var(--shadow-xs); }
.row__title { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.row__tools { display: none; align-items: center; gap: 2px; }
.row:hover .row__tools, .row:focus-within .row__tools { display: inline-flex; }
.row__tools button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border: 0;
  border-radius: var(--radius-chip);
  background: transparent;
  color: var(--text-faint);
  cursor: pointer;
}
@media (hover: none) {
  .row.is-active .row__tools { display: inline-flex; }
  .row__tools button { width: 28px; height: 28px; }
}
.row__tools button:hover { background: var(--surface-3); color: var(--text); }
.hist__empty { margin: var(--space-3) var(--space-2); font-size: var(--fs-footnote); color: var(--text-faint); }
.hist__more {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  margin-top: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: 0;
  background: transparent;
  color: var(--text-faint);
  font-family: var(--font);
  font-size: var(--fs-footnote);
  cursor: pointer;
}
.hist__more:hover { color: var(--accent); }
.confirm { margin: 0; font-size: var(--fs-body); line-height: var(--lh-body); color: var(--text-muted); }
</style>
