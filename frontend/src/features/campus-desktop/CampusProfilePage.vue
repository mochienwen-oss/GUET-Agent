<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import AppSection from '@/components/ui/AppSection.vue'
import AppRow from '@/components/ui/AppRow.vue'
import AppButton from '@/components/ui/AppButton.vue'
import AppDialog from '@/components/ui/AppDialog.vue'
import AppInput from '@/components/ui/AppInput.vue'
import Icon from '@/components/common/Icon.vue'
import { campusEpoch, campusRequest, campusStatus, campusScope, leaveCampus, refreshCampusStatus } from './runtime'
import { desktopLogin, desktopPanel, inboxLink } from './desktop-panels'
import { desktopAvatar, setDesktopAvatar, removeDesktopAvatar } from './desktop-avatar'
import { playDesktopMotion } from './desktop-motion'

type Identity = { displayName:string; maskedAccount:string; sessionRemainingSeconds:number|null }
const props=defineProps<{sessionCount?:number}>()
const router=useRouter()
const school=computed(()=>campusScope.value==='school'&&campusStatus.value.authenticated)
const status=computed(()=>({
  realLabel:campusStatus.value.serviceMode==='real-school'?'真实校园联调':campusStatus.value.serviceMode==='synthetic-school'?'合成验收':'未连接',
  connected:campusStatus.value.configured&&campusStatus.value.state!=='offline',
}))
const identity=ref<Identity>()
const checking=ref(false), reading=ref(false), saving=ref(false), editing=ref(false), reauthOpen=ref(false)
const draft=ref(''), note=ref(''), feedback=ref(''), avatarFeedback=ref('')
const avatarInput=ref<HTMLInputElement>(), avatarBusy=ref(false)
const avatarStamp=ref<HTMLElement>(), nameEditor=ref<HTMLElement>(), statusText=ref<HTMLElement>()
let revision=0

const name=computed(()=>identity.value?.displayName||campusStatus.value.name||'校园账号')
const deadline=computed(()=>{
  const seconds=identity.value?.sessionRemainingSeconds
  return typeof seconds!=='number'?''
    : seconds>=60?'校方会话约剩 '+Math.floor(seconds/60)+' 分钟':'校方会话即将到期'
})
async function readProfile(){
  if(!school.value)return
  const ticket=++revision
  reading.value=true
  try {
    const value=await campusRequest<Identity>('profileIdentity')
    if(ticket===revision&&school.value)identity.value=value
  }catch {
    if(ticket===revision&&school.value)feedback.value='暂时无法读取本机校园身份。'
  }finally {if(ticket===revision)reading.value=false}
}
watch(campusEpoch,()=>{
  revision++;identity.value=undefined;draft.value='';feedback.value='';avatarFeedback.value=''
  editing.value=false;reauthOpen.value=false;reading.value=false;saving.value=false;avatarBusy.value=false
  void readProfile()
}, {immediate:true,flush:'post'})
onBeforeUnmount(()=>{revision++})

