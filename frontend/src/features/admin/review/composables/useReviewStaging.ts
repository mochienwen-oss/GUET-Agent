import { computed, ref, type Ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '@/api/client'
import type { QItem as UploadQItem } from '@/features/admin/review/components/UploadFlow.vue'
import {
  fetchStagingDocs,
  registerStagingDoc,
  removeStagingDoc,
  type ContentType,
  type StagingDocMeta,
} from '@/features/admin/review/api'
import type { ReviewSelection } from '@/features/admin/review/composables/useReviewPrefs'

/**
 * 预备区文件清单（服务端持久化：切页/刷新都在）与它的生命周期：
 * 登记、移除、块级裁决后的刷新，以及 ③ 确认入库。所有请求都留在这一层。
 */
export function useReviewStaging(opts: {
  /** 当前选择：决定「当前预备文件」是谁 */
  selected: Ref<ReviewSelection | null>
  /** 换了文件要清掉内容类型过滤 */
  contentType: Ref<'' | ContentType>
  /** 登记完成 → 父级切到审核页签 */
  goAudit: () => void
  /** 刷新资产清单（父级持有请求的实现） */
  reloadOverview: () => Promise<void>
}) {
  const { t } = useI18n()
  const stagingDocs = ref<StagingDocMeta[]>([])

  const activeStaging = computed(() =>
    opts.selected.value?.kind === 'staging'
      ? stagingDocs.value.find((d) => d.key === (opts.selected.value as { key: string }).key) ?? null
      : null)

  async function loadStaging() {
    try {
      const { docs } = await fetchStagingDocs()
      stagingDocs.value = docs
    } catch { /* 清单加载失败不阻塞审核台 */ }
  }

  /** UploadFlow 人工核对完成 → 登记进服务端预备区 → 选中它开始裁决 */
  async function onStagingReady(item: UploadQItem) {
    try {
      const doc = await registerStagingDoc({
        title: item.title,
        markdown: item.markdown,
        category: item.category,
        source_type: item.source_type,
        source_filename: item.filename,
        asset_id: item.asset_id,
        parse_issues: item.parse_issues,
      })
      await loadStaging()
      opts.selected.value = { kind: 'staging', key: doc.key }
      opts.contentType.value = ''
      opts.goAudit()
    } catch (e) {
      window.alert(e instanceof Error ? e.message : t('adminReview.error.registerStaging'))
    }
  }

  async function removeStaging(d: StagingDocMeta) {
    if (!window.confirm(t('adminReview.confirm.removeFile', { title: d.title }))) return
    try {
      await removeStagingDoc(d.key)
      if (opts.selected.value?.kind === 'staging' && opts.selected.value.key === d.key) {
        opts.selected.value = null
      }
      await loadStaging()
    } catch (e) {
      window.alert(e instanceof Error ? e.message : t('adminReview.error.removeFile'))
    }
  }

  /** 块级裁决落库后：清单计数与资产待审数都变了 */
  function onStagingDecided() {
    void loadStaging()
    void opts.reloadOverview()
  }

  /** ③ 确认入库：只收 verify 块 */
  async function confirmIngest(d: StagingDocMeta) {
    try {
      await api.post('/admin/review/staging/ingest', {
        title: d.title, markdown: d.markdown, category: d.category,
        source_type: d.source_type, source_filename: d.source_filename,
        asset_id: d.asset_id, parse_issues: d.parse_issues,
        staging_key: d.key,
      })
      await Promise.all([loadStaging(), opts.reloadOverview()])
    } catch (e) {
      window.alert(e instanceof Error ? e.message : t('adminReview.error.ingest'))
    }
  }

  return { stagingDocs, activeStaging, loadStaging, onStagingReady, removeStaging, onStagingDecided, confirmIngest }
}
