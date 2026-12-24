<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { campusEpoch, campusRequest } from './runtime'

const choices = [
  { key:'answer_style', name:'回答详略', options:{brief:'简洁',detailed:'详细'} },
  { key:'timetable_view', name:'课表偏好', options:{day:'按天',week:'按周'} },
  { key:'notification_view', name:'通知偏好', options:{all:'全部',unread:'仅未读'} },
  { key:'permission_reminder', name:'授权提醒备注', options:{ask_each_time:'每次提醒',show_scope:'显示使用范围'} },
] as const
type Key = typeof choices[number]['key']
const saved=ref<Partial<Record<Key,string>>>({}), busy=ref(false), failed=ref(false), loading=ref(true)
let serial=0
function read(response:unknown){
  if(!response||typeof response!=='object'||!('items' in response)||!Array.isArray(response.items)) throw Error()
  const result:Partial<Record<Key,string>>={}
  for(const row of response.items){
    const choice=choices.find(c=>c.key===row?.key)
    if(!choice||!Object.prototype.hasOwnProperty.call(choice.options,row.value)||result[choice.key]!==undefined) throw Error()
    result[choice.key]=row.value
  }
  return result
}
async function update(key?:Key,value?:string){
  const version=++serial
  if(!key){loading.value=true;saved.value={}}
  busy.value=true; failed.value=false
  try {
    const response=key?(value?await campusRequest('memorySet',{key,value}):await campusRequest('memoryForget',{key})):await campusRequest('memoryList')
    if(version===serial)saved.value=read(response)
  } catch { if(version===serial) failed.value=true }
  finally { if(version===serial){busy.value=false;loading.value=false} }
}
watch(campusEpoch,()=>{++serial;saved.value={};busy.value=false})
onMounted(()=>{void update()})
onBeforeUnmount(()=>{++serial})
</script>

<template>
  <section class="campus-pref" aria-labelledby="campus-pref-heading">
    <h3 id="campus-pref-heading">校园偏好</h3>
    <p v-if="loading" role="status">正在读取…</p>
    <p v-if="failed" role="alert">偏好未能同步。<button type="button" @click="update()">重新读取</button></p>
    <label v-for="item in choices" :key="item.key">
      <span>{{item.name}}</span>
      <select :value="saved[item.key]||''" :disabled="busy||failed"
        @change="update(item.key,($event.target as HTMLSelectElement).value)">
        <option value="">不记住</option>
        <option v-for="(label,value) in item.options" :key="value" :value="value">{{label}}</option>
      </select>
    </label>
    <small>授权提醒不代表已授权访问数据。</small>
  </section>
</template>

<style scoped>
.campus-pref{border-top:1px solid var(--border);padding-top:15px;margin-top:16px}
h3{font-size:inherit;margin:0 0 8px}.campus-pref label{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:6px 0}
select,button{font:inherit;color:var(--text);background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-md);padding:4px 8px}
select:focus-visible,button:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
.campus-pref small{color:var(--text-muted)}.campus-pref p{margin:4px 0}
</style>
