<script setup lang="ts">
import { computed } from 'vue'
import { evidenceSegments, type RegulationCard } from './regulation-evidence'

const props = defineProps<{card: RegulationCard}>()
const parts = computed(() => evidenceSegments(props.card.text, props.card.highlights))
</script>

<template>
  <section class="regulation-card">
    <h3 class="regulation-card-title">{{ [card.title, ...card.heading_path].join(' › ') }}</h3>
    <div class="regulation-card-text"><template v-for="(part, i) in parts" :key="i"><mark v-if="part.marked">{{ part.text }}</mark><span v-else>{{ part.text }}</span></template></div>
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
.regulation-card-title { margin: 0 0 11px; font-size: 15px; line-height: 1.55; }
.regulation-card-text { white-space: pre-wrap; line-height: 1.75; }
.regulation-card-text mark { background: #ffecac; color: inherit; border-radius: 2px; }
</style>
