// store/uploadQueue.ts —— 上传解析队列（应用级，切页不丢）
//
// ★ 解析循环跑在 store 里而不是组件里：离开「上传解析」页签、切到别的
//   管理页、甚至离开 /admin，队列与在途请求都继续；回来原样接着看。
//   串行解析（PDF 解析是 CPU 密集，并发会把后端打满）。
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import api from '@/api/client'
import { parseIssuesFromStats } from '@/features/admin/review/ragReview'
import { t } from '@/locales'

export type QStatus = 'parsing' | 'ready' | 'saving' | 'error'

export interface QItem {
  key: number
  file: File | null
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

export const useUploadQueue = defineStore('uploadQueue', () => {
  const items = ref<QItem[]>([])
  const msg = ref('')
  const savingAll = ref(false)
  /** 跨组件跳转：Admin 层指示条点「前往上传解析」时自增，工作台监听它切页签 */
  const requestUploadTab = ref(0)
  let keySeq = 0
  /** 待解析队列 + 单 runner：多次添加也保持串行 */
  const pending: QItem[] = []
  let running = false

  const parsingCount = computed(() => items.value.filter((q) => q.status === 'parsing').length)
  const readyCount = computed(() => items.value.filter((q) => q.status === 'ready').length)

  async function parseOne(it: QItem) {
    // 排队期间可能已被移除：按 key 查当前项，不在就跳过
    const cur = items.value.find((q) => q.key === it.key)
    if (!cur || cur.status !== 'parsing') return
    try {
      const form = new FormData()
      form.append('file', it.file as File)
      // OCR 大 PDF 可能耗时数分钟：parse 单独放宽超时（后端 600s，前端略长）。
      const res = await api.post('/admin/documents/parse', form, { timeout: 610_000 })
      const live = items.value.find((q) => q.key === it.key)
      if (!live) return // 解析途中被移除：结果丢弃
      live.source_type = res.data.source_type || 'txt'
      live.markdown = res.data.markdown || ''
      live.title = String(res.data.filename || live.filename).replace(/\.[^.]+$/, '')
      live.asset_id = res.data.asset_id || null
      live.parse_issues = parseIssuesFromStats(res.data.parse_stats)
      live.message = (res.data.warnings || []).join('；')
      live.status = 'ready'
    } catch (err: any) {
      const live = items.value.find((q) => q.key === it.key)
      if (!live) return
      live.status = 'error'
      live.message = err.code === 'ECONNABORTED'
        ? t('admin.upload.parseTimeout')
        : (err.message || t('admin.upload.parseFailed'))
    }
  }

  async function run() {
    if (running) return
    running = true
    try {
      while (pending.length) {
        const it = pending.shift()!
        await parseOne(it)
      }
    } finally {
      running = false
    }
  }

  function addFiles(files: File[]) {
    const added: QItem[] = files.map((f) => ({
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
    items.value.push(...added)
    pending.push(...added)
    void run()
  }

  function removeItem(key: number) {
    items.value = items.value.filter((q) => q.key !== key)
  }

  function clearQueue() {
    items.value = []
  }

  return { items, msg, savingAll, parsingCount, readyCount, requestUploadTab, addFiles, removeItem, clearQueue }
})