<script setup lang="ts">
export type ComposerLightGeometry = {
  width:number; height:number; trunk:string; upper:string; lower:string; x:number; y:number
  composer:{left:number; top:number; width:number; height:number; radius:number}
}
defineProps<{ geometry:ComposerLightGeometry; active:boolean }>()
</script>

<template>
  <svg id="campus-composer-light" class="composer-light" :data-running="active" aria-hidden="true" focusable="false"
    :viewBox="'0 0 '+geometry.width+' '+geometry.height" preserveAspectRatio="none">
    <path class="beam trunk-halo" :d="geometry.trunk" pathLength="100" />
    <path class="beam trunk-core" :d="geometry.trunk" pathLength="100" />
    <path class="beam fork-halo upper" :d="geometry.upper" pathLength="100" />
    <path class="beam fork-halo lower" :d="geometry.lower" pathLength="100" />
    <path class="beam fork-core upper" :d="geometry.upper" pathLength="100" />
    <path class="beam fork-core lower" :d="geometry.lower" pathLength="100" />
    <circle class="contact" :cx="geometry.x" :cy="geometry.y" r="8" />
  </svg>
</template>

<style scoped>
.composer-light{position:absolute;inset:0;width:100%;height:100%;z-index:2;overflow:hidden;pointer-events:none}
.beam{fill:none;stroke-linecap:round;stroke-linejoin:round;stroke-dasharray:16 112;stroke-dashoffset:18;opacity:0}
.trunk-halo{stroke-width:6;stroke-opacity:.25}
.trunk-core{stroke-width:2;stroke-opacity:.95}
.fork-halo{stroke-width:4.2;stroke-opacity:.14}
.fork-core{stroke-width:1.8;stroke-opacity:.84}
.trunk-core,.trunk-halo,.upper{stroke:#3679ad}
.lower{stroke:#4f9eaa;--breath-offset:24ms}
[data-running=true] :is(.trunk-halo,.trunk-core){animation:light-feed 176ms cubic-bezier(.28,.15,.45,1) 245ms both}
/* The dash still follows the exact existing route and timing. Only the two
   layers' thickness and ink density make one staggered breath before contact. */
[data-running=true] :is(.fork-halo,.fork-core){
  animation-duration:340ms,90ms,354ms;
  animation-timing-function:cubic-bezier(.26,.46,.42,.99),ease-out,ease-in-out;
  animation-delay:411ms,751ms,calc(457ms + var(--breath-offset,0ms));
  animation-fill-mode:both,forwards,both
}
[data-running=true] .fork-halo{animation-name:light-fork,light-clear,light-halo-breath}
[data-running=true] .fork-core{animation-name:light-fork,light-clear,light-core-breath}
.contact{fill:none;stroke:#5398b9;stroke-width:1.7;opacity:0;transform-box:fill-box;transform-origin:center}
[data-running=true] .contact{animation:light-settle 93ms ease-out 751ms both}
@keyframes light-feed{
  0%{stroke-dashoffset:18;opacity:0}22%{opacity:1}
  90%{opacity:1}100%{stroke-dashoffset:-100;opacity:0}
}
@keyframes light-fork{
  0%{stroke-dashoffset:16;opacity:0}12%{opacity:.96}
  94%{opacity:1}100%{stroke-dashoffset:-94;opacity:.7}
}
@keyframes light-clear{from{opacity:.7}to{opacity:0}}
@keyframes light-halo-breath{
  0%,100%{stroke-width:4.2;stroke-opacity:.14}
  69%{stroke-width:13.8;stroke-opacity:.36}
}
@keyframes light-core-breath{
  0%,100%{stroke-width:1.8;stroke-opacity:.84}
  69%{stroke-width:2.85;stroke-opacity:1}
}

@keyframes light-settle{0%{transform:scale(.65);opacity:0}28%{opacity:.62}100%{transform:scale(1.9);opacity:0}}
@media(prefers-reduced-motion:reduce),(forced-colors:active){.composer-light{display:none}}
</style>
