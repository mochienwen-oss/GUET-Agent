// api/review.ts —— 数据审核工作台（信号驱动的人工审核，spec 2026-11-11）
//
// ★ 程序只列事实：队列由后端确定性规则生成；裁决动作 verify/correct/reject
//   全部由人触发，correct 的 value 必须来自人工键入（后端强制，前端不做预填）。
import api from '.'

export type ReviewScope = 'plan' | 'corpus'
export type ReviewAction = 'verify' | 'correct' | 'reject'
/** 审核台内容分类（按块内容，而非文件来源） */
export type ContentType = 'table' | 'text' | 'image'

export const CONTENT_TYPE_LABELS: Record<ContentType, string> = {
  table: '表格', text: '文本', image: '图片',
}

export interface QueueItem {
  scope: ReviewScope
  kind: string
  severity: 'high' | 'mid'
  plan_id?: number
  document_id?: number
  table?: string
  /** 行主键（decide 定位 DB 行）；row_id 是锚点字符串 */
  pk?: number
  row_id?: number | string
  anchor?: { page?: number; table_id?: string; row_id?: string }
  extracted?: Record<string, unknown>
  content_hash?: string
  source_sha256?: string
  chunk_index?: number
  chunk_sha256?: string
  /** corpus 队列项：块全文（铁律 §0.3 审核卡必须显示原文） */
  chunk_text?: string
  char_count?: number
  /** 内容分类：表格/文本/图片（plan 行恒为 table） */
  content_type?: ContentType
  human_reason: string
  title?: string
}

export interface CorpusReport {
  chunk_count: number
  signals: Record<string, number>
  length_stats: { min?: number; median?: number; max?: number }
  rejected: Array<Record<string, unknown>>
}

export interface DecideBody {
  scope: ReviewScope
  action: ReviewAction
  items: QueueItem[]
  field?: string
  value?: number | string
  reason?: string
  by_content_hash?: boolean
}

/** 信号 kind → 中文标签（与后端 _REASON_TEMPLATES 一一对应） */
export const PLAN_KIND_LABELS: Record<string, string> = {
  course_null_credit: '空学分课程',
  course_zero_credit: '课程学分异常',
  module_placeholder: '模块归属待定',
  rule_pending: '规则待审',
  stat_pending: '统计待审',
  term_missing: '开课学期缺失',
}

export const CORPUS_KIND_LABELS: Record<string, string> = {
  ocr_unverified: 'OCR 未核验',
  fragment_block: '碎片块',
  mid_sentence_cut: '句中截断',
  table_orphan: '孤表行',
  article_gap: '条款跳号',
  page_residue: '页眉页脚残留',
  near_duplicate: '相邻块高重复',
  char_anomaly: '乱码字符',
}

export function kindLabel(item: QueueItem): string {
  return (item.scope === 'plan' ? PLAN_KIND_LABELS : CORPUS_KIND_LABELS)[item.kind] ?? item.kind
}

/** plan/correct 的字段白名单（与后端 _CORRECTABLE 同源；新增须两端同步） */
export const CORRECTABLE_FIELDS: Record<string, Array<{ key: string; label: string }>> = {
  plan_courses: [
    { key: 'credits', label: '学分 credits' },
    { key: 'total_hours', label: '总学时 total_hours' },
    { key: 'theory_hours', label: '理论学时 theory_hours' },
    { key: 'experiment_hours', label: '实验学时 experiment_hours' },
    { key: 'practice_hours', label: '实践学时 practice_hours' },
    { key: 'course_name', label: '课程名 course_name' },
    { key: 'semester_raw', label: '学期 semester_raw' },
  ],
  curriculum_statistics: [
    { key: 'reported_credits', label: '统计学分 reported_credits' },
    { key: 'reported_hours', label: '统计学时 reported_hours' },
  ],
}

/** 统一资产行（方案 B）：培养方案与规章文档共用一份身份 */
export interface AssetRow {
  kind: 'plan' | 'corpus'
  id: number
  document_id: number
  title: string
  category: string
  pending: number
  verified: number | null
  rejected: number | null
}

export function fetchAssets(): Promise<{ assets: AssetRow[] }> {
  return api.get('/admin/review/assets').then((r) => r.data)
}

export function fetchQueue(params: {
  scope: ReviewScope
  plan_id?: number
  document_id?: number
  kind?: string
  limit?: number
}): Promise<{ items: QueueItem[] }> {
  return api.get('/admin/review/queue', { params }).then((r) => r.data)
}

export function decide(body: DecideBody): Promise<{ ok: boolean; applied: number }> {
  return api.post('/admin/review/decide', body).then((r) => r.data)
}

