import overview from '../../locales/zh-CN-overview'
import retrieval from '../../retrieval/locales/zh-CN'
import upload from '../../review/locales/zh-CN-upload'

// 规则：键名 <区块>.<项>；中文文案只写在这里；模板用 $t('adminDocs.x.y')，脚本用 t('adminDocs.x.y')。
export default {
  ...overview,
  ...retrieval,
  ...upload,
  category: {
    title: '分类分布',
    hint: '按当前归属统计',
    count: '{n} 篇',
    emptyTitle: '还没有分类',
    emptyHint: '在知识库里把文档移动到分类即可',
  },
  empty: {
    title: '知识库还是空的',
    overviewHint: '上传校规、制度或培养方案文件，即可作为问答依据',
    docsHint: '到「数据审核」添加待审文件并确认入库，文档会出现在这里',
  },
  state: {
    uncategorized: '未分类',
  },
  metadata: {
    closeAria: '关闭来源信息',
    help: '人工确认的信息优先展示；留空时使用可确认的自动识别结果。适用年级、打印日期均不等于发布日期。',
    year: '文件发布年份',
    yearPlaceholder: '原文未标明时留空',
    audience: '适用对象',
    audiencePlaceholder: '例如：文件明确适用的本科生、学院或专业',
    coverage: '适用范围',
    coveragePlaceholder: '填写原文明确说明的适用事项和限制',
    basis: '信息依据',
    basisPlaceholder: '填写原文中的章节、日期落款或核验说明',
    footnote: '仅更新展示信息，不重算向量或 BM25',
    save: '保存信息',
    saveError: '来源信息保存失败，请重试。',
  },
  docManager: {
    hint: '文档在「数据审核」中添加入库；这里维护已入库文档（分类 / 删除 / 重索引）',
    groupCount: '{n} 篇',
    renameCategory: '重命名分类',
    renameDesc: '将分类「{from}」重命名为：',
    newCategoryPlaceholder: '新分类名',
    move: '移动',
    moveTitle: '移动分类',
    moveDesc: '将「{title}」移动到：',
    processing: '处理中…',
    moveError: '移动失败',
    chunkError: '读取分块失败',
    renamed: '分类「{from}」已重命名为「{to}」',
    renameError: '重命名失败',
    deletePlanTitle: '删除培养方案',
    deleteDocTitle: '删除文档',
    deletePlanDesc: '删除培养方案「{title}」？将级联删除其全部结构化数据与规则向量。',
    deleteDocDesc: '删除文档「{title}」？将同步删除其全部向量。',
    deleted: '删除成功',
    deleteError: '删除失败',
  },
  doc: {
    pending: '待审 {n}',
    pendingAria: '有 {n} 项待人工审核',
    verified: '已核 {n}',
    review: '去审核',
  },
  chunks: {
    previewTitle: '分块预览 · {title}',
    hint: '共 {n} 个分块 · 显示检索及 LLM 使用的证据文本',
    empty: '无分块数据',
  },
}
