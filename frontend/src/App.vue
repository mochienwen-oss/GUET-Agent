<template>
  <el-config-provider :locale="elLocale">
    <RouterView />
    <AppToast />
  </el-config-provider>
</template>

<script setup lang="ts">
// App.vue 只做三件事：装 EP 的 locale、渲染当前页面、挂全局提示条。
// 布局在 layouts/ 里，页面在 pages/ 里 —— 根组件不承担任何布局职责，
// 否则登录页与主应用会互相污染。
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import en from 'element-plus/es/locale/lang/en'
import AppToast from '@/components/ui/AppToast.vue'

const { locale } = useI18n()
// EP 的语言包与我们的语言共用同一个 locale，避免「界面中文、日期控件英文」。
const elLocale = computed(() => (locale.value === 'en-US' ? en : zhCn))
</script>
