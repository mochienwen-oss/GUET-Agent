<template>
  <div class="doc-manager">
    <datalist id="cat-list">
      <option v-for="c in categories" :key="c" :value="c" />
    </datalist>

    <DocToolbar @refresh="load" />

    <p v-if="msg" class="msg">{{ msg }}</p>

    <!-- 按分类分组 -->
    <DocTable
      :groups="groups"
      :collapsed="collapsed"
      @toggle="toggle"
      @review="onReview"
      @preview="onPreview"
      @edit-metadata="openMetadata"
      @move="openMove"
      @delete="confirmDelete"
      @rename-category="openRenameCategory"
    />

    <SourceMetadataEditor v-if="metadataEditing" :document="metadataEditing" @close="metadataEditing = null" @saved="metadataSaved" />

    <!-- 分类重命名弹窗 -->
    <DocRenameCategoryDialog
      v-if="renamingCat"
      :from="renamingCat.from"
      :to="renamingCat.to"
      @update:to="updateRenameTo"
      @cancel="cancelRenameCategory"
      @confirm="confirmRenameCategory"
    />

    <!-- 移动分类弹窗 -->
    <DocMoveDialog
      v-if="moving"
      :title="moving.doc.title"
      :category="moving.category"
      @update:category="updateMoveCategory"
      @cancel="cancelMove"
      @confirm="confirmMove"
    />

    <!-- 分块预览弹窗 -->
    <DocChunksDialog
      v-if="previewing"
      :title="previewing.title"
      :chunks="chunks"
      :loading="chunksLoading"
      @close="closePreview"
    />

    <!-- 通用确认弹窗 -->
    <DocConfirmDialog
      v-if="confirmBox"
      :title="confirmBox.title"
      :desc="confirmBox.desc"
      :running="confirmBox.running"
      @cancel="cancelConfirm"
      @confirm="runConfirm"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import api from '@/api/client'
import { fetchAssets, type AssetRow } from '@/features/admin/review/api'
import DocChunksDialog from '@/features/admin/catalog/components/DocChunksDialog.vue'
import DocConfirmDialog from '@/features/admin/catalog/components/DocConfirmDialog.vue'
import DocMoveDialog from '@/features/admin/catalog/components/DocMoveDialog.vue'
import DocRenameCategoryDialog from '@/features/admin/catalog/components/DocRenameCategoryDialog.vue'
import DocTable from '@/features/admin/catalog/components/DocTable.vue'
import DocToolbar from '@/features/admin/catalog/components/DocToolbar.vue'
import SourceMetadataEditor from '@/features/admin/catalog/components/SourceMetadataEditor.vue'
import { useI18n } from 'vue-i18n'

interface ConfirmState {
  title: string
  desc: string
  running: boolean
  run: () => Promise<void>
}

interface PreviewDoc {
  id: number
  title: string
  source_type: string
  category: string
  status: string
  chunk_count: number
}

interface Chunk {
  chunk_idx: number
  parent_id?: string | number
  heading_path?: string[]
  text: string
}

const emit = defineEmits<{ (e: 'changed'): void; (e: 'review', asset: AssetRow): void }>()
const { t } = useI18n()
const docs = ref<AssetRow[]>([])
const metadataEditing = ref<AssetRow | null>(null)
async function metadataSaved() { metadataEditing.value = null; await load() }
const msg = ref('')

const moving = ref<{ doc: AssetRow; category: string } | null>(null)
const previewing = ref<PreviewDoc | null>(null)
const chunks = ref<Chunk[]>([])
const chunksLoading = ref(false)
const confirmBox = ref<ConfirmState | null>(null)
const collapsed = ref<Record<string, boolean>>({})
const renamingCat = ref<{ from: string; to: string } | null>(null)

const categories = computed(() =>
  Array.from(new Set(docs.value.map((d) => d.category || '').filter(Boolean)))
)

const groups = computed(() => {
  const map = new Map<string, AssetRow[]>()
  for (const d of docs.value) {
    const cat = d.category || ''
    if (!map.has(cat)) map.set(cat, [])
    map.get(cat)!.push(d)
  }
  return [...map.entries()]
    .map(([name, items]) => ({ name, items: items as AssetRow[] }))
    .sort((a, b) => {
      if (a.name === '') return 1
      if (b.name === '') return -1
      return a.name.localeCompare(b.name, 'zh')
    })
})

