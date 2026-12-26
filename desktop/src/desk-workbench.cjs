'use strict';
const {randomUUID}=require('node:crypto');
const binaryTypes={md:['text/markdown','text/plain'],docx:['application/vnd.openxmlformats-officedocument.wordprocessingml.document'],xlsx:['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'],csv:['text/csv']};
const maxFile=8*1024*1024;
function remembered(i,row,role,fail){
 if(!row||!/^[-a-zA-Z0-9_]{1,100}$/.test(row.file_id))fail('invalid_service_response');
 const name=(typeof row.filename==='string'?row.filename:'表格附件').split(/[\\/]/).pop().slice(0,140);
 const assets=(i.assets??=new Map());
 const existing=[...assets].find(([,h])=>h.id===row.file_id&&h.role===role);
 if(existing)return {handle:existing[0],name:existing[1].name};
 const handle=randomUUID();assets.set(handle,{id:row.file_id,name,role});return {handle,name};
}
// The owned messages endpoint supplies server-verified file records, not local
// paths. Mint only conversation-scoped renderer handles, as for direct uploads.
function rememberHistoryFiles(item,message,fail){
 const role=message.role==='assistant'?'result':'upload';
 const kind=role==='result'?'output':'table';
 if(!Array.isArray(message.files))return [];
 return message.files.filter(f=>f&&f.role===role&&typeof f.file_id==='string'&&/^[a-f0-9]{32}$/.test(f.file_id)&&
  typeof f.filename==='string'&&Object.hasOwn(binaryTypes,f.filename.split('.').pop().toLowerCase()))
  .map(f=>remembered(item,f,kind,fail));
}
function createWorkbench({known,withSession,fail}){
 const run=(args,fn)=>withSession(async(send,live)=>{const item=known(args.id);const result=await fn(item,send);live();if(known(args.id)!==item)fail('cancelled');return result});
 const text=(s,n)=>{if(typeof s!=='string'||!s.trim()||s.length>n)fail('invalid_input');return s.trim()};
 const asset=(i,a,role)=>{const h=i.assets?.get(a.handle);if(!h||role&&role!==h.role)fail('access_denied');return h;};
 const route=i=>'/api/conversations/'+i.server;
 function blob(args,mime,max=maxFile){if(!(args.bytes instanceof Uint8Array)||!args.bytes.length||args.bytes.length>max)fail('invalid_input');return new Blob([args.bytes],{type:mime});}
 const bare=(fn)=>args=>withSession(async(send,live)=>{const r=await fn(args,send);live();return r;});
 const sources=a=>{const id=String(a);if(!/^[-a-zA-Z0-9_]{1,100}$/.test(id))fail('invalid_service_response');return id};
 const authAvatar=r=>{const a=r?.avatar;if(a!==null&&(typeof a!=='string'||a.length>8*1024*1024||!/^data:image\/(?:jpeg|png);base64,[a-zA-Z0-9+/]+=*$/.test(a)))fail('invalid_service_response');return {avatar:a}};
 return {
 attachTable:a=>run(a,async(i,send)=>{const name=text(a.name,140);if(/[\\/:]/.test(name)||!/\.(xlsx|csv)$/i.test(name))fail('invalid_input');const form=new FormData();form.append('file',blob(a,/\.csv$/i.test(name)?binaryTypes.csv[0]:binaryTypes.xlsx[0]),name);return remembered(i,(await send(route(i)+'/files',{form})).file,'table',fail)}),
 describeTable:a=>run(a,async(i,send)=>{const f=asset(i,a,'table');const r=await send(route(i)+'/files/'+f.id+'/describe',{body:{...(a.sheet?{sheet:text(a.sheet,128)}:{})}});return {status:r.status,data:r.data}}),
 computeTable:a=>run(a,async(i,send)=>{const f=asset(i,a,'table');if(!['group_stats','weighted','missing','duplicates'].includes(a.operation))fail('invalid_input');
 const body={operation:a.operation};for(const k of ['sheet','group_by','values','weights','id_column'])if(a[k]!=null)body[k]=a[k];
 const r=await send(route(i)+'/files/'+f.id+'/compute',{body});return {status:r.status,data:r.data,...(r.file?{file:remembered(i,r.file,'output',fail)}: {})}}),
 exportAnswer:a=>run(a,async(i,send)=>{if(!['md','docx'].includes(a.format)||!i.assistants?.has(a.handle))fail('access_denied');const mid=i.messages.get(a.handle);if(!mid)fail('access_denied');
 return {name:'校园答复.'+a.format,bytes:await send(route(i)+'/messages/'+mid+'/export/'+a.format,{method:'GET',binary:binaryTypes[a.format]})}}),
 downloadArtifact:a=>run(a,async(i,send)=>{const f=asset(i,a);const ext=f.name.split('.').pop().toLowerCase();if(!Object.hasOwn(binaryTypes,ext))fail('invalid_input');
 return {name:f.name,bytes:await send(route(i)+'/files/'+sources(f.id)+'/download',{method:'GET',binary:binaryTypes[ext]})}}),
 avatarGet:bare(async(a,send)=>authAvatar(await send('/api/campus/profile/avatar',{method:'GET'}))),
 avatarPut:bare(async(a,send)=>{if(!['image/jpeg','image/png'].includes(a.mime))fail('invalid_input');const f=new FormData();f.append('file',blob(a,a.mime,4*1024*1024),a.mime==='image/png'?'avatar.png':'avatar.jpg');return authAvatar(await send('/api/campus/profile/avatar',{method:'PUT',form:f}))}),
 avatarDelete:bare(async(a,send)=>authAvatar(await send('/api/campus/profile/avatar',{method:'DELETE'}))),
 loginHistory:bare(async(a,send)=>{const r=await send('/api/campus/profile/login-history',{method:'GET'});if(!Array.isArray(r.items)||r.items.length>100)fail('invalid_service_response');return {items:r.items.map(({at})=>({at:text(at,64)}))}}),
 memoryList:bare(async(a,send)=>send('/api/campus/memory',{method:'GET'})),memorySet:bare(async(a,send)=>send('/api/campus/memory',{method:'PUT',body:{key:text(a.key,60),value:text(a.value,120)}})),memoryForget:bare(async(a,send)=>send('/api/campus/memory/forget',{body:{key:text(a.key,60)}}))
 };
}
module.exports={createWorkbench,rememberHistoryFiles};

