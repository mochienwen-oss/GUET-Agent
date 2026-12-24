<script setup lang="ts">
import { computed } from 'vue'
import { evidenceBlocks, type RegulationCard } from './regulation-evidence'

const props = defineProps<{card: RegulationCard; inline?: boolean; editionLabel?: string}>()
const blocks = computed(() => evidenceBlocks(props.card.text, props.card.highlights))
const source = computed(() => {
  const { title, heading_path } = props.card
  return [title, ...(heading_path[0] === title ? heading_path.slice(1) : heading_path), ...(props.editionLabel ? [props.editionLabel] : [])].join(' › ')
})
</script>

<template>
  <section class="regulation-card" :data-source-document="card.doc_id" :data-source-version="card.version_id" :data-source-section="card.section_id" :class="{ 'regulation-card--inline': inline }">
    <h4 v-if="inline" class="regulation-card-title">{{ source }}</h4>
    <h3 v-else class="regulation-card-title">{{ source }}</h3>
    <template v-for="(block, index) in blocks" :key="index">
      <div v-if="block.kind === 'text'" class="regulation-card-text"><template v-for="(part, i) in block.parts" :key="i"><mark v-if="part.marked">{{ part.text }}</mark><span v-else>{{ part.text }}</span></template></div>
      <div v-else class="regulation-table-scroll" role="region" aria-label="规章原文表格" tabindex="0">
        <table class="regulation-table">
          <thead><tr><th v-for="(cell, column) in block.headers" :key="column" scope="col"><template v-for="(part, i) in cell" :key="i"><mark v-if="part.marked">{{ part.text }}</mark><span v-else>{{ part.text }}</span></template></th></tr></thead>
          <tbody><tr v-for="(row, rowIndex) in block.rows" :key="rowIndex"><td v-for="(cell, column) in row" :key="column"><template v-for="(part, i) in cell" :key="i"><mark v-if="part.marked">{{ part.text }}</mark><span v-else>{{ part.text }}</span></template></td></tr></tbody>
        </table>
      </div>
    </template>
  </section>
</template>

<style scoped>
.regulation-card {
  padding: 18px 20px;
  border: 1px solid #d9e4f2;
  border-radius: 14px;
  background: #fff;
  color: #19304d;
  overflow-wrap: anywhere;
}
.regulation-card + .regulation-card { margin-top: 12px; }
.regulation-card--inline { padding: 0; border: 0; border-radius: 0; background: transparent; }
.regulation-card--inline + .regulation-card--inline { padding-top: 12px; border-top: 1px solid #e5ecf4; }
.regulation-card--inline > .regulation-card-title { color: #365776; font-size: 14px; margin-bottom: 5px; }
.regulation-card-title { margin: 0 0 11px; font-size: 15px; line-height: 1.55; }
.regulation-card-text { white-space: pre-wrap; line-height: 1.75; }
.regulation-card mark { background: #ffecac; color: inherit; border-radius: 2px; }
.regulation-table-scroll { max-width: 100%; overflow-x: auto; margin: 10px 0; }
.regulation-table { width: 100%; min-width: 340px; border-collapse: collapse; font-size: 14px; line-height: 1.55; }
.regulation-table th, .regulation-table td { border: 1px solid #d9e4f2; padding: 8px 11px; text-align: left; vertical-align: top; }
.regulation-table th { background: #f1f6fd; font-weight: 650; }
.regulation-table tbody tr:nth-child(even) { background: #f7faff; }
</style>