async function check() {
  if(checking.value)return
  checking.value=true;note.value=''
  try {
    await refreshCampusStatus()
    note.value=status.value.connected?'已连接':'未找到可用服务'
    if(school.value)await readProfile()
  } catch {note.value='暂时无法联系本机服务。'}
  finally {
    checking.value=false
    await nextTick()
    playDesktopMotion(statusText.value,[
      {transform:'translateX(12px)',opacity:.62},{offset:.68,transform:'translateX(-2px)',opacity:1},{transform:'translateX(0)',opacity:1},
    ],300,'connection-result')
  }
}
function focusEditLabel(){
  void nextTick(()=>{if(school.value&&!editing.value)document.getElementById('campus-profile-edit-name')?.focus()})
}
watch(desktopAvatar,async()=>{
  const scope=campusEpoch.value
  if(!school.value)return
  await nextTick()
  if(!school.value||campusEpoch.value!==scope)return
  playDesktopMotion(avatarStamp.value,[
    {transform:'scale(.78) rotate(-8deg)'},{offset:.52,transform:'scale(1.085) rotate(3deg)'},{transform:'scale(1) rotate(0)'},
  ],365,'avatar-change')
})
async function beginEdit(){
  if(!school.value||!identity.value||saving.value)return
  draft.value=name.value;feedback.value='';editing.value=true
  await nextTick()
  if(!editing.value||!school.value)return
  nameEditor.value?.querySelector('input')?.focus()
  playDesktopMotion(nameEditor.value,[
    {transform:'translateX(18px) scale(.967)',opacity:.54},
    {offset:.72,transform:'translateX(-3px) scale(1.008)',opacity:1},{transform:'translateX(0) scale(1)',opacity:1},
  ],330,'profile-editor')
}
function cancelEdit(){
  if(saving.value)return
  editing.value=false;draft.value='';feedback.value='';focusEditLabel()
}
async function saveName(){
  const displayName=draft.value.trim()
  if(!school.value||!displayName||saving.value)return
  const ticket=++revision
  saving.value=true
  feedback.value=''
  try{
    const next=await campusRequest<Identity>('updateProfileName',{displayName})
    if(ticket!==revision||!school.value)return
    identity.value=next;editing.value=false;draft.value='';focusEditLabel()
    feedback.value='已保存桌面昵称，校方资料未变。'
    void refreshCampusStatus().catch(()=>{})
  }catch{if(ticket===revision&&school.value)feedback.value='昵称未保存。请使用 1 至 48 个可见字符后重试。'}
  finally{if(ticket===revision)saving.value=false}
}
async function changeAvatar(event:Event){
  const input=event.target as HTMLInputElement
  const photo=input.files?.[0]
  if(!photo||avatarBusy.value||!school.value)return
  const scope=campusEpoch.value
  avatarFeedback.value='';avatarBusy.value=true
  try{
    if(await setDesktopAvatar(photo)&&scope===campusEpoch.value)avatarFeedback.value='本地头像已更新，未上传。'
  }catch{
    if(scope===campusEpoch.value)avatarFeedback.value='无法使用这张图片。请选择不超过 4 MB 的 PNG 或 JPEG 图片。'
  }finally{
    input.value=''
    if(scope===campusEpoch.value)avatarBusy.value=false
  }
}
function resetAvatar(){
  removeDesktopAvatar();avatarFeedback.value='已恢复本窗口的默认头像。'
}
async function renew(){
  reauthOpen.value=false
  await leaveCampus('relogin')
  await router.push(desktopLogin(desktopPanel('campus-profile')))
}
</script>

