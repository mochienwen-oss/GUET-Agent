/** Review only the selected OCR table or page, and bind it to its contents. */
import { t } from '@/locales'

export interface ReviewTarget {
  key: string
  label: string
}

export interface ParseIssues {
  failed_pages: number[]
  empty_pages: number[]
  layout_degraded: boolean
}

export function parseIssuesFromStats(stats: Partial<ParseIssues> | null | undefined): ParseIssues {
  return { failed_pages: stats?.failed_pages || [], empty_pages: stats?.empty_pages || [],
    layout_degraded: Boolean(stats?.layout_degraded) }
}

export function documentPayload(item: {
  title: string; filename: string; source_type: string; category: string; markdown: string
  asset_id: string | null; parse_issues: ParseIssues | null
}) {
  return { title: item.title.trim(), source_filename: item.filename, source_type: item.source_type,
    category: item.category.trim(), content: item.markdown, asset_id: item.asset_id,
    parse_issues: item.parse_issues }
}

const pagePattern = /<!-- page (\d+) kind=(text|scan)( unverified| verified(?:=[0-9a-f]{8})?)? -->/g
const tablePattern = /<table\b[^>]*>[\s\S]*?<\/table\s*>/gi

function fingerprint(value: string): string {
  let hash = 0x811c9dc5
  for (const byte of new TextEncoder().encode(value)) {
    hash = Math.imul(hash ^ byte, 0x01000193) >>> 0
  }
  return hash.toString(16).padStart(8, '0')
}

export function tableFingerprint(table: string): string {
  return fingerprint(table.replace(/\s+data-(?:unverified|verified)="[^"]*"/gi, ''))
}

export function pageFingerprint(body: string): string {
  return fingerprint(body.replace(tablePattern, '').trim())
}

export function reviewTargets(markdown: string): ReviewTarget[] {
  const targets: ReviewTarget[] = []
  const pages = [...markdown.matchAll(pagePattern)]
  for (const [index, page] of pages.entries()) {
    if (page[2] !== 'scan') continue
    const start = page.index! + page[0].length
    const end = pages[index + 1]?.index ?? markdown.length
    const body = markdown.slice(start, end)
    const state = (page[3] || '').trim()
    if (!state.startsWith('verified=') || state.slice(9) !== pageFingerprint(body)) {
      targets.push({ key: `page:${page.index}`, label: t('admin.ocrTarget.page', { n: page[1] }) })
    }
  }
  for (const [index, match] of [...markdown.matchAll(tablePattern)].entries()) {
    const table = match[0]
    const verified = table.match(/data-verified="([^"]*)"/i)?.[1]
    if (/data-unverified/i.test(table) || (verified !== undefined && verified !== tableFingerprint(table))) {
      targets.push({ key: `table:${match.index}`, label: t('admin.ocrTarget.table', { n: index + 1 }) })
    }
  }
  return targets
}

export function verifyReviewTarget(markdown: string, key: string): string {
  if (!reviewTargets(markdown).some(target => target.key === key)) return markdown
  const [kind, offset] = key.split(':')
  const start = Number(offset)
  if (kind === 'table') {
    const match = [...markdown.matchAll(tablePattern)].find(item => item.index === start)
    if (!match) return markdown
    const table = match[0]
    const verified = table.replace(/data-(?:unverified|verified)="[^"]*"/gi,
      `data-verified="${tableFingerprint(table)}"`)
    return markdown.slice(0, start) + verified + markdown.slice(start + table.length)
  }
  const pages = [...markdown.matchAll(pagePattern)]
  const index = pages.findIndex(page => page.index === start)
  if (index < 0 || pages[index][2] !== 'scan') return markdown
  const page = pages[index]
  const bodyStart = start + page[0].length
  const end = pages[index + 1]?.index ?? markdown.length
  const marker = `<!-- page ${page[1]} kind=scan verified=${pageFingerprint(markdown.slice(bodyStart, end))} -->`
  return markdown.slice(0, start) + marker + markdown.slice(bodyStart)
}
