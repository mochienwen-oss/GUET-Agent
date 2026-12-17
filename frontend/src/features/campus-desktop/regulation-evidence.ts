export type RegulationsStatus = 'ok' | 'partial' | 'clarify' | 'not_found' | 'out_of_scope' | 'unavailable'

export interface RegulationCard {
  title: string
  text: string
  heading_path: string[]
  highlights: {start: number; end: number; text: string}[]
}

export function evidenceSegments(text: string, spans: unknown) {
  const plain = [{text, marked: false}]
  if (!Array.isArray(spans) || spans.length === 0 || spans.length > 12) return plain
  // Python supplies half-open Unicode code-point offsets. Map only valid ranges
  // onto the original UTF-16 string; never normalize or partially apply bad spans.
  const offsets = [0]
  for (const char of text) offsets.push(offsets[offsets.length - 1]! + char.length)
  const parts: typeof plain = []
  let cursor = 0
  for (const span of spans) {
    if (!span || !Number.isSafeInteger(span.start) || !Number.isSafeInteger(span.end) ||
        span.start < cursor || span.end <= span.start || span.end >= offsets.length ||
        typeof span.text !== 'string' || text.slice(offsets[span.start], offsets[span.end]) !== span.text) return plain
    if (span.start > cursor) parts.push({text: text.slice(offsets[cursor], offsets[span.start]), marked: false})
    parts.push({text: text.slice(offsets[span.start], offsets[span.end]), marked: true})
    cursor = span.end
  }
  if (cursor < offsets.length - 1) parts.push({text: text.slice(offsets[cursor]), marked: false})
  return parts
}
