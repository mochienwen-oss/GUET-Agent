<template>
  <div class="doc-manager">
    <datalist id="cat-list">
      <option v-for="c in categories" :key="c" :value="c" />
    </datalist>

    <div class="toolbar">
      <span class="hint">文档在「数据审核」中添加入库；这里维护已入库文档（分类 / 删除 / 重索引）</span>
      <div class="actions">
        <button class="btn btn-line" :disabled="syncing" @click="onSync">
          <Icon name="refresh" :size="14" /> {{ syncing ? '对账中…' : '同步文档列表' }}
        </button>
        <button class="btn btn-line" @click="load"><Icon name="refresh" :size="14" /> 刷新</button>
      </div>
    </div>

    <p v-if="msg" class="msg">{{ msg }}</p>

    <!-- 按分类分组 -->
    <div v-if="docs.length === 0" class="empty-state">
      <strong>知识库还是空的</strong>
      到「数据审核」添加待审文件并确认入库，文档会出现在这里
    </div>

    <div v-for="g in groups" :key="g.name" class="panel cat-group">
      <div class="cat-head" @click="toggle(g.name)">
        <span class="cat-fold">
          <Icon :name="isCollapsed(g.name) ? 'chevronRight' : 'chevronDown'" :size="13" />
        </span>
        <Icon name="folder" :size="15" class="cat-icon" />
        <span class="cat-name">{{ g.name || '未分类' }}</span>
        <span class="cat-count num">{{ g.items.length }} 篇</span>
        <button
          v-if="g.name"
          class="cat-rename"
          title="重命名分类"
          @click.stop="openRenameCategory(g.name)"
        >
          <Icon name="edit" :size="13" />
        </button>
      </div>
      <div v-if="!isCollapsed(g.name)" class="cat-body">
        <div v-for="d in g.items" :key="d.kind + d.id" class="doc-row">
          <Icon name="file" :size="15" class="doc-ic" />
          <span class="doc-title" :title="d.title">{{ d.title }}</span>
          <span v-if="d.pending" class="mini badge-pending num" :title="'有 ' + d.pending + ' 项待人工审核'"
                @click="emit('review', d)">待审 {{ d.pending }}</span>
          <span v-else-if="d.kind === 'corpus' && d.verified" class="mini badge-ok num">已核 {{ d.verified }}</span>
          <div class="row-actions">
            <template v-if="d.kind === 'corpus'">
              <button class="mini" @click="onPreview(d)">预览</button>
              <button class="mini" @click="metadataEditing = d as any">来源信息</button>
              <button class="mini" @click="openMove(d)">移动</button>
            </template>
            <button v-else class="mini" @click="emit('review', d)">去审核</button>
            <button class="mini danger" @click="confirmDelete(d)">删除</button>
          </div>
        </div>
      </div>
    </div>

    <SourceMetadataEditor v-if="metadataEditing" :document="metadataEditing" @close="metadataEditing = null" @saved="metadataSaved" />

    <!-- 分类重命名弹窗 -->
    <div v-if="renamingCat" class="modal-mask" @click.self="cancelRenameCategory">
      <div class="modal">
        <div class="modal-title">重命名分类</div>
        <div class="modal-desc">将分类「{{ renamingCat.from }}」重命名为：</div>
        <input
          v-model="renamingCat.to"
          class="modal-input"
          placeholder="新分类名"
          @keydown.enter.prevent="confirmRenameCategory"
        />
        <div class="modal-actions">
          <button class="modal-btn cancel" @click="cancelRenameCategory">取消</button>
          <button class="modal-btn ok" :disabled="!renamingCat.to.trim()" @click="confirmRenameCategory">
            确定
          </button>
        </div>
      </div>
    </div>

    <!-- 移动分类弹窗 -->
    <div v-if="moving" class="modal-mask" @click.self="cancelMove">
      <div class="modal">
        <div class="modal-title">移动分类</div>
        <div class="modal-desc">将「{{ moving.doc.title }}」移动到：</div>
        <input
          v-model="moving.category"
          class="modal-input"
          list="cat-list"
          placeholder="未分类"
          @keydown.enter.prevent="confirmMove"
        />
        <div class="modal-actions">
          <button class="modal-btn cancel" @click="cancelMove">取消</button>
          <button class="modal-btn ok" @click="confirmMove">确定</button>
        </div>
      </div>
    </div>

    <!-- 分块预览弹窗 -->
    <div v-if="previewing" class="modal-mask" @click.self="closePreview">
      <div class="modal modal-chunks">
        <div class="modal-title">分块预览 · {{ previewing.title }}</div>
        <div class="modal-hint">共 {{ chunks.length }} 个分块 · 显示检索及 LLM 使用的证据文本</div>
        <div class="chunks-list">
          <div v-for="(c, i) in chunks" :key="i" class="chunk">
            <span class="chunk-idx num">#{{ c.chunk_idx }}</span>
            <span class="chunk-text">{{ c.heading_path?.length ? c.heading_path.join(' / ') + '\n\n' : '' }}{{ c.text }}</span>
          </div>
          <div v-if="chunksLoading" class="chunks-loading">加载中…</div>
          <div v-else-if="chunks.length === 0" class="chunks-loading">无分块数据</div>
        </div>
        <div class="modal-actions">
          <button class="modal-btn cancel" @click="closePreview">关闭</button>
        </div>
      </div>
    </div>

    <!-- 通用确认弹窗 -->
    <div v-if="confirmBox" class="modal-mask" @click.self="cancelConfirm">
      <div class="modal">
        <div class="modal-title">{{ confirmBox.title }}</div>
        <div class="modal-desc">{{ confirmBox.desc }}</div>
        <div class="modal-actions">
          <button class="modal-btn cancel" @click="cancelConfirm">取消</button>
          <button class="modal-btn danger" :disabled="confirmBox.running" @click="runConfirm">
            {{ confirmBox.running ? '处理中…' : '确定' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import api from '../../api'
import { fetchAssets, type AssetRow } from '../../api/review'
import Icon from '../common/Icon.vue'
import SourceMetadataEditor from './SourceMetadataEditor.vue'
import type { SourceMetadata } from '../../types/chat'

interface Doc {
  id: number
  title: string
  source_type: string
  chunk_count: number
  status: string
  category: string
  uploaded_at?: string
  source_metadata?: SourceMetadata
}

interface ConfirmState {
  title: string
  desc: string
  running: boolean
  run: () => Promise<void>
}

const emit = defineEmits<{ (e: 'changed'): void; (e: 'review', asset: AssetRow): void }>()
const docs = ref<AssetRow[]>([])
const metadataEditing = ref<Doc | null>(null)
async function metadataSaved() { metadataEditing.value = null; await load() }
const msg = ref('')
const syncing = ref(false)

const moving = ref<{ doc: AssetRow; category: string } | null>(null)
const previewing = ref<Record<string, unknown> | null>(null)
const chunks = ref<Array<{ chunk_idx: number; parent_id?: string | number; heading_path?: string[]; text: string }>>([])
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

function isCollapsed(name: string) {
  return !!collapsed.value[name]
}

async function load() {
  docs.value = (await fetchAssets()).assets
}

/** bug③ 的入口：把灌库脚本写进 Qdrant、却没进 MySQL 的文档补出来。 */
async function onSync() {
  syncing.value = true
  msg.value = ''
  try {
    const res = await api.post('/admin/documents/sync')
    const d = res.data || {}
    const parts = [`补录 ${d.created ?? 0} 篇`, `修正块数 ${d.repaired ?? 0} 篇`]
    if (d.orphans?.length) parts.push(`${d.orphans.length} 篇在向量库已无对应向量（未自动删除）`)
    msg.value = `对账完成：${parts.join('，')}`
    await load()
    emit('changed')
  } catch (e: any) {
    msg.value = e.message || '同步失败'
  } finally {
    syncing.value = false
  }
}

function openMove(d: AssetRow) {
  moving.value = { doc: d, category: d.category }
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
    msg.value = e.message || '移动失败'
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
    msg.value = e.message || '读取分块失败'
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
    msg.value = `分类「${from}」已重命名为「${to}」`
    renamingCat.value = null
    await load()
  } catch (e: any) {
    msg.value = e.message || '重命名失败'
  }
}

function confirmDelete(d: AssetRow) {
  // 删除语义按数据来源分发（培养方案不在 documents 表里，走专用级联端点）
  const isPlan = d.kind === 'plan'
  confirmBox.value = {
    title: isPlan ? '删除培养方案' : '删除文档',
    desc: isPlan
      ? `删除培养方案「${d.title}」？将级联删除其全部结构化数据与规则向量。`
      : `删除文档「${d.title}」？将同步删除其全部向量。`,
    running: false,
    run: async () => {
      try {
        if (isPlan) await api.delete(`/admin/review/plan/${d.id}`)
        else await api.delete(`/admin/documents/${d.id}`)
        msg.value = '删除成功'
        await load()
        emit('changed')
      } catch (e: any) {
        msg.value = e.message || '删除失败'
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
  gap: 16px;
}

.toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.upload-btn {
  cursor: pointer;
}
.hint {
  font-size: 13px;
  color: var(--text-muted);
  flex: 1;
  min-width: 200px;
}
.actions {
  display: flex;
  gap: 8px;
}

/* —— 通用按钮 —— */
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 38px;
  padding: 0 15px;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 500;
  white-space: nowrap;
}
.btn-accent {
  background: var(--accent);
  color: #fff;
}
.btn-accent:hover:not(:disabled) {
  background: var(--accent-hover);
}
.btn-accent:disabled {
  background: var(--surface-2);
  color: var(--text-faint);
}
.btn-line {
  border: 1px solid var(--border-strong);
  color: var(--text);
}
.btn-line:hover:not(:disabled) {
  background: var(--surface-2);
}
.btn-line:disabled {
  color: var(--text-faint);
}
.btn-quiet {
  color: var(--text-muted);
}
.btn-quiet:hover:not(:disabled) {
  background: var(--surface-2);
  color: var(--text);
}
.btn-quiet:disabled {
  color: var(--text-faint);
  opacity: 0.55;
}
.btn-sm {
  height: 32px;
  padding: 0 12px;
  font-size: 13px;
}

.msg {
  color: var(--accent-ink);
  background: var(--accent-soft);
  border: 1px solid var(--accent-border);
  border-radius: 10px;
  padding: 10px 14px;
  font-size: 13px;
}

.panel {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  overflow: hidden;
}
.panel-head {
  padding: 16px 20px;
  border-bottom: 1px solid var(--border);
}
.panel-head h2 {
  font-size: 15px;
  font-weight: 600;
  letter-spacing: -0.01em;
}
.panel-head p {
  font-size: 13px;
  color: var(--text-muted);
  margin-top: 2px;
}

.chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 12px;
  color: var(--text-muted);
  background: var(--surface);
  white-space: nowrap;
}
.chip-accent {
  background: var(--accent-soft);
  border-color: var(--accent-border);
  color: var(--accent-ink);
}
.dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}
.dot-ok {
  background: var(--success);
}
.dot-warn {
  background: var(--warn);
}
.dot-bad {
  background: var(--danger);
}

/* —— 上传队列 —— */
.queue .panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.qrow {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 13px 20px;
  border-bottom: 1px solid var(--border);
}
.qn {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14px;
}
.qs {
  flex-shrink: 0;
  font-size: 12px;
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.qs.wait {
  color: var(--text-faint);
}
.qs.run {
  color: var(--accent-ink);
}
.qs.bad {
  color: var(--danger);
}
.qacts {
  display: flex;
  gap: 2px;
  flex-shrink: 0;
}
.queue-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 20px;
  background: var(--surface-2);
}
.qsum {
  font-size: 13px;
  color: var(--text-muted);
}
.qfoot-acts {
  display: flex;
  gap: 8px;
}

/* —— 空状态 —— */
.empty-state {
  padding: 44px 20px;
  text-align: center;
  color: var(--text-faint);
  font-size: 13px;
  line-height: 1.7;
  background: var(--surface);
  border: 1px dashed var(--border-strong);
  border-radius: 14px;
}
.empty-state strong {
  display: block;
  color: var(--text-muted);
  font-size: 15px;
  font-weight: 500;
  margin-bottom: 4px;
}

/* —— 分类分组 —— */
.cat-head {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 12px 16px;
  background: var(--surface-2);
  cursor: pointer;
  user-select: none;
  font-size: 14px;
}
.cat-fold {
  display: inline-flex;
  align-items: center;
  color: var(--text-muted);
  width: 14px;
}
.cat-icon {
  color: var(--text-faint);
}
.cat-name {
  font-weight: 500;
}
.cat-count {
  margin-left: auto;
  color: var(--text-faint);
  font-size: 12px;
  font-weight: 400;
}
.cat-rename {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 6px;
  color: var(--text-muted);
  background: transparent;
}
.cat-rename:hover {
  background: var(--surface-3);
  color: var(--accent-ink);
}
.cat-body {
  background: var(--surface);
}
.doc-row {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 12px 16px;
  border-top: 1px solid var(--border);
  font-size: 14px;
}
.doc-ic {
  color: var(--text-faint);
}
.doc-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.doc-meta {
  flex-shrink: 0;
  color: var(--text-faint);
  font-size: 12px;
}
.doc-meta b {
  font-weight: 600;
  color: var(--text-muted);
}
.doc-time {
  flex-shrink: 0;
  color: var(--text-faint);
  font-size: 12px;
}
.row-actions {
  flex-shrink: 0;
  display: flex;
  gap: 2px;
}
.mini {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 32px;
  padding: 0 11px;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: var(--surface);
  color: var(--text-muted);
  font-size: 13px;
}
.mini:hover {
  border-color: var(--border-strong);
  color: var(--text);
  background: var(--surface-2);
}
.mini.danger:hover {
  color: var(--danger);
  border-color: var(--danger);
  background: transparent;
}

/* —— 弹窗 —— */
.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(12, 14, 22, 0.42);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: var(--z-modal);
}
[data-theme='dark'] .modal-mask {
  background: rgba(0, 0, 0, 0.6);
}
.modal {
  width: 360px;
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 20px;
  padding: 22px;
  box-shadow: var(--shadow-lg);
}
.modal-chunks {
  width: 660px;
  max-width: 92vw;
  max-height: 82vh;
  display: flex;
  flex-direction: column;
}
.modal-editor {
  width: 780px;
  max-width: 94vw;
  height: 84vh;
  display: flex;
  flex-direction: column;
}
.modal-title {
  font-weight: 600;
  font-size: 15px;
  margin-bottom: 8px;
}
.modal-desc {
  font-size: 13px;
  color: var(--text-muted);
  margin-bottom: 14px;
  line-height: 1.7;
}
.modal-hint {
  font-size: 12px;
  color: var(--text-faint);
  margin-bottom: 10px;
}
.modal-input {
  width: 100%;
  height: 42px;
  padding: 0 13px;
  border: 1px solid var(--border-strong);
  border-radius: 10px;
  background: var(--surface);
  color: var(--text);
  font-size: 14px;
  margin-bottom: 16px;
}
.modal-input:focus {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft);
}
.editor-fields {
  display: flex;
  gap: 12px;
  margin-bottom: 12px;
}
.editor-field {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  color: var(--text-muted);
}
.editor-field input {
  height: 42px;
  padding: 0 13px;
  border: 1px solid var(--border-strong);
  border-radius: 10px;
  background: var(--surface);
  color: var(--text);
  font-size: 14px;
}
.editor-field input:focus {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft);
}
.editor-preview-label {
  font-size: 13px;
  color: var(--text-muted);
  margin-bottom: 8px;
}
.editor-textarea {
  flex: 1;
  width: 100%;
  padding: 13px;
  border: 1px solid var(--border-strong);
  border-radius: 10px;
  background: var(--surface);
  color: var(--text);
  font-family: ui-monospace, 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
  font-size: 13px;
  line-height: 1.7;
  resize: none;
  margin-bottom: 14px;
}
.editor-textarea:focus {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft);
}
.chunks-list {
  overflow-y: auto;
  flex: 1;
  margin-bottom: 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 120px;
}
.chunk {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 11px 13px;
  display: flex;
  gap: 11px;
}
.chunk-idx {
  flex-shrink: 0;
  font-weight: 600;
  color: var(--accent-ink);
  font-size: 12px;
}
.chunk-text {
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
}
.chunks-loading {
  color: var(--text-faint);
  text-align: center;
  padding: 20px;
  font-size: 13px;
}
.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.modal-editor .modal-actions {
  flex-wrap: wrap;
}
.review-picker {
  min-width: 0;
  max-width: 100%;
  height: 38px;
  border: 1px solid var(--border-strong);
  border-radius: 8px;
  padding: 0 10px;
  background: var(--surface);
  color: var(--text);
}
.modal-btn {
  height: 38px;
  padding: 0 16px;
  border-radius: 8px;
  font-size: 14px;
}
.modal-btn.cancel {
  background: var(--surface-2);
  color: var(--text);
}
.modal-btn.cancel:hover {
  background: var(--surface-3);
}
.modal-btn.ok {
  background: var(--accent);
  color: #fff;
}
.modal-btn.ok:hover:not(:disabled) {
  background: var(--accent-hover);
}
.modal-btn.ok:disabled {
  background: var(--surface-2);
  color: var(--text-faint);
}
.modal-btn.danger {
  background: var(--danger);
  color: #fff;
}
.modal-btn.danger:disabled {
  opacity: 0.6;
}
</style>

.badge-pending {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 32px;
  padding: 0 10px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--data);
  background: var(--data-soft);
  border: 1px solid var(--data-fill);
  border-radius: 7px;
  cursor: pointer;
  flex-shrink: 0;
}
.badge-ok {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 32px;
  padding: 0 10px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--text-faint);
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 7px;
  flex-shrink: 0;
}
