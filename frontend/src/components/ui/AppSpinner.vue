<template>
  <span class="spinner" :style="{ width: size + 'px', height: size + 'px' }" role="status" :aria-label="label">
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <circle class="track" cx="12" cy="12" r="9" />
      <circle class="arc" cx="12" cy="12" r="9" />
    </svg>
  </span>
</template>

<script setup lang="ts">
// AppSpinner —— 唯一的「正在发生」指示器（转圈只用于进度未知的等待）。
// 有确定阶段的等待用进度条或骨架屏，不用转圈。
withDefaults(defineProps<{ size?: number; label?: string }>(), { size: 16, label: 'loading' })
</script>

<style scoped>
.spinner { display: inline-flex; }
svg { width: 100%; height: 100%; animation: ui-spin 900ms linear infinite; }
.track { fill: none; stroke: currentColor; stroke-width: 2.2; opacity: 0.18; }
.arc {
  fill: none;
  stroke: currentColor;
  stroke-width: 2.2;
  stroke-linecap: round;
  stroke-dasharray: 42;
  stroke-dashoffset: 30;
  transform-origin: center;
}
</style>
