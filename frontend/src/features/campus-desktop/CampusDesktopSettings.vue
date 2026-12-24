<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import CampusMemoryPreferences from './CampusMemoryPreferences.vue'
import { campusScope, campusStatus } from './runtime'
import Icon from '@/components/common/Icon.vue'
import AppDialog from '@/components/ui/AppDialog.vue'
import AppButton from '@/components/ui/AppButton.vue'
import { notificationAutoRefresh, reduceInteractionMotion } from './desktop-settings'
import { playDesktopMotion } from './desktop-motion'

const open=ref(false)
function show(event:MouseEvent){
  const icon=(event.currentTarget as HTMLElement).querySelector('svg')
  playDesktopMotion(icon,[{rotate:'0deg'},{rotate:'42deg',offset:.68},{rotate:'0deg'}],320,'settings-gear')
  open.value=true
}
function trapTab(event:KeyboardEvent){
  if(!open.value||event.key!=='Tab')return
  const dialog=document.getElementById('campus-settings-auto-refresh')?.closest('[role=dialog]')
  const items=dialog?.querySelectorAll<HTMLElement>('button:not([disabled]),input:not([disabled]),select:not([disabled])')
  if(!items?.length)return
  const first=items[0], last=items[items.length-1]
  if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus()}
  if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus()}
}
onMounted(()=>document.addEventListener('keydown',trapTab))
onBeforeUnmount(()=>document.removeEventListener('keydown',trapTab))
</script>

<template>
  <button id="campus-desktop-settings" class="campus-chat-icon settings-trigger" type="button"
    data-desktop-motion="off" aria-label="设置" title="设置" aria-haspopup="dialog" :aria-expanded="open" @click="show">
    <Icon name="gear" :size="18" />
  </button>
  <AppDialog v-model="open" title="设置" width="440px">
    <label class="settings-row">
      <span><strong>自动刷新通知</strong><small>通知面板打开且窗口在前台时，每分钟刷新</small></span>
      <input id="campus-settings-auto-refresh" v-model="notificationAutoRefresh" type="checkbox" role="switch" />
    </label>
    <label class="settings-row">
      <span><strong>减少交互动效</strong><small>关闭点击与切换反馈动画，不影响启动动画</small></span>
      <input id="campus-settings-reduce-motion" v-model="reduceInteractionMotion" type="checkbox" role="switch" />
    </label>
    <CampusMemoryPreferences v-if="open && campusScope==='school' && campusStatus.authenticated" />
    <template #footer><AppButton variant="primary" @click="open=false">完成</AppButton></template>
  </AppDialog>
</template>

<style scoped>
.settings-trigger{flex:none}
.settings-row{display:flex;align-items:center;justify-content:space-between;gap:16px;cursor:pointer}
.settings-row+.settings-row{border-top:1px solid var(--border);margin-top:16px;padding-top:16px}
.settings-row span{display:grid;gap:4px}
.settings-row strong{font-weight:600}
.settings-row small{color:var(--text-muted);font-size:var(--fs-small)}
.settings-row input{flex:none;width:20px;height:20px;accent-color:var(--accent)}
@media(prefers-reduced-motion:reduce){
  :global(.dlg-root:has(#campus-settings-auto-refresh)),:global(.dlg-root:has(#campus-settings-auto-refresh) .dlg){transition:none!important;transform:none!important}
}
</style>
