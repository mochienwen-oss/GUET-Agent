<script setup lang="ts">
import {onBeforeUnmount,ref,watch} from 'vue'
import AppDialog from '@/components/ui/AppDialog.vue'
import {campusEpoch,campusRequest} from './runtime'
const props=defineProps<{owner:number;ensureConversation:(owner:number)=>Promise<string>;conversation?:string;attached?:{handle:string;name:string}}>()
const emit=defineEmits<{attached:[owner:number,epoch:number,file:{handle:string;name:string}|undefined]}>()
type Info={columns:string[];rows:number;sample:Record<string,unknown>[];sheets:string[];sheet:string}
const input=ref<HTMLInputElement>(),busy=ref(false),open=ref(false),info=ref<Info>(),operation=ref('missing'),group=ref(''),value=ref(''),weightList=ref(''),identifier=ref(''),result=ref(''),fileOut=ref<{handle:string;name:string}>()
let serial=0
function clear(){serial++;open.value=false;busy.value=false;info.value=undefined;result.value='';fileOut.value=undefined}
watch(campusEpoch,clear);onBeforeUnmount(clear);watch(()=>props.attached?.handle,(next,old)=>{if(old&&next!==old)clear()})
async function describe(id:string,handle:string,sheet?:string){const r=await campusRequest<{status:string;data:Info}>('describeTable',{id,handle,...(sheet?{sheet}:{})});if(r.status!=='ok'&&r.status!=='success'||!Array.isArray(r.data?.columns))throw Error('describe');return r.data}
async function upload(event:Event){const el=event.target as HTMLInputElement,file=el.files?.[0];el.value='';if(!file)return
 if(!/\.(xlsx|csv)$/i.test(file.name)||file.size>8*1024*1024||!file.size){result.value='请选择不超过 8 MB 的 XLSX 或 CSV 文件。';return}
 const ticket=++serial,epoch=campusEpoch.value,owner=props.owner;busy.value=true;result.value=''
 try{const id=await props.ensureConversation(owner),bytes=new Uint8Array(await file.arrayBuffer());
 if(ticket!==serial||epoch!==campusEpoch.value)return
 const r=await campusRequest<{handle:string;name:string}>('attachTable',{id,name:file.name,bytes});
 if(ticket!==serial||epoch!==campusEpoch.value||props.conversation!==id)return;emit('attached',owner,epoch,r);
 const data=await describe(id,r.handle);if(ticket===serial&&epoch===campusEpoch.value){info.value=data;fileOut.value=undefined}
 }catch{if(ticket===serial)result.value='文件未能读取。请检查文件格式后重试。'}finally{if(ticket===serial)busy.value=false}}
async function view(sheet?:string){if(!props.conversation||!props.attached)return;const ticket=++serial;busy.value=true
 try{const data=await describe(props.conversation,props.attached.handle,sheet);if(ticket!==serial)return;info.value=data;group.value=data.columns[0]||'';value.value=data.columns[1]||data.columns[0]||'';open.value=true}
 catch{result.value='无法取得表格内容。'}finally{if(ticket===serial)busy.value=false}}
async function compute(){if(!props.conversation||!props.attached)return;const ticket=++serial;result.value='';busy.value=true;fileOut.value=undefined
 try{const weights=Object.fromEntries(weightList.value.split(/[，,\n]+/).filter(Boolean).map(x=>{const [name,v]=x.split('=');if(!name?.trim()||!v?.trim()||!Number.isFinite(Number(v)))throw Error('weight');return [name.trim(),Number(v)]}));
 const r=await campusRequest<{status:string;data:{summary?:string};file?:{name:string;handle:string}}>('computeTable',{id:props.conversation,handle:props.attached.handle,operation:operation.value,sheet:info.value?.sheet,...(operation.value==='group_stats'?{group_by:[group.value],values:[value.value]}:{}),...(operation.value==='weighted'?{weights}:{}),...(identifier.value?{id_column:identifier.value}:{})});
 if(ticket!==serial)return;fileOut.value=r.file;result.value=r.data?.summary||(r.file?'分析完成。':'没有生成结果文件。')
 }catch{if(ticket===serial)result.value='分析未完成，请核对所选列和参数。'}finally{if(ticket===serial)busy.value=false}}
async function download(){if(!fileOut.value)return;try{await campusRequest('downloadArtifact',{id:props.conversation,handle:fileOut.value.handle})}catch{result.value='未能保存结果文件。'}}
</script>
<template><div class="table-tools"><input ref="input" type="file" class="sr-only" accept=".xlsx,.csv" @change="upload"/><button type="button" :disabled="busy" @click="input?.click()">附表</button><template v-if="attached"><button type="button" :disabled="busy" @click="view()">{{attached.name}}</button><button type="button" @click="emit('attached',owner,campusEpoch,undefined)">移除附件</button></template><small v-if="result&&!open" role="status">{{result}}</small>
<AppDialog v-model="open" title="查看与分析表格" width="720px"><div v-if="info" class="sheet-editor">
<label>工作表 <select :value="info.sheet" @change="view(($event.target as HTMLSelectElement).value)"><option v-for="sheet in info.sheets" :key="sheet">{{sheet}}</option></select> · {{info.rows}} 行</label>
<div class="sheet-scroll"><table><thead><tr><th v-for="k in info.columns" :key="k">{{k}}</th></tr></thead><tbody><tr v-for="(row,i) in info.sample" :key="i"><td v-for="k in info.columns" :key="k">{{row[k]??'—'}}</td></tr></tbody></table></div>
<label>分析方式 <select v-model="operation"><option value="missing">检查缺失值</option><option value="duplicates">检查重复行</option><option value="group_stats">分组统计</option><option value="weighted">加权成绩</option></select></label>
<template v-if="operation==='group_stats'"><label>分组列 <select v-model="group"><option v-for="k in info.columns" :key="k">{{k}}</option></select></label><label>数值列 <select v-model="value"><option v-for="k in info.columns" :key="k">{{k}}</option></select></label></template>
<label v-if="operation==='weighted'">各列权重 <input v-model="weightList" placeholder="平时=0.4, 期末=0.6"/></label><label v-if="operation==='duplicates'">查重依据 <select v-model="identifier"><option value="">整行（所有列）</option><option v-for="k in info.columns" :key="k">{{k}}</option></select></label><p role="status">{{result}}</p></div>
<template #footer><button type="button" :disabled="busy" @click="compute">运行分析</button><button v-if="fileOut" type="button" @click="download">保存结果</button></template></AppDialog></div></template>
<style scoped>.table-tools{display:flex;align-items:center;gap:6px;flex-wrap:wrap}.sheet-editor{display:grid;gap:12px;min-width:0}.sheet-scroll{overflow:auto;max-height:240px}.sheet-scroll table{border-collapse:collapse}.sheet-scroll td,.sheet-scroll th{padding:6px 10px;text-align:left;border-bottom:1px solid var(--border);white-space:nowrap}</style>

