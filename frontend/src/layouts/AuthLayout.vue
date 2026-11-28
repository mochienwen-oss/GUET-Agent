<template>
  <div class="auth">
    <aside class="auth__aside">
      <RouterLink class="brand" to="/login" :aria-label="$t('common.app.fullName')">
        <BrandLogo :size="32" />
        <span class="brand__text">
          <span class="brand__name">SAI</span>
          <span class="brand__org">{{ $t('common.app.org') }}</span>
        </span>
      </RouterLink>

      <div class="auth__hero">
        <h2 class="hero__title">{{ $t('auth.aside.title') }}</h2>
        <ul class="hero__facts">
          <li>{{ $t('auth.aside.fact1') }}</li>
          <li>{{ $t('auth.aside.fact2') }}</li>
          <li>{{ $t('auth.aside.fact3') }}</li>
        </ul>
      </div>

      <p class="auth__note">{{ $t('auth.aside.note') }}</p>
    </aside>

    <main id="main" class="auth__main">
      <slot />
    </main>
  </div>
</template>

<script setup lang="ts">
// AuthLayout —— 简洁双栏认证封面：左栏学院说明与实绩，右栏居中自适应登录卡。
import BrandLogo from '@/components/common/BrandLogo.vue'
</script>

<style scoped>
.auth {
  display: grid;
  grid-template-columns: 1.05fr 0.95fr;
  min-height: 100dvh;
  background: var(--bg);
}
.auth__aside {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: var(--space-12);
  padding: var(--space-10) var(--space-12);
  background: var(--sidebar);
  border-right: 1px solid var(--border);
  overflow: hidden;
}

.brand {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: var(--space-3);
  text-decoration: none;
  color: inherit;
}
.brand__text { display: flex; flex-direction: column; line-height: 1.3; }
.brand__name { font-size: var(--fs-subtitle); font-weight: 700; letter-spacing: 0.04em; color: var(--text); }
.brand__org { font-size: var(--fs-footnote); color: var(--text-muted); }

.auth__hero { position: relative; margin-top: auto; max-width: 44ch; }
.hero__title {
  margin: 0 0 var(--space-8);
  font-size: var(--fs-display);
  font-weight: 600;
  line-height: var(--lh-tight);
  color: var(--text);
}
.hero__facts { display: flex; flex-direction: column; margin: 0; padding: 0; list-style: none; border-top: 1px solid var(--border); }
.hero__facts li {
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--border);
  font-size: var(--fs-body);
  line-height: var(--lh-body);
  color: var(--text-muted);
}

.auth__note { position: relative; margin: 0; font-size: var(--fs-footnote); color: var(--text-faint); }

.auth__main {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--space-8) var(--space-6);
}

@media (max-width: 980px) {
  .auth { grid-template-columns: 1fr; }
  .auth__aside { display: none; }
}
</style>
