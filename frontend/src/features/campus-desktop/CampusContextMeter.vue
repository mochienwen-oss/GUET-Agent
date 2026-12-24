<script setup lang="ts">
import { computed, ref } from 'vue'
import type { ContextUsage } from './runtime'

const props=defineProps<{usage?:ContextUsage; pending:boolean}>()
const hover=ref(false), focus=ref(false), pinned=ref(false), dismissed=ref(false)
const open=computed(()=>!dismissed.value&&(hover.value||focus.value||pinned.value))
const counts=new Intl.NumberFormat('zh-CN')
const labels=[
  ['system','静态系统提示'],['tools','工具定义'],['recent','近期消息'],
  ['summary','压缩信息'],['retrieval','检索证据'],['question','本轮输入'],
  ['output_reserve','输出预留'],['tool_results','工具记录'],['preferences','校园偏好'],['pending','未完成目标'],['overhead','消息封装'],
] as const
const ratio=computed(()=>{
  const data=props.usage
  return (data?.scope==='local_history'||data?.mode!=='local')&&data?.max_tokens ? data.used_tokens/data.max_tokens*100:undefined
})
const percent=computed(()=>ratio.value===undefined?'—':ratio.value>0&&ratio.value<0.1?'<0.1%':`${Number(ratio.value.toFixed(1))}%`)
const title=computed(()=>!props.usage?(props.pending?'等待本轮用量':'暂无用量数据'):
  props.usage.scope==='local_history'?'本地会话上下文估算':
  props.usage.mode==='local'?'本轮由本地处理':
  props.usage.mode==='provider'?'服务商报告的总量':'本轮上下文估算')
function share(n?:number){
  if(n===undefined||!props.usage?.used_tokens)return ''
  const value=n*100/props.usage.used_tokens
  return value>0&&value<0.1?'<0.1%':Number(value.toFixed(1))+'%'
}

function enter(event:PointerEvent){
  if(event.pointerType==='mouse'){hover.value=true;dismissed.value=false}
}
function select(){
  if(pinned.value){close();return}
  pinned.value=true;dismissed.value=false
}
function close(){pinned.value=false;dismissed.value=true}
</script>

<template>
  <div class="context-meter" @pointerenter="enter" @pointerleave="hover=false" @keydown.esc.stop="close">
    <button type="button" class="context-meter-toggle" data-desktop-motion="off"
      :aria-label="'上下文用量：'+title+(ratio===undefined?'':'，'+percent)"
      :aria-expanded="open" aria-controls="campus-context-detail" :aria-describedby="open?'campus-context-detail':undefined"
      @focus="focus=true; dismissed=false" @blur="focus=false; pinned=false" @click="select">
      <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
        <circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" stroke-opacity=".22" stroke-width="2.3"/>
        <circle v-if="ratio!==undefined&&ratio>0" class="context-meter-arc" cx="12" cy="12" r="8.5"
          fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" pathLength="100"
          :stroke-dasharray="Math.min(100,ratio)+' 100'" transform="rotate(-90 12 12)"/>
      </svg>
      <span aria-hidden="true">{{ ratio===undefined&&usage?.mode==='local'?'本地':percent }}</span>
    </button>
    <div v-show="open" id="campus-context-detail" class="context-meter-detail" role="region" aria-label="上下文用量明细">
      <strong>{{title}}</strong>
      <template v-if="usage&&(usage.scope==='local_history'||usage.mode!=='local')">
        <p class="context-meter-total">{{counts.format(usage.used_tokens)}} / {{counts.format(usage.max_tokens)}} tokens · {{percent}}</p>
        <p v-if="usage.scope==='local_history'">这是本地会话预算，不是云模型实际收到的内容。</p>
        <p v-else-if="usage.mode==='provider'">服务商仅报告总量，不代表各类别的实测值。</p>
        <p v-if="usage.count_source==='model_tokenizer_estimate'">文本按 {{usage.count_model}} 分词；消息封装与输出预留为估算。</p>
        <p v-else-if="usage.count_source==='utf8_conservative_estimate'">未找到匹配的模型分词器，按 UTF-8 字节保守估算。</p>
        <dl v-if="usage.breakdown">
          <template v-for="[key,label] in labels" :key="key">
            <dt>{{label}}</dt><dd>{{usage.breakdown[key]===undefined?'—':counts.format(usage.breakdown[key])}} <small v-if="share(usage.breakdown[key])">{{share(usage.breakdown[key])}}</small></dd>
          </template>
        </dl>
        <p v-if="usage.public_compression_status==='committed'">已更新公开校规云端摘要（第 {{usage.public_compression_round}} 轮）。其余对话仅留在本机。</p>
        <p v-else-if="usage.public_compression_status==='fallback'">本轮未更新公开校规云端摘要。</p>
        <p v-if="usage.compression_status==='fallback'&&usage.public_compression_status!=='committed'">本机会话使用了保底裁剪。</p>
        <p v-else-if="usage.compressed">本轮已压缩历史<span v-if="usage.compression_round">（第 {{usage.compression_round}} 轮）</span>。</p>
      </template>
      <p v-else-if="usage?.mode==='local'">未调用模型，不计模型上下文用量。</p>
      <p v-else>{{ pending?'服务返回后可查看明细。':'当前服务未提供本轮用量；这不代表用量为零。' }}</p>
    </div>
  </div>
</template>

<style scoped>
.context-meter{position:relative;font-variant-numeric:tabular-nums}
.context-meter-toggle{display:flex;align-items:center;gap:3px;min-block-size:32px;min-inline-size:39px;padding:2px 5px;border:0;border-radius:var(--radius-md);background:transparent;color:var(--text-muted);white-space:nowrap;cursor:pointer}
.context-meter-toggle:hover,.context-meter-toggle[aria-expanded=true]{background:var(--accent-soft);color:var(--accent-ink)}
.context-meter-toggle:focus-visible{outline:2px solid var(--accent-ink);outline-offset:2px}
.context-meter-arc{color:var(--accent-ink)}
.context-meter-detail{position:absolute;z-index:10;inset-inline-end:0;inset-block-end:100%;width:min(278px,calc(100vw - 80px));max-height:55dvh;overflow:auto;box-sizing:border-box;padding:12px 14px;border:1px solid var(--border);border-radius:var(--radius-lg);background:var(--surface);color:var(--text);box-shadow:var(--shadow-lg);line-height:1.55}
.context-meter-detail strong{font-size:var(--fs-small)}
.context-meter-detail p{margin:4px 0;color:var(--text-muted)}
.context-meter-detail .context-meter-total{color:var(--text)}
.context-meter-detail dl{display:grid;grid-template-columns:1fr auto;gap:2px 12px;margin:8px 0 4px;border-block-start:1px solid var(--border);padding-top:6px}
.context-meter-detail dd{margin:0;text-align:end}
</style>
