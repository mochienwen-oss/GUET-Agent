import assert from 'node:assert/strict'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { h } from 'vue'
import { renderToString } from '@vue/server-renderer'

const server = await createServer({ configFile: false, plugins: [vue()], optimizeDeps: { noDiscovery: true, include: [] }, server: { middlewareMode: true, hmr: false } })
try {
  const { default: Card } = await server.ssrLoadModule('/src/features/campus-desktop/RegulationEvidenceCard.vue')
  const render = (text, spans = []) => renderToString(h(Card, { card: {
    title: '大学英语成绩认定办法', heading_path: ['二、成绩认定', '（二）认定标准'], text, highlights: spans,
  } }))
  const markdown = [
    '认定标准如下。', '',
    '| 类别 | 成绩 A | 大学英语成绩 |',
    '| --- | --- | --- |',
    '| CET4 | 425≤A<567 | A×0.1764 |',
    '| CET4 | A≥567 | 100 |',
    '| CET6 | 425≤A<500 | A×0.2 |',
    '| CET6 | A≥500 | 100 |',
    '| 托福 | 75≤A<100 | A |',
    '| 托福 | A≥100 | 100 |',
    '| 雅思 | A=6.0 | 80 |',
    '| 雅思 | A=6.5 | 85 |',
    '| 雅思 | A=7.0 | 95 |',
    '| 雅思 | A≥7.5 | 100 |',
    '', '表下原文。'
  ].join('\r\n')
  const highlighted = '425≤A<567'
  const from = Array.from(markdown.slice(0, markdown.indexOf(highlighted))).length
  const html = await render(markdown, [{start: from, end: from + Array.from(highlighted).length, text: highlighted}])
  assert.match(html, /<table/)
  assert.match(html, /<th[^>]*scope="col"[^>]*>.*?大学英语成绩/s)
  assert.equal((html.match(/<tr(?: |>)/g) || []).length, 11)
  assert.match(html, /<mark[^>]*>425≤A&lt;567<\/mark>/)
  assert.match(html, /A×0.1764/)
  assert.match(html, /表下原文/)
  assert.doesNotMatch(html, /[|] --- [|]/)

  const literal = await render('A | B\n--- | ---\n字面 \\| 竖线 | <b>原文</b>')
  assert.match(literal, /<table/)
  assert.match(literal, /字面 [|] 竖线/)
  assert.match(literal, /&lt;b&gt;原文&lt;\/b&gt;/)
  assert.doesNotMatch(literal, /<b>原文<\/b>/)

  const fence = String.fromCharCode(96).repeat(3)
  const nonTable = await render([fence + 'md', 'A | B', '--- | ---', '1 | 2', fence].join('\n'))
  assert.doesNotMatch(nonTable, /<table/)
  const { default: ReplyBody } = await server.ssrLoadModule('/src/features/campus-desktop/CampusReplyBody.vue')
  const { default: Sources } = await server.ssrLoadModule('/src/features/campus-desktop/CampusSources.vue')
  const body = (text, highlights) => renderToString(h(ReplyBody, {text, highlights}))
  assert.doesNotMatch(await body('A | B\n--- | ---\n1 |'), /<table|<mark/)
  assert.match(await body('A | B\n--- | ---\n1 | 2'), /<table/)
  const unicode = '📖 条款 <b>原文</b> 条款'
  assert.match(await body(unicode, [{start:2,end:4,text:'条款'}]), /<mark[^>]*>条款<\/mark>/)
  assert.equal((await body(unicode, [{start:2,end:4,text:'条款'}])).match(/<mark/g)?.length, 1)
  assert.doesNotMatch(await body(unicode, [{start:3,end:5,text:'条款'}]), /<mark/)
  assert.match(await body(unicode), /&lt;b&gt;原文&lt;\/b&gt;/)
  const closed = await renderToString(h(Sources, {cards:[{title:'Hidden title',heading_path:['Hidden heading'],text:'Hidden evidence',highlights:[]}]}))
  assert.match(closed, /data-campus-source/)
  assert.doesNotMatch(closed, /Hidden title|Hidden heading|Hidden evidence|data-campus-source-dialog/)
  const { default: RankedReply } = await server.ssrLoadModule('/src/features/campus-desktop/CampusRankedReply.vue')
  const inline = await renderToString(h(RankedReply, {cards:[
    {title:'公开表格来源',heading_path:['条款甲'],text:markdown,
      highlights:[{start:from,end:from+Array.from(highlighted).length,text:highlighted}],rank_group:'primary'},
    {title:'其他来源',heading_path:['条款乙'],text:'完整相关原文：不得省略。',highlights:[],rank_group:'related'},
  ],interpretation:'本地生成模型未启用。'}))
  for (const part of ['原文依据','相关条例','SAI 解读','本地生成模型未启用。']) {
    assert.equal(inline.split(part).length,2)
  }
  assert.match(inline, /data-campus-source="primary"/)
  assert.match(inline, /data-campus-source="related"/)
  assert.doesNotMatch(inline, /<details|<dialog|完整相关原文：不得省略|表下原文|<table/)
  console.log('PASS: direct answer with two closed originals; source renderer preserves tables and exact highlights')

} finally {
  await server.close()
}
