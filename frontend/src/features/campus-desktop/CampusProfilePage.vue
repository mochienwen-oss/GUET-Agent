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
import { desktopAvatar, setDesktopAvatar, resetServerAvatar } from './desktop-avatar'
import { playDesktopMotion } from './desktop-motion'

type Identity = { displayName:string; maskedAccount:string; sessionRemainingSeconds:number|null }
const router=useRouter()
const school=computed(()=>campusScope.value==='school'&&campusStatus.value.authenticated)
const identity=ref<Identity>()
const loginHistory=ref<string[]>([]),historyState=ref('')
async function loadLogins(){const t=campusEpoch.value;try{const r=await campusRequest<{items:{at:string}[]}>('loginHistory');if(t===campusEpoch.value){loginHistory.value=r.items.map(i=>i.at);historyState.value=loginHistory.value.length?'':'没有已记录的登录。'}}catch{if(t===campusEpoch.value)historyState.value='登录记录暂时不可用。'}}
const reading=ref(false), saving=ref(false), editing=ref(false), reauthOpen=ref(false)
const draft=ref(''), feedback=ref(''), avatarFeedback=ref('')
const avatarInput=ref<HTMLInputElement>(), avatarBusy=ref(false)
const avatarStamp=ref<HTMLElement>(), nameEditor=ref<HTMLElement>()
let revision=0

const name=computed(()=>identity.value?.displayName||campusStatus.value.name||'校园账号')
const deadline=computed(()=>{
  const seconds=identity.value?.sessionRemainingSeconds
  if(typeof seconds!=='number'||!Number.isFinite(seconds))return ''
  if(seconds<60)return '不足 1 分钟'
  const minutes=Math.floor(seconds/60), days=Math.floor(minutes/1440)
  const hours=Math.floor(minutes%1440/60)
  return days+' 天 '+hours+' 小时 '+minutes%60+' 分钟'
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
  loginHistory.value=[];historyState.value='';if(school.value)void loadLogins()
  void readProfile()
}, {immediate:true,flush:'post'})
onBeforeUnmount(()=>{revision++})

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
    if(await setDesktopAvatar(photo)&&scope===campusEpoch.value)avatarFeedback.value='账号头像已更新。'
  }catch{
    if(scope===campusEpoch.value)avatarFeedback.value='无法使用这张图片。请选择不超过 4 MB 的 PNG 或 JPEG 图片。'
  }finally{
    input.value=''
    if(scope===campusEpoch.value)avatarBusy.value=false
  }
}
async function resetAvatar(){try{await resetServerAvatar();avatarFeedback.value='已恢复默认头像。'}catch{avatarFeedback.value='头像未修改。'}}
async function renew(){
  reauthOpen.value=false
  await leaveCampus('relogin')
  await router.push(desktopLogin(desktopPanel('campus-profile')))
}
</script>

