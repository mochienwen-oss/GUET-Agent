<template>
  <div class="upload-flow">
    <div class="toolbar">
      <label class="btn btn-accent upload-btn">
        <Icon name="upload" :size="15" /> 添加待审文件
        <input
          type="file"
          ref="fileInput"
          accept=".txt,.md,.pdf,.docx,.html,.htm"
          multiple
          @change="onUpload"
          hidden
        />
      </label>
      <span class="hint">支持 .pdf / .docx / .md / .txt / .html，可一次选多份；解析后逐条确认再入库</span>
    </div>

    <p v-if="msg" class="msg">{{ msg }}</p>

    <!-- 多选 → 解析队列 → 逐条可编辑 → 确认入库（入库即进入审核数据） -->
    <section v-if="queue.length" class="panel queue">
      <div class="panel-head">
        <div>
          <h2>待入库 · {{ queue.length }} 份</h2>
          <p>解析完成后可逐条改标题与分类，也可以一起入库</p>
        </div>
        <span class="chip chip-accent">{{ parsingCount }} 份解析中</span>
      </div>

      <div v-for="(it, idx) in queue" :key="it.key" class="qrow">
        <span class="dot" :class="dotClass(it.status)"></span>
        <span class="qn" :title="it.filename">{{ it.title || it.filename }}</span>
        <span class="qs" :class="statusClass(it.status)">{{ statusText(it) }}</span>
        <span class="qacts">
          <button
            class="btn btn-quiet btn-sm"
            :disabled="it.status !== 'ready'"
            @click="editing = idx; reviewTarget = ''"
          >
            编辑
          </button>
          <button class="btn btn-quiet btn-sm" @click="removeItem(idx)">移除</button>
        </span>
      </div>

      <div class="queue-foot">
        <span class="qsum">{{ readyCount }} 份已就绪 · {{ parsingCount }} 份解析中</span>
        <div class="qfoot-acts">
          <button class="btn btn-line" @click="clearQueue">全部取消</button>
          <button class="btn btn-accent" :disabled="!readyCount || savingAll" @click="saveAll">
            {{ savingAll ? '入库中…' : `全部入库（${readyCount}）` }}
          </button>
        </div>
      </div>
    </section>

    <!-- 处理预览／编辑弹窗 -->
    <div v-if="editing !== null && queue[editing]" class="modal-mask" @click.self="editing = null">
      <div class="modal modal-editor">
        <div class="modal-title">处理预览 · {{ queue[editing].filename }}</div>
        <div class="editor-fields">
          <label class="editor-field">
            <span>标题</span>
            <input v-model="queue[editing].title" placeholder="文档标题" />
          </label>
          <label class="editor-field">
            <span>分类</span>
            <input v-model="queue[editing].category" list="upload-cat-list" placeholder="未分类（可输入新分类）" />
          </label>
          <datalist id="upload-cat-list">
            <option v-for="c in categories" :key="c" :value="c" />
          </datalist>
        </div>
        <div class="editor-preview-label">提取结果（Markdown，可编辑后入库）</div>
        <textarea v-model="queue[editing].markdown" class="editor-textarea" spellcheck="false"></textarea>
        <p v-if="reviewTargets(queue[editing].markdown).length" class="hint" role="status">
          OCR 内容需要逐项核对。选择已对照原 PDF 的正文或表格后确认；保存不会自动确认。
        </p>
        <p v-if="queue[editing].message" class="hint" role="status">{{ queue[editing].message }}</p>
        <div class="modal-actions">
          <select v-if="reviewTargets(queue[editing].markdown).length" v-model="reviewTarget" class="review-picker" aria-label="选择已核对的 OCR 内容">
            <option value="">选择已核对的内容</option>
            <option v-for="target in reviewTargets(queue[editing].markdown)" :key="target.key" :value="target.key">{{ target.label }}</option>
          </select>
          <button
            v-if="reviewTargets(queue[editing].markdown).length"
            class="modal-btn cancel"
            :disabled="!reviewTarget"
            @click="markReviewed(editing)"
          >
            确认已核对
          </button>
          <button class="modal-btn cancel" @click="previewPending(editing)">预览实际切块</button>
          <button class="modal-btn cancel" @click="editing = null">取消</button>
          <button
            class="modal-btn ok"
            :disabled="queue[editing].status === 'saving'"
            @click="saveItem(editing)"
          >
            {{ queue[editing].status === 'saving' ? '入库中…' : '确认入库' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 队列分块预览弹窗 -->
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
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import api from '../../api'
import Icon from '../common/Icon.vue'
import { documentPayload, parseIssuesFromStats, reviewTargets, verifyReviewTarget } from '../../utils/ragReview'

type QStatus = 'parsing' | 'ready' | 'saving' | 'error'

interface QItem {
  key: number
  file: File
  filename: string
  source_type: string
  title: string
  category: string
  markdown: string
  status: QStatus
  message: string
  /** 服务器资产标识（原始 PDF 由服务器保存）；入库时绑定到文档版本 */
  asset_id: string | null
  parse_issues: { failed_pages: number[]; empty_pages: number[]; layout_degraded: boolean } | null
}

const emit = defineEmits<{ (e: 'changed'): void }>()

const msg = ref('')
const fileInput = ref<HTMLInputElement>()
const reviewTarget = ref('')

const queue = ref<QItem[]>([])
const savingAll = ref(false)
let keySeq = 0
const editing = ref<number | null>(null)
const previewing = ref<{ title: string } | null>(null)
const chunks = ref<Array<{ chunk_idx: number; heading_path?: string[]; text: string }>>([])
const chunksLoading = ref(false)

/** 分类建议来自知识库现有分类（仅提示，不强制） */
const knownCategories = ref<string[]>([])
const categories = computed(() => knownCategories.value)

const parsingCount = computed(() => queue.value.filter((q) => q.status === 'parsing').length)
const readyCount = computed(() => queue.value.filter((q) => q.status === 'ready').length)

function dotClass(s: QStatus) {
  return s === 'error' ? 'dot-bad' : s === 'ready' ? 'dot-ok' : 'dot-warn'
}
function statusClass(s: QStatus) {
  return s === 'error' ? 'bad' : s === 'parsing' || s === 'saving' ? 'run' : 'wait'
}
function statusText(it: QItem) {
  if (it.status === 'parsing') return '解析中…'
  if (it.status === 'saving') return '入库中…'
  if (it.status === 'error') return it.message || '失败'
  return '待入库'
}

/** 打开面板时拉一次现有分类做建议（父组件 mounted 已有 overview，这里轻量自取） */
async function refreshCategories() {
  try {
    const res = await api.get('/admin/documents')
    knownCategories.value = [...new Set((res.data as Array<{ category?: string }>).map((d) => d.category || '').filter(Boolean))] as string[]
  } catch {
    /* 分类建议失败不阻塞上传 */
  }
}
refreshCategories()

// ★ 一次可以选多份；解析**串行**执行（解析 PDF 是 CPU 密集的，并发会把后端打满）
async function onUpload(e: Event) {
  const input = e.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  if (!files.length) return

  const start = queue.value.length
  queue.value.push(
    ...files.map((f) => ({
      key: ++keySeq,
      file: f,
      filename: f.name,
      source_type: '',
      asset_id: null,
      parse_issues: null,
      title: f.name.replace(/\.[^.]+$/, ''),
      category: '',
      markdown: '',
      status: 'parsing' as QStatus,
      message: '',
    }))
  )

  for (let i = 0; i < files.length; i++) {
    const idx = start + i
    try {
      const form = new FormData()
      form.append('file', files[i])
      // OCR 大 PDF 可能耗时数分钟：parse 单独放宽超时（后端 600s，前端略长）。
      const res = await api.post('/admin/documents/parse', form, { timeout: 610_000 })
      const it = queue.value[idx]
      if (!it) continue
      it.source_type = res.data.source_type || 'txt'
      it.markdown = res.data.markdown || ''
      it.title = String(res.data.filename || it.filename).replace(/\.[^.]+$/, '')
      it.asset_id = res.data.asset_id || null
      it.parse_issues = parseIssuesFromStats(res.data.parse_stats)
      it.message = (res.data.warnings || []).join('；')
      it.status = 'ready'
    } catch (err: any) {
      const it = queue.value[idx]
      if (it) {
        it.status = 'error'
        it.message = err.code === 'ECONNABORTED'
          ? '解析超时：OCR 大文件耗时较长，请重试或拆分文件'
          : (err.message || '解析失败')
      }
    }
  }
}

function removeItem(idx: number) {
  queue.value.splice(idx, 1)
  if (editing.value !== null) {
    if (editing.value === idx) editing.value = null
    else if (editing.value > idx) editing.value -= 1
  }
}

function clearQueue() {
  queue.value = []
  editing.value = null
}

async function saveOne(idx: number): Promise<boolean> {
  const it = queue.value[idx]
  if (!it) return false
  if (!it.title.trim() || !it.markdown.trim()) {
    it.status = 'error'
    it.message = '标题和内容不能为空'
    return false
  }
  it.status = 'saving'
  try {
    await api.post('/admin/documents', documentPayload(it))
    return true
  } catch (e: any) {
    it.status = 'error'
    it.message = e.message || '入库失败'
    return false
  }
}

function markReviewed(idx: number) {
  const it = queue.value[idx]
  if (!it) return
  it.markdown = verifyReviewTarget(it.markdown, reviewTarget.value)
  reviewTarget.value = ''
  it.message = '已确认所选内容；再次修改后需要重新核对。'
}

async function previewPending(idx: number) {
  const it = queue.value[idx]
  if (!it) return
  chunks.value = []
  previewing.value = { title: it.title }
  chunksLoading.value = true
  try {
    const res = await api.post('/admin/documents/preview', {
      title: it.title, content: it.markdown, category: it.category, source_type: it.source_type,
    })
    chunks.value = res.data.chunks
  } catch (err: any) {
    previewing.value = null
    it.message = err.message || '切块预览失败，请检查表格结构'
  } finally {
    chunksLoading.value = false
  }
}

function closePreview() {
  previewing.value = null
}

async function saveItem(idx: number) {
  const ok = await saveOne(idx)
  if (!ok) return
  const title = queue.value[idx]?.title || ''
  removeItem(idx)
  msg.value = `「${title}」已提交后台入库，稍后出现在本方案的待审队列`
  emit('changed')
}

async function saveAll() {
  savingAll.value = true
  msg.value = ''
  let ok = 0
  const failed: string[] = []
  // 倒序走：成功即从队列里摘掉，不会影响还没处理的那些下标
  for (let i = queue.value.length - 1; i >= 0; i--) {
    if (queue.value[i].status !== 'ready') continue
    const title = queue.value[i].title
    if (await saveOne(i)) {
      removeItem(i)
      ok += 1
    } else {
      failed.push(title)
    }
  }
  msg.value = failed.length
    ? `已提交 ${ok} 篇后台入库；${failed.length} 篇提交失败：${failed.join('、')}`
    : `已提交 ${ok} 篇后台入库，稍后出现在待审队列`
  savingAll.value = false
  emit('changed')
}
</script>

<style scoped>
.upload-flow { display: flex; flex-direction: column; gap: 12px; margin-bottom: 16px; }
.toolbar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.msg { font-size: 13px; color: var(--text-muted); }
.hint { font-size: 12px; color: var(--text-faint); line-height: 1.6; }

.btn { height: 36px; padding: 0 14px; border-radius: 8px; font-size: 13px; display: inline-flex; align-items: center; gap: 7px; font-family: var(--font); cursor: pointer; border: none; }
.btn-accent { background: var(--brand-navy); color: #fff; }
.btn-accent:hover:not(:disabled) { background: var(--brand-navy-hover); }
.btn-accent:disabled { opacity: 0.5; }
.btn-line { border: 1px solid var(--border-strong); color: var(--text); background: var(--surface); }
.btn-line:hover:not(:disabled) { background: var(--surface-2); }
.btn-line:disabled { opacity: 0.5; }
.btn-quiet { background: transparent; color: var(--text-muted); padding: 0 8px; height: 28px; }
.btn-quiet:hover:not(:disabled) { color: var(--text); background: var(--surface-2); }
.btn-sm { font-size: 12px; }

.panel { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; }
.panel-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.panel-head h2 { font-size: 14px; font-weight: 600; }
.panel-head p { font-size: 12px; color: var(--text-faint); margin-top: 2px; }
.chip-accent { font-size: 11px; color: var(--accent-ink); background: var(--accent-soft); border: 1px solid var(--accent-border); border-radius: 5px; padding: 1px 8px; }

.dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.dot-ok { background: var(--success); }
.dot-warn { background: var(--data-fill); }
.dot-bad { background: var(--seal); }
.queue .panel-head { margin-bottom: 12px; }
.qrow { display: flex; align-items: center; gap: 10px; padding: 8px 0; border-bottom: 1px dashed var(--border); font-size: 13px; }
.qn { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text); }
.qs { font-size: 12px; color: var(--text-faint); white-space: nowrap; }
.qs.wait { color: var(--text-faint); }
.qs.run { color: var(--data); }
.qs.bad { color: var(--seal); }
.qacts { display: flex; gap: 6px; }
.queue-foot { display: flex; align-items: center; justify-content: space-between; padding-top: 10px; }
.qsum { font-size: 12px; color: var(--text-faint); }
.qfoot-acts { display: flex; gap: 8px; }

.modal-mask { position: fixed; inset: 0; background: rgba(15, 28, 48, 0.45); display: grid; place-items: center; z-index: 50; }
.modal { background: var(--surface); border-radius: 14px; padding: 20px 22px; width: min(440px, calc(100vw - 48px)); box-shadow: var(--shadow-lg); }
.modal-editor { width: min(860px, calc(100vw - 64px)); }
.modal-chunks { width: min(720px, calc(100vw - 64px)); }
.modal-title { font-size: 15px; font-weight: 600; }
.modal-desc { font-size: 13px; color: var(--text-muted); margin-top: 6px; }
.modal-hint { font-size: 12px; color: var(--text-faint); margin-top: 4px; }
.editor-fields { display: flex; gap: 12px; margin-top: 14px; }
.editor-field { flex: 1; display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--text-faint); }
.editor-field input { height: 32px; border: 1px solid var(--border-strong); border-radius: 6px; padding: 0 10px; font-size: 13px; font-family: var(--font); color: var(--text); }
.editor-preview-label { font-size: 12px; color: var(--text-faint); margin: 12px 0 6px; }
.editor-textarea { width: 100%; height: 320px; border: 1px solid var(--border-strong); border-radius: 8px; padding: 10px 12px; font-size: 12.5px; line-height: 1.7; font-family: var(--font); color: var(--text); resize: vertical; background: var(--surface-2); }
.modal-actions { display: flex; justify-content: flex-end; align-items: center; gap: 8px; margin-top: 16px; flex-wrap: wrap; }
.modal-btn { height: 32px; padding: 0 14px; border-radius: 8px; font-size: 13px; font-family: var(--font); cursor: pointer; border: 1px solid var(--border-strong); background: var(--surface); color: var(--text); }
.modal-btn.ok { background: var(--brand-navy); border-color: var(--brand-navy); color: #fff; }
.modal-btn.ok:hover:not(:disabled) { background: var(--brand-navy-hover); }
.modal-btn.danger { color: var(--seal); border-color: var(--seal); }
.review-picker { height: 32px; border: 1px solid var(--border-strong); border-radius: 8px; font-size: 12px; font-family: var(--font); max-width: 260px; }

.chunks-list { max-height: 420px; overflow-y: auto; margin-top: 12px; display: flex; flex-direction: column; gap: 8px; }
.chunk { display: flex; gap: 8px; padding: 8px 10px; background: var(--surface-2); border: 1px solid var(--border); border-radius: 8px; font-size: 12.5px; line-height: 1.7; color: var(--text); white-space: pre-wrap; }
.chunk-idx { color: var(--text-faint); font-variant-numeric: tabular-nums; flex-shrink: 0; }
.chunks-loading { font-size: 12px; color: var(--text-faint); text-align: center; padding: 16px; }
</style>
