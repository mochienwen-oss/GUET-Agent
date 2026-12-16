<script setup lang="ts">
import { computed } from 'vue'
import type { ComposerLightGeometry } from './ComposerLightHandoff.vue'

const props=defineProps<{geometry:ComposerLightGeometry}>()
const plane=computed(()=>{
  const {width,height,x,y,composer}=props.geometry
  const portrait=height>width*1.10
  const angle=portrait?90:36
  const theta=angle*Math.PI/180
  const projection=[[-x,-y],[width-x,-y],[-x,height-y],[width-x,height-y]]
    .map(([left,top])=>left*Math.cos(theta)+top*Math.sin(theta))
  return {
    portrait,angle,extent:Math.ceil(Math.hypot(width,height)+168),
    enter:Math.max(...projection)+54, leave:Math.min(...projection)-79,
    aperture:[{pad:20,opacity:.18},{pad:12,opacity:.46},{pad:5,opacity:1}].map(({pad,opacity})=>({
      x:composer.left-pad,y:composer.top-pad,width:composer.width+2*pad,
      height:composer.height+2*pad,radius:composer.radius+pad,opacity,
    })),
  }
})
</script>

<template>
  <svg id="campus-refraction" class="refraction" aria-hidden="true" focusable="false"
    :viewBox="'0 0 '+geometry.width+' '+geometry.height" preserveAspectRatio="none"
    :data-direction="plane.portrait?'up':'diagonal'" :data-angle="plane.angle"
    :data-origin-x="geometry.x" :data-origin-y="geometry.y"
    :style="{'--prism-enter':plane.enter+'px','--prism-leave':plane.leave+'px'}">
    <defs>
      <!-- The fixed aperture lets the real composer show through the paper
           before the moving plane starts. No cloned layout or backdrop blur. -->
      <mask id="campus-prism-aperture" x="0" y="0" :width="geometry.width" :height="geometry.height"
        maskUnits="userSpaceOnUse" maskContentUnits="userSpaceOnUse">
        <rect :width="geometry.width" :height="geometry.height" fill="white" />
        <g class="refraction__aperture">
          <rect v-for="rect in plane.aperture" :key="rect.radius"
            :x="rect.x" :y="rect.y" :width="rect.width" :height="rect.height" :rx="rect.radius"
            :opacity="rect.opacity" fill="black" />
        </g>
      </mask>
      <linearGradient id="campus-prism-paper" gradientUnits="userSpaceOnUse" x1="-76" y1="0" x2="40" y2="0">
        <stop offset="0" stop-color="#f3f6fa" />
        <stop offset=".36" stop-color="#edf3f9" />
        <stop offset=".58" stop-color="#dce9f5" stop-opacity=".96" />
        <stop offset=".8" stop-color="#b8d7ee" stop-opacity=".48" />
        <stop offset="1" stop-color="#cce5f6" stop-opacity="0" />
      </linearGradient>
      <linearGradient id="campus-prism-facet" gradientUnits="userSpaceOnUse" x1="-55" y1="0" x2="39" y2="0">
        <stop offset="0" stop-color="#8eb9d8" stop-opacity="0" />
        <stop offset=".26" stop-color="#73acd2" stop-opacity=".13" />
        <stop offset=".46" stop-color="#347ead" stop-opacity=".29" />
        <stop offset=".56" stop-color="#82c8eb" stop-opacity=".14" />
        <stop offset=".62" stop-color="#e2f3ff" stop-opacity=".66" />
        <stop offset=".70" stop-color="#629ec1" stop-opacity=".25" />
        <stop offset=".82" stop-color="#79bdcd" stop-opacity=".12" />
        <stop offset="1" stop-color="#a6d0e8" stop-opacity="0" />
      </linearGradient>
    </defs>
    <g mask="url(#campus-prism-aperture)" class="refraction__paper">
      <g :transform="'translate('+geometry.x+' '+geometry.y+') rotate('+plane.angle+')'">
        <g class="refraction__front" data-refraction-front>
          <rect :x="-plane.extent" :y="-plane.extent" :width="plane.extent+40"
            :height="plane.extent*2" fill="url(#campus-prism-paper)" />
        </g>
      </g>
    </g>
    <g :transform="'translate('+geometry.x+' '+geometry.y+') rotate('+plane.angle+')'">
      <g class="refraction__front">
        <rect class="refraction__facet" x="-55" :y="-plane.extent" width="94"
          :height="plane.extent*2" fill="url(#campus-prism-facet)" />
      </g>
    </g>
  </svg>
</template>

<style scoped>
.refraction{position:absolute;inset:0;width:100%;height:100%;z-index:0;overflow:hidden;pointer-events:none}
.refraction__paper{animation:prism-paper-tone 420ms ease-out both}
.refraction__aperture{animation:prism-composer-aperture 310ms cubic-bezier(.22,.7,.3,1) 35ms both}
.refraction__front{animation:prism-pass var(--intro-transfer,1010ms) linear both}
.refraction__facet{animation:prism-focus var(--intro-transfer,1010ms) linear both}
@keyframes prism-paper-tone{0%{opacity:1}100%{opacity:.935}}
@keyframes prism-composer-aperture{from{opacity:0}to{opacity:1}}
/* u = 0 is the measured send center. The invisible lead-in softens the
   bottom/right edge; the clear diagonal face meets the exhaling beams there. */
@keyframes prism-pass{
  0%,57%{transform:translateX(var(--prism-enter));animation-timing-function:cubic-bezier(.45,0,.46,.88)}
  72%{transform:translateX(0);animation-timing-function:cubic-bezier(.32,.58,.33,1)}
  95.5%,100%{transform:translateX(var(--prism-leave))}
}
@keyframes prism-focus{
  0%,60%{opacity:0}
  72%{opacity:.87}
  83%{opacity:.88}
  100%{opacity:0}
}
@media(prefers-reduced-motion:reduce),(forced-colors:active){.refraction{display:none}}
</style>
