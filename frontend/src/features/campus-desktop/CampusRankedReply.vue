<script setup lang="ts">
import { computed } from 'vue'
import CampusReplyBody from './CampusReplyBody.vue'
import CampusSources from './CampusSources.vue'
import type { RegulationCard } from './regulation-evidence'

const props = defineProps<{cards:RegulationCard[]; interpretation:string}>()
const primary = computed(() => props.cards.filter(card => card.rank_group === 'primary'))
const related = computed(() => props.cards.filter(card => card.rank_group === 'related'))
</script>

<template>
  <div class="campus-ranked-reply" data-campus-ranked-answer>
    <p class="campus-ranked-label">SAI 解读</p>
    <CampusReplyBody :text="interpretation || '正在核对原文…'" />
    <div class="campus-ranked-sources" role="group" aria-label="查看校规依据">
      <CampusSources :editions="cards" :cards="primary" kind="primary" label="原文依据" />
      <CampusSources :editions="cards" :cards="related" kind="related" label="相关条例" />
    </div>
  </div>
</template>

<style scoped>
.campus-ranked-label { margin: 0 0 5px; color: #385775; font-size: .83rem; font-weight: 650; }
.campus-ranked-sources { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 3px; }
</style>
