<script setup lang="ts">
// IdentitySection —— 身份：昵称就地编辑，账号只读且脱敏。
// 就地编辑而不是弹窗：单项改动弹窗会让「改一个字」变成三步。
import { computed, nextTick, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '@/components/common/Icon.vue'
import AppRow from '@/components/ui/AppRow.vue'
import AppSection from '@/components/ui/AppSection.vue'
import { useAuthStore } from '@/stores/auth'

defineProps<{ no: string }>()

const { t } = useI18n()
const auth = useAuthStore()

const editing = ref(false)
const nameInput = ref('')
const nameEl = ref<HTMLInputElement>()
const busy = ref(false)
const error = ref('')

const maskedUsername = computed(() => {
  const value = auth.user?.username || ''
  return value.length > 4 ? value.slice(0, 2) + '****' + value.slice(-2) : value || '—'
})
const roleLabel = computed(() => t(auth.isAdmin ? 'profile.role.admin' : 'profile.role.user'))

async function startEdit() {
  nameInput.value = auth.user?.name || ''
  editing.value = true
  error.value = ''
  await nextTick()
  nameEl.value?.focus()
  nameEl.value?.select()
}

function cancelEdit() {
  editing.value = false
  error.value = ''
}

async function saveName() {
  const value = nameInput.value.trim()
  if (!value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await auth.updateProfile(value)
    editing.value = false
  } catch (e) {
    error.value = (e as Error)?.message || t('profile.name.failed')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <AppSection id="sec-identity" :no="no" :title="$t('profile.section.identity')">
    <AppRow :label="$t('profile.field.name')">
      <template v-if="!editing">
        <span class="value">{{ auth.user?.name || '—' }}</span>
        <button class="edit" type="button" :aria-label="$t('profile.name.edit')" :title="$t('profile.name.edit')" @click="startEdit">
          <Icon name="edit" :size="14" />
        </button>
      </template>
      <template v-else>
        <label class="edit-field floating-field">
          <input
            ref="nameEl"
            v-model="nameInput"
            class="edit-input floating-field__control"
            maxlength="64"
            placeholder=" "
            @keydown.enter.prevent="saveName"
            @keydown.esc.prevent="cancelEdit"
          />
          <span class="floating-field__label">{{ $t('profile.field.name') }}</span>
        </label>
        <button class="mini" type="button" :disabled="busy" @click="saveName">{{ $t('profile.name.save') }}</button>
        <button class="mini ghost" type="button" @click="cancelEdit">{{ $t('profile.name.cancel') }}</button>
      </template>
    </AppRow>

    <AppRow :label="$t('profile.field.account')">
      <span class="value tabular">{{ maskedUsername }}</span>
    </AppRow>

    <AppRow :label="$t('profile.field.role')" last>
      <span class="value">{{ roleLabel }}</span>
    </AppRow>

    <p v-if="error" class="error" role="alert">{{ error }}</p>
  </AppSection>
</template>

<style scoped>
.value {
  font-size: var(--fs-body);
  color: var(--text);
}

.edit {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: none;
  color: var(--text-faint);
  cursor: pointer;
}

.edit:hover {
  background: var(--surface-2);
  color: var(--accent);
}

.edit-field {
  width: min(280px, 100%);
  --floating-inset: calc(var(--space-3) + 1px);
}

.edit-input {
  width: 100%;
  height: 34px;
  padding: 0 var(--space-3);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-md);
  background: var(--surface);
  font: inherit;
  font-size: var(--fs-body);
  color: var(--text);
}

.edit-input:focus-visible {
  outline: none;
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft);
}

.mini {
  height: 30px;
  padding: 0 var(--space-3);
  border: 1px solid var(--accent);
  border-radius: var(--radius-md);
  background: var(--accent);
  font: inherit;
  font-size: var(--fs-small);
  color: var(--text-on-accent);
  cursor: pointer;
}

.mini:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.mini.ghost {
  border-color: var(--border-strong);
  background: var(--surface);
  color: var(--text-muted);
}

.error {
  margin: var(--space-3) 0 0;
  font-size: var(--fs-small);
  color: var(--danger);
}
</style>