<template>
  <article id="campus-profile" class="desktop-profile" aria-label="个人中心">
    <AppSection id="campus-profile-identity" title="账号">
      <AppRow label="账号身份">
        <span id="campus-profile-avatar" ref="avatarStamp" class="desktop-profile-avatar" aria-hidden="true">
          <img v-if="school&&desktopAvatar" :src="desktopAvatar" alt="" />
          <Icon v-else name="user" :size="22" />
        </span>
        <div v-if="school" class="identity-data"><b id="campus-profile-current-name">{{name}}</b>
          <small id="campus-profile-masked">{{identity?.maskedAccount || '****'}}</small></div>
        <b v-else>未登录</b>
      </AppRow>
      <AppRow v-if="school" label="桌面昵称">
        <form v-if="editing" ref="nameEditor" class="desktop-profile-name-form" novalidate @submit.prevent="saveName">
          <AppInput id="campus-profile-display-name" v-model="draft" label="桌面昵称" :maxlength="48" :disabled="saving" />
          <AppButton id="campus-profile-save-name" type="submit" size="sm" variant="primary" :loading="saving" :disabled="!draft.trim()">保存</AppButton>
          <AppButton type="button" size="sm" :disabled="saving" @click="cancelEdit">取消</AppButton>
        </form>
        <AppButton v-else id="campus-profile-edit-name" type="button" size="sm" data-desktop-motion="off" :disabled="reading||!identity" @click="beginEdit">
          <Icon name="edit" :size="15" />修改昵称
        </AppButton>
        <span v-if="feedback||editing" class="desktop-profile-muted" role="status">{{feedback || '仅修改桌面昵称'}}</span>
      </AppRow>
      <AppRow v-if="school" label="本窗口头像">
        <input id="campus-profile-avatar-input" ref="avatarInput" class="sr-only" type="file"
          aria-label="选择本地 PNG 或 JPEG 头像" accept="image/png,image/jpeg" :disabled="avatarBusy" tabindex="-1" @change="changeAvatar" />
        <AppButton id="campus-profile-avatar-pick" type="button" size="sm" :disabled="avatarBusy"
          title="仅本窗口显示，不上传" aria-description="仅本窗口显示，不上传" @click="avatarInput?.click()">选择本地头像</AppButton>
        <button v-if="desktopAvatar" id="campus-profile-avatar-restore" type="button" class="desktop-profile-link" @click="resetAvatar">恢复默认</button>
        <span v-if="avatarFeedback" class="desktop-profile-muted" role="status">{{avatarFeedback}}</span>
      </AppRow>
      <AppRow label="学校账号" last>
        <template v-if="school">
          <button id="campus-profile-logout" class="desktop-profile-link is-danger" type="button" @click="leaveCampus('logout')">退出校园账号</button>
          <button id="campus-profile-reauth" type="button" class="desktop-profile-link" @click="reauthOpen=true">重新登录</button>
        </template>
        <RouterLink v-else id="campus-profile-login" :to="desktopLogin(desktopPanel('campus-profile'))">登录校园账号</RouterLink>
        <span v-if="school&&deadline" class="desktop-profile-muted">{{deadline}}</span>
      </AppRow>
    </AppSection>
    <AppSection id="campus-profile-email" title="通知与邮件">
      <AppRow label="教学平台">
        <RouterLink :to="inboxLink('notifications')">校园通知</RouterLink>
        <RouterLink :to="inboxLink('todos')">教学待办</RouterLink>
      </AppRow>
      <AppRow label="邮件通知与发送" last>
        <RouterLink id="campus-profile-email-link" :to="{name:'campus-email'}">草稿与预览</RouterLink>
      </AppRow>
    </AppSection>
    <AppSection id="campus-profile-display" title="显示与会话">
      <AppRow label="当前外观"><Icon name="sun" :size="16" />浅色</AppRow>
      <AppRow label="本窗口会话" last>{{props.sessionCount??0}} 条</AppRow>
    </AppSection>
    <AppSection id="campus-profile-about" title="本机服务">
      <AppRow label="版本">0.8.11 · {{status.realLabel}}</AppRow>
      <AppRow label="校园连接" last>
        <AppButton id="campus-profile-check" type="button" size="sm" :loading="checking" @click="check">重新检查</AppButton>
        <span ref="statusText" role="status">{{note || (status.connected ? '已连接' : '未连接')}}</span>
      </AppRow>
    </AppSection>

    <AppDialog v-model="reauthOpen" title="重新登录校园账号">
      重新登录会先结束本次校内会话并清除窗口里的个人数据。
      <template #footer>
        <AppButton type="button" @click="reauthOpen=false">取消</AppButton>
        <AppButton id="campus-profile-reauth-confirm" type="button" variant="primary" @click="renew">退出并重新登录</AppButton>
      </template>
    </AppDialog>
  </article>
</template>

<style scoped>
.desktop-profile{width:min(100%,850px);margin-inline:auto;padding:clamp(16px,3.5vw,32px);min-width:0}
.desktop-profile :deep(.sec:first-child){padding-top:0;border-top:0}
.desktop-profile-muted{margin:0;color:var(--text-muted);font-size:var(--fs-small);overflow-wrap:anywhere}
.desktop-profile-link{padding:0;border:0;background:none;font:inherit;color:var(--accent-ink);cursor:pointer;text-decoration:underline;text-underline-offset:3px}
.desktop-profile-link.is-danger{color:var(--danger)}
.desktop-profile-avatar{width:52px;height:52px;flex:none;display:grid;place-items:center;border-radius:var(--radius-md);background:var(--accent-soft);color:var(--accent-ink);overflow:hidden}
.desktop-profile-avatar img{width:100%;height:100%;object-fit:cover}
.identity-data{display:grid;min-width:0;gap:2px;overflow-wrap:anywhere}
.identity-data small{color:var(--text-muted);font-variant-numeric:tabular-nums}
.desktop-profile-name-form{display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap}
.desktop-profile-name-form{transform-origin:left center}
</style>
