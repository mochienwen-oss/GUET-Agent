<script setup lang="ts">
// AppSection —— 带编号的段落容器（个人中心、后台长表单共用）。
// 编号由调用方按渲染顺序生成后传入：管理员少一节时编号不会跳空。
// 段与段之间只用一条细线分隔（hairline-first），不加卡片底色去抢层级。
withDefaults(
  defineProps<{ id?: string; no?: string; title: string; note?: string; tint?: boolean }>(),
  { tint: false },
)
</script>

<template>
  <section :id="id" class="sec" :class="{ 'sec--tint': tint }">
    <header class="sec__head">
      <span v-if="no" class="sec__no tabular">{{ no }}</span>
      <h2 class="sec__title">{{ title }}</h2>
      <p v-if="note" class="sec__note">{{ note }}</p>
    </header>
    <div class="sec__body"><slot /></div>
  </section>
</template>

<style scoped>
.sec {
  border-top: 1px solid var(--border);
  padding: var(--space-6) 0;
  scroll-margin-top: 88px;
}

.sec--tint {
  border-top: 0;
  border-radius: var(--radius-xl);
  padding: var(--space-6);
  background: var(--tint-blue);
}

.sec__head {
  display: flex;
  align-items: baseline;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}

.sec__no {
  font-size: var(--fs-caption);
  letter-spacing: 0.08em;
  color: var(--text-faint);
}

.sec__title {
  margin: 0;
  font-size: var(--fs-subtitle);
  font-weight: 600;
  color: var(--text);
  letter-spacing: -0.01em;
}

.sec__note {
  flex: 1 1 200px;
  margin: 0;
  font-size: var(--fs-small);
  color: var(--text-muted);
}

@media (max-width: 640px) {
  .sec__head {
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .sec__note {
    flex-basis: 100%;
  }
}
</style>
