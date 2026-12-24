<script setup lang="ts">
import { computed, ref, nextTick, onBeforeUnmount } from 'vue'
import RegulationEvidenceCard from './RegulationEvidenceCard.vue'
import type { RegulationCard } from './regulation-evidence'
const props = defineProps<{cards:RegulationCard[]; editions?:RegulationCard[]; label?:string; kind?:'primary'|'related'}>()
const groups = computed(() => {
  if (props.label || !props.cards.some(card => card.rank_group === 'primary')) return [{name:'',cards:props.cards}]
  return [
    {name:'原文依据',cards:props.cards.filter(card => card.rank_group === 'primary')},
    {name:'相关条款',cards:props.cards.filter(card => card.rank_group !== 'primary')},
  ].filter(group => group.cards.length)
})
function editionLabel(card:RegulationCard) {
  const path=JSON.stringify(card.heading_path)
  const siblings=(props.editions || props.cards).filter(c=>c.title===card.title && JSON.stringify(c.heading_path)===path)
  const versions=[...new Set(siblings.map(c=>c.version_id).filter(Boolean))]
  if(versions.length<2 || !card.version_id)return undefined
  return `收录版本 ${versions.indexOf(card.version_id)+1}/${versions.length}（先后未核实）`
}
const trigger=ref<HTMLButtonElement>()
const dialog=ref<HTMLDialogElement>()
const shown=ref(false)
async function open() {
  if(!props.cards.length)return
  shown.value=true
  await nextTick()
  if(dialog.value?.isConnected&&!dialog.value.open)dialog.value.showModal()
}
function close() {dialog.value?.close()}
function closed() {
  shown.value=false
  if(trigger.value?.isConnected)trigger.value.focus({preventScroll:true})
}
function outside(event:MouseEvent) {
  if(event.target!==dialog.value)return
  const rect=dialog.value.getBoundingClientRect()
  if(event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom)close()
}
onBeforeUnmount(close)
</script>

<template>
  <button ref="trigger" class="campus-source-button" type="button" :data-campus-source="kind || 'legacy'"
    aria-haspopup="dialog" :aria-expanded="shown" :disabled="!cards.length" @click="open">
    {{ label || '查看来源' }}<span v-if="cards.length>1">（{{cards.length}}）</span>
  </button>
  <Teleport to="body">
    <dialog v-if="shown" ref="dialog" class="campus-sources" data-campus-source-dialog :aria-label="label || '回答来源'" @close="closed" @click="outside" @keydown.esc.stop>
      <header><h2>{{ label || '回答来源' }}</h2><button type="button" autofocus data-campus-source-close @click="close">关闭</button></header>
      <section class="campus-source-excerpts">
        <section v-for="group in groups" :key="group.name" class="campus-source-group">
          <h3 v-if="group.name">{{ group.name }}</h3>
          <RegulationEvidenceCard v-for="(card,index) in group.cards" :key="card.section_id ? JSON.stringify([card.doc_id,card.version_id,card.section_id]) : index" :card="card" :edition-label="editionLabel(card)" />
        </section>
      </section>
    </dialog>
  </Teleport>
</template>

<style scoped>
.campus-source-button,.campus-sources button {background:#f3f7fc;color:#214e80;border:1px solid #d9e4f2;border-radius:999px;padding:4px 11px;cursor:pointer;font:inherit}
.campus-source-button {justify-self:start;margin-block-start:7px;font-size:.875rem}
.campus-source-button:disabled {opacity:.55;cursor:default}
.campus-source-button:not(:disabled):hover,.campus-sources button:hover {background:#e5eefb}
.campus-sources {width:min(530px,calc(100% - 24px));max-height:min(68dvh,540px);box-sizing:border-box;margin:auto;padding:0;border:1px solid #d9e4f2;border-radius:15px;background:#fff;color:#19304d;box-shadow:0 16px 48px #18365734;overflow:auto}
.campus-sources::backdrop {background:#172d48a0}
.campus-sources header {position:sticky;top:0;z-index:1;background:#fff;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 16px;border-bottom:1px solid #d9e4f2}
.campus-sources h2 {font-size:1rem;margin:0}
.campus-source-excerpts {padding:12px}
.campus-source-group + .campus-source-group {margin-block-start:16px}
.campus-source-group > h3 {margin:0 0 8px;font-size:.9rem}
</style>
