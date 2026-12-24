export type RegulationsStatus = 'ok' | 'partial' | 'clarify' | 'not_found' | 'out_of_scope' | 'unavailable'

export interface RegulationCard {
  doc_id?: string
  version_id?: string
  section_id?: string
  title: string
  text: string
  heading_path: string[]
  rank_group?: 'primary' | 'related'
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

type Range = { start: number; end: number }
type Line = Range & { text: string }
type Segment = ReturnType<typeof evidenceSegments>[number]
type Prose = { kind: 'text'; parts: Segment[] }
type Table = { kind: 'table'; headers: Segment[][]; rows: Segment[][][] }

function tableCells(line: Line): Range[] | null {
  const raw = line.text
  if (!raw.trim() || /^ {4}|^\t/.test(raw)) return null
  const trimStart = raw.length - raw.trimStart().length
  const trimEnd = raw.trimEnd().length
  const pipes: number[] = []
  let escaped = false
  for (let i = trimStart; i < trimEnd; i++) {
    const char = raw[i]
    if (char === '|' && !escaped) pipes.push(i)
    escaped = char === '\\' && !escaped
  }
  if (pipes.length === 0) return null
  let from = trimStart
  if (pipes[0] === trimStart) from = pipes.shift()! + 1
  const endsWithPipe = pipes[pipes.length - 1] === trimEnd - 1
  if (!endsWithPipe) pipes.push(trimEnd)
  return pipes.map(end => {
    const item = raw.slice(from, end)
    const start = from + item.length - item.trimStart().length
    const stop = from + item.trimEnd().length
    from = end + 1
    return { start: line.start + start, end: line.start + Math.max(start, stop) }
  })
}

export function evidenceBlocks(text: string, spans: unknown): (Prose | Table)[] {
  let position = 0
  const rankedParts = evidenceSegments(text, spans).map(part => {
    const from = position
    position += part.text.length
    return { ...part, start: from, end: position }
  })
  function parts(range: Range, cell = false): Segment[] {
    return rankedParts.filter(p => p.end > range.start && p.start < range.end).map(p => {
      const raw = text.slice(Math.max(p.start, range.start), Math.min(p.end, range.end))
      return { text: cell ? raw.replace(/\\[|]/g, '|') : raw, marked: p.marked }
    })
  }
  const lines: Line[] = []
  for (const line of text.matchAll(/[^\r\n]*(?:\r\n|\r|\n|$)/g)) {
    if (line[0]) lines.push({ text: line[0].replace(/[\r\n]+$/, ''), start: line.index, end: line.index + line[0].length })
  }
  const blocks: (Prose | Table)[] = []
  function prose(from: number, to: number) {
    if (from < to) blocks.push({ kind: 'text', parts: parts({ start: from, end: to }) })
  }
  let cursor = 0
  let fence: { char: string; length: number } | null = null
  for (let i = 0; i + 2 < lines.length; i++) {
    const line = lines[i]!
    const marker = /^ {0,3}([~]{3,}|[\x60]{3,})(.*)$/.exec(line.text)
    if (marker) {
      const token = marker[1]!
      if (!fence) fence = {char: token[0]!, length: token.length}
      else if (token[0] === fence.char && token.length >= fence.length && !marker[2]?.trim()) fence = null
      continue
    }
    if (fence) continue
    const headings = tableCells(line)
    const delim = tableCells(lines[i + 1]!)
    if (!headings || headings.length < 2 || !delim || delim.length !== headings.length ||
        !delim.every(cell => /^:?-{3,}:?$/.test(text.slice(cell.start, cell.end)))) continue
    const rows: Segment[][][] = []
    let j = i + 2
    for (; j < lines.length; j++) {
      const row = tableCells(lines[j]!)
      if (!row || row.length !== headings.length) break
      rows.push(row.map(cell => parts(cell, true)))
    }
    if (!rows.length) continue
    prose(cursor, line.start)
    blocks.push({ kind: 'table', headers: headings.map(cell => parts(cell, true)), rows })
    i = j - 1
    cursor = lines[i]!.end
  }
  prose(cursor, text.length)
  return blocks
}
