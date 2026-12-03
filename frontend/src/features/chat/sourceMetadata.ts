import { t } from '@/locales'
import type { SourceMetadata, SourceMetadataItem } from '@/features/chat/types'

export function sourceMetadataItems(metadata?: SourceMetadata): SourceMetadataItem[] {
  if (!metadata) return []
  if (metadata.items) return metadata.items.filter(item => item.value)
  // Old messages keep their saved values without inventing missing dates or scopes.
  const items: SourceMetadataItem[] = []
  const add = (key: string, label: string, value?: string) => {
    if (value) items.push({ key, label, value, state: 'confirmed', evidence: metadata.basis
      ? [{ source: 'manual', text: metadata.basis }] : [] })
  }
  if (metadata.published_year) add('published_year', t('admin.sourceMeta.publishedYear'), t('admin.sourceMeta.yearSuffix', { year: metadata.published_year }))
  const cohort = metadata.applicable_cohort ? t('admin.sourceMeta.cohort', { year: metadata.applicable_cohort }) : ''
  const audience = metadata.audience || ''
  add('audience', t('admin.sourceMeta.audience'), cohort && !audience.includes(cohort) ? [cohort, audience].filter(Boolean).join(' · ') : audience)
  add('coverage', t('admin.sourceMeta.coverage'), metadata.coverage)
  return items
}

export function sourceMetadataSummary(metadata?: SourceMetadata): string {
  const items = sourceMetadataItems(metadata)
  const date = items.find(item => item.state === 'confirmed' &&
    (item.key.endsWith('_year') || (item.key.endsWith('_date') && item.key !== 'printed_date')))
  if (date) return `${date.label} ${date.value}`
  const cohort = items.find(item => item.key === 'audience')?.value.match(/20\d{2}/)
  return cohort ? t('admin.sourceMeta.audiencePrefix', { year: cohort[0] }) : ''
}
