import type { MessageSchema } from '../../../../locales/types'
import overview from '../../locales/en-US-overview'
import retrieval from '../../retrieval/locales/en-US'
import upload from '../../review/locales/en-US-upload'

// 键集必须与 对应的中文功能语言包 完全一致（同一命名空间）。
const adminDocs: MessageSchema['adminDocs'] = {
  ...overview,
  ...retrieval,
  ...upload,
  category: {
    title: 'Category distribution',
    hint: 'Counted by current category',
    count: '{n} docs',
    emptyTitle: 'No categories yet',
    emptyHint: 'Move documents into a category from the knowledge base',
  },
  empty: {
    title: 'The knowledge base is empty',
    overviewHint: 'Upload regulations, policies or program files to use as answer sources',
    docsHint: 'Add files under Review, confirm the ingest, and the documents will appear here',
  },
  state: {
    uncategorized: 'Uncategorized',
  },
  metadata: {
    closeAria: 'Close source information',
    help: 'Manually confirmed values are shown first; when a field is blank, a verifiable auto-detected value is used. The applicable cohort and print date are not the publication date.',
    year: 'Publication year',
    yearPlaceholder: 'Leave blank if the source does not state it',
    audience: 'Applies to',
    audiencePlaceholder: 'e.g. the undergraduates, school or program the document explicitly applies to',
    coverage: 'Scope',
    coveragePlaceholder: 'Describe the matters and limits the source explicitly states',
    basis: 'Basis',
    basisPlaceholder: 'Cite the section, date line or verification note in the source',
    footnote: 'Display metadata only — vectors and BM25 are not recomputed',
    save: 'Save information',
    saveError: 'Could not save source information. Please try again.',
  },
  docManager: {
    hint: 'Documents are added under Review; maintain ingested documents here (category / delete / reindex)',
    groupCount: '{n} docs',
    renameCategory: 'Rename category',
    renameDesc: 'Rename category "{from}" to:',
    newCategoryPlaceholder: 'New category name',
    move: 'Move',
    moveTitle: 'Move to category',
    moveDesc: 'Move "{title}" to:',
    processing: 'Processing…',
    moveError: 'Failed to move the document',
    chunkError: 'Failed to read chunks',
    renamed: 'Category "{from}" was renamed to "{to}"',
    renameError: 'Rename failed',
    deletePlanTitle: 'Delete program',
    deleteDocTitle: 'Delete document',
    deletePlanDesc: 'Delete program "{title}"? All of its structured data and rule vectors will be removed as well.',
    deleteDocDesc: 'Delete document "{title}"? All of its vectors will be removed as well.',
    deleted: 'Deleted',
    deleteError: 'Delete failed',
  },
  doc: {
    pending: 'Pending {n}',
    pendingAria: '{n} items awaiting manual review',
    verified: 'Verified {n}',
    review: 'Review',
  },
  chunks: {
    previewTitle: 'Chunk preview · {title}',
    hint: '{n} chunks · showing the evidence text used for retrieval and the LLM',
    empty: 'No chunk data',
  },
}

export default adminDocs