function toggle(name: string) {
  collapsed.value = { ...collapsed.value, [name]: !collapsed.value[name] }
}

function onReview(asset: AssetRow) {
  emit('review', asset)
}

function openMetadata(d: AssetRow) {
  metadataEditing.value = d
}

/** bug③ 的历史入口已随离线灌库链废弃删除；文档列表以审核台入库为准。 */
async function load() {
  docs.value = (await fetchAssets()).assets
}

function openMove(d: AssetRow) {
  moving.value = { doc: d, category: d.category }
}

function updateMoveCategory(category: string) {
  if (moving.value) moving.value.category = category
}

function cancelMove() {
  moving.value = null
}

async function confirmMove() {
  if (!moving.value) return
  try {
    await api.patch(`/admin/documents/${moving.value.doc.id}`, {
      category: moving.value.category.trim(),
    })
    moving.value = null
    await load()
  } catch (e: any) {
    msg.value = e.message || t('adminDocs.docManager.moveError')
  }
}

async function onPreview(d: AssetRow) {
  previewing.value = { id: d.id, title: d.title, source_type: 'md', category: d.category,
                       status: 'ready', chunk_count: 0 }
  chunks.value = []
  chunksLoading.value = true
  try {
    const res = await api.get(`/admin/documents/${d.id}/chunks`)
    chunks.value = res.data.chunks || []
  } catch (e: any) {
    msg.value = e.message || t('adminDocs.docManager.chunkError')
  } finally {
    chunksLoading.value = false
  }
}

function closePreview() {
  previewing.value = null
}

function openRenameCategory(name: string) {
  renamingCat.value = { from: name, to: name }
}

function updateRenameTo(to: string) {
  if (renamingCat.value) renamingCat.value.to = to
}

function cancelRenameCategory() {
  renamingCat.value = null
}

async function confirmRenameCategory() {
  if (!renamingCat.value) return
  const from = renamingCat.value.from
  const to = renamingCat.value.to.trim()
  if (!to || to === from) {
    renamingCat.value = null
    return
  }
  try {
    await api.patch('/admin/categories', { old_name: from, new_name: to })
    msg.value = t('adminDocs.docManager.renamed', { from, to })
    renamingCat.value = null
    await load()
  } catch (e: any) {
    msg.value = e.message || t('adminDocs.docManager.renameError')
  }
}

function confirmDelete(d: AssetRow) {
  // 删除语义按数据来源分发（培养方案不在 documents 表里，走专用级联端点）
  const isPlan = d.kind === 'plan'
  confirmBox.value = {
    title: isPlan ? t('adminDocs.docManager.deletePlanTitle') : t('adminDocs.docManager.deleteDocTitle'),
    desc: isPlan
      ? t('adminDocs.docManager.deletePlanDesc', { title: d.title })
      : t('adminDocs.docManager.deleteDocDesc', { title: d.title }),
    running: false,
    run: async () => {
      try {
        if (isPlan) await api.delete(`/admin/review/plan/${d.id}`)
        else await api.delete(`/admin/documents/${d.id}`)
        msg.value = t('adminDocs.docManager.deleted')
        await load()
        emit('changed')
      } catch (e: any) {
        msg.value = e.message || t('adminDocs.docManager.deleteError')
      }
    },
  }
}

async function runConfirm() {
  if (!confirmBox.value || confirmBox.value.running) return
  confirmBox.value.running = true
  await confirmBox.value.run()
  confirmBox.value = null
}

function cancelConfirm() {
  if (confirmBox.value?.running) return
  confirmBox.value = null
}

onMounted(load)
</script>

<style scoped>
.doc-manager {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.msg {
  color: var(--accent-ink);
  background: var(--accent-soft);
  border: 1px solid var(--accent-border);
  border-radius: var(--radius-lg);
  padding: 10px 14px;
  font-size: var(--fs-small);
}
</style>
