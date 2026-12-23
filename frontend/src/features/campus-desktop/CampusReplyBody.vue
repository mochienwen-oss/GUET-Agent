<script setup lang="ts">
import { computed } from 'vue'
import { evidenceBlocks, type RegulationCard } from './regulation-evidence'
const props = defineProps<{text:string;highlights?:RegulationCard['highlights']}>()
const blocks = computed(() => evidenceBlocks(props.text, props.highlights))
</script>

<template>
  <div class="campus-chat-answer" data-campus-answer>
    <template v-for="(block, index) in blocks" :key="index">
      <div v-if="block.kind==='text'" class="campus-answer-text"><template v-for="(part, i) in block.parts" :key="i"><mark v-if="part.marked">{{part.text}}</mark><template v-else>{{part.text}}</template></template></div>
      <div v-else class="campus-answer-scroll" role="region" tabindex="0" aria-label="回答表格">
        <table>
          <thead><tr><th v-for="(cell, col) in block.headers" :key="col" scope="col"><template v-for="(part, i) in cell" :key="i"><mark v-if="part.marked">{{part.text}}</mark><template v-else>{{part.text}}</template></template></th></tr></thead>
          <tbody><tr v-for="(row, index) in block.rows" :key="index"><td v-for="(cell, col) in row" :key="col"><template v-for="(part, i) in cell" :key="i"><mark v-if="part.marked">{{part.text}}</mark><template v-else>{{part.text}}</template></template></td></tr></tbody>
        </table>
      </div>
    </template>
  </div>
</template>

<style scoped>
.campus-answer-text {white-space:pre-wrap;overflow-wrap:anywhere}
.campus-chat-answer mark {background:#ffecac;color:inherit;border-radius:2px}
.campus-answer-scroll {max-width:100%;overflow-x:auto;margin-block:8px}
table {width:100%;border-collapse:collapse;white-space:normal}
th,td {border:1px solid #d9e4f2;padding:7px 10px;vertical-align:top;text-align:left}
th {background:#f1f6fd}
</style>