<template>
  <article id="campus-profile" class="desktop-profile" aria-label="个人中心">
    <section id="campus-profile-identity" class="profile-card" aria-label="账号资料">
      <div class="profile-card-head">
        <span id="campus-profile-avatar" ref="avatarStamp" class="desktop-profile-avatar" aria-hidden="true">
          <img v-if="school&&desktopAvatar" :src="desktopAvatar" alt="" />
          <Icon v-else name="user" :size="26" />
        </span>
        <div class="identity-data">
          <div class="identity-name">
            <strong id="campus-profile-current-name">{{school ? name : '未登录'}}</strong>
            <button v-if="school&&!editing" id="campus-profile-edit-name" class="profile-edit" type="button"
              :disabled="reading||!identity" @click="beginEdit"><Icon name="edit" :size="16" />修改昵称</button>
          </div>
          <span v-if="school" id="campus-profile-masked">学校账号 · {{identity?.maskedAccount || '****'}}</span>
        </div>
        <span class="profile-state" :class="{'profile-state--active':school}">{{school ? '已登录' : '未连接'}}</span>
      </div>

      <form v-if="school&&editing" ref="nameEditor" class="desktop-profile-name-form" novalidate @submit.prevent="saveName" @keydown.esc.stop="cancelEdit">
        <AppInput id="campus-profile-display-name" v-model="draft" label="个人昵称" :maxlength="48" :disabled="saving" />
        <AppButton id="campus-profile-save-name" type="submit" size="sm" variant="primary" :loading="saving" :disabled="!draft.trim()">保存</AppButton>
        <AppButton type="button" size="sm" :disabled="saving" @click="cancelEdit">取消</AppButton>
      </form>
      <span v-if="feedback" class="desktop-profile-muted" role="status">{{feedback}}</span>

      <div v-if="school" class="profile-avatar-actions">
        <input id="campus-profile-avatar-input" ref="avatarInput" class="sr-only" type="file"
          aria-label="选择本地 PNG 或 JPEG 头像" accept="image/png,image/jpeg" :disabled="avatarBusy" tabindex="-1" @change="changeAvatar" />
        <button id="campus-profile-avatar-pick" class="profile-edit" type="button" :disabled="avatarBusy" title="同步到当前校园助手账号" @click="avatarInput?.click()">更换头像</button>
        <button v-if="desktopAvatar" id="campus-profile-avatar-restore" type="button" class="profile-edit" @click="resetAvatar">恢复默认</button>
        <span v-if="avatarFeedback" class="desktop-profile-muted" role="status">{{avatarFeedback}}</span>
      </div>

      <div class="profile-card-foot">
        <div v-if="school" class="profile-session">
          <span>校园会话剩余</span>
          <strong id="campus-profile-session-remaining">{{deadline || (reading ? '读取中' : '暂不可用')}}</strong>
        </div>
        <div class="profile-actions">
          <template v-if="school">
            <button id="campus-profile-reauth" type="button" class="profile-pill profile-pill--renew" @click="reauthOpen=true">重新登录</button>
            <button id="campus-profile-logout" type="button" class="profile-pill profile-pill--exit" @click="leaveCampus('logout')">退出登录</button>
          </template>
          <RouterLink v-else id="campus-profile-login" class="profile-pill profile-pill--renew" :to="desktopLogin(desktopPanel('campus-profile'))">登录校园账号</RouterLink>
        </div>
      </div>
    </section>
    <AppSection v-if="school" id="campus-profile-history" title="最近登录"><ul v-if="loginHistory.length"><li v-for="(at,i) in loginHistory" :key="i">{{new Date(at).toLocaleString('zh-CN')}}</li></ul><p v-else>{{historyState||'读取中…'}}</p></AppSection>
    <AppSection id="campus-profile-email" title="通知与邮件">
      <AppRow label="教学平台">
        <RouterLink :to="inboxLink('notifications')">校园通知</RouterLink>
        <RouterLink :to="inboxLink('todos')">教学待办</RouterLink>
      </AppRow>
      <AppRow label="邮件通知与发送" last>
        <RouterLink id="campus-profile-email-link" :to="{name:'campus-email'}">草稿与预览</RouterLink>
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
.desktop-profile{width:min(100%,850px);margin-inline:auto;padding:clamp(16px,4vw,32px);min-width:0}
.profile-card{display:grid;gap:16px;padding:clamp(16px,3vw,24px);border:1px solid var(--border);border-radius:16px;background:var(--surface);box-shadow:0 8px 24px -20px rgb(18 28 55 / .28)}
.profile-card-head{display:flex;align-items:center;gap:16px;flex-wrap:wrap}
.desktop-profile-avatar{width:64px;height:64px;flex:none;display:grid;place-items:center;border-radius:12px;background:var(--accent-soft);color:var(--accent-ink);overflow:hidden}
.desktop-profile-avatar img{width:100%;height:100%;object-fit:cover}
.identity-data{display:grid;min-width:0;gap:4px;flex:1;overflow-wrap:anywhere}
.identity-data>span,.profile-session>span{color:var(--text-muted);font-size:var(--fs-small);font-variant-numeric:tabular-nums}
.identity-name,.profile-avatar-actions,.profile-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.identity-name strong{font-size:clamp(20px,3vw,26px);font-weight:600;line-height:1.2;overflow-wrap:anywhere}
.profile-edit,.profile-pill{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:36px;padding:0 12px;color:var(--accent-ink);cursor:pointer;text-decoration:none}
.profile-edit:hover:not(:disabled){background:var(--accent-soft)}
.profile-edit{border-radius:8px;font-size:var(--fs-small)}
.profile-edit:disabled{opacity:.5;cursor:default}
.profile-state{display:inline-flex;align-items:center;gap:8px;color:var(--text-muted);font-size:var(--fs-small)}
.profile-state::before{content:'';width:8px;height:8px;border-radius:50%;background:currentColor}
.profile-state--active{color:var(--accent-ink)}
.profile-card-foot{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;border-top:1px solid var(--border);padding-top:16px}
.profile-session{display:grid;gap:4px;font-variant-numeric:tabular-nums}
.profile-session strong{font-weight:600}
.profile-pill{min-height:40px;padding:0 16px;border:1px solid var(--border);border-radius:20px}
.profile-pill--renew{background:var(--accent-soft);border-color:var(--accent-border)}
.profile-pill--exit{color:var(--danger)}
.profile-pill:hover{border-color:currentColor}
.profile-pill:focus-visible,.profile-edit:focus-visible{outline:2px solid var(--accent-ink);outline-offset:2px}
.desktop-profile-muted{color:var(--text-muted);font-size:var(--fs-small);overflow-wrap:anywhere}
.desktop-profile-name-form{display:flex;align-items:end;gap:8px;flex-wrap:wrap;transform-origin:left center}
@media(max-width:440px){.profile-card-head{gap:12px}.desktop-profile-avatar{width:48px;height:48px}.profile-actions{max-width:100%}}
</style>