export function fetchCorpusReport(documentId: number): Promise<CorpusReport> {
  return api.get(`/admin/review/corpus/${documentId}/report`).then((r) => r.data)
}

// —— 预备区文件清单（服务端持久化：切页/刷新不丢） ——

export interface ParseIssues {
  failed_pages: number[]
  empty_pages: number[]
  layout_degraded: boolean
}

export interface StagingDocMeta {
  key: string
  title: string
  markdown: string
  category: string
  source_type: string
  source_filename: string
  asset_id: string | null
  parse_issues: ParseIssues | null
  created_at: string
  ingested: boolean
  failed?: boolean
  pending: number
  verified: number
  rejected: number
  /** 待裁块按内容类型的构成 */
  by_type: Record<ContentType, number>
}

export interface StagingRegisterBody {
  title: string
  markdown: string
  category?: string
  source_type?: string
  source_filename?: string
  asset_id?: string | null
  parse_issues?: ParseIssues | null
}

export function fetchStagingDocs(): Promise<{ docs: StagingDocMeta[] }> {
  return api.get('/admin/review/staging/docs').then((r) => r.data)
}

export function registerStagingDoc(body: StagingRegisterBody): Promise<StagingDocMeta> {
  return api.post('/admin/review/staging/docs', body).then((r) => r.data)
}

export function removeStagingDoc(key: string): Promise<{ ok: boolean }> {
  return api.delete(`/admin/review/staging/docs/${key}`).then((r) => r.data)
}

/** 人工编辑块文本（以原块 sha 为身份；入库时替代原文） */
export function editStagingBlock(key: string, chunkSha256: string, text: string): Promise<{ ok: boolean }> {
  return api.post(`/admin/review/staging/docs/${key}/block`, { chunk_sha256: chunkSha256, text }).then((r) => r.data)
}

export function revertStagingBlock(key: string, chunkSha256: string): Promise<{ ok: boolean }> {
  return api.delete(`/admin/review/staging/docs/${key}/block/${chunkSha256}`).then((r) => r.data)
}

/** 预备区文件 PDF 原页（blob URL，调用方负责 revoke） */
export async function fetchStagingPageImage(key: string, page: number): Promise<{ url: string }> {
  const resp = await api.get(`/admin/review/staging/docs/${key}/page-image`, {
    params: { page }, responseType: 'blob',
  })
  return { url: URL.createObjectURL(resp.data as Blob) }
}

export function fetchPlanSource(planId: number, anchor = ''): Promise<{
  content: string
  offset: number
  title: string
}> {
  return api
    .get(`/admin/review/plan/${planId}/source`, { params: { anchor } })
    .then((r) => r.data)
}

/** PDF 页图：返回 blob URL（调用方负责 revoke） */
export async function fetchPageImage(
  planId: number,
  page: number
): Promise<{ url: string; pages?: number }> {
  const resp = await api.get(`/admin/review/plan/${planId}/page-image`, {
    params: { page },
    responseType: 'blob',
  })
  return { url: URL.createObjectURL(resp.data as Blob) }
}

/** 词级坐标定位：返回该课程代码所在行的 bbox（PDF 坐标系） */
export function fetchPageBbox(
  planId: number,
  page: number,
  code: string
): Promise<{ bbox: [number, number, number, number] | null; page: number }> {
  return api
    .get(`/admin/review/plan/${planId}/page-image`, { params: { page, code } })
    .then((r) => r.data)
}

// —— 对齐 RAG 新功能：fact_cells 人核 + 父集预览（索引/答案分离） ——

export interface FactCellRow {
  id: number
  fact_type: string
  subject: string
  value: number | null
  unit: string | null
  conditions: Record<string, unknown>
  table_id: string | null
  row_id: string | null
  verification_status: string
}

export function fetchPlanFacts(planId: number): Promise<{ facts: FactCellRow[] }> {
  return api.get(`/admin/review/plan/${planId}/facts`).then((r) => r.data)
}

export function decideFacts(ids: number[], action: 'verify' | 'reject'): Promise<{ ok: boolean; updated: number }> {
  return api.post('/admin/review/facts/decide', { ids, action }).then((r) => r.data)
}

/** 父集预览：模型实际回读的整节/整表（SQL 来源），供人工核对 */
export function fetchParent(params: {
  document_id: number
  block_type: string
  parent_id?: string
  section_span?: string
}): Promise<{ text: string; completeness: string }> {
  return api.get('/admin/review/parent', { params }).then((r) => r.data)
}
