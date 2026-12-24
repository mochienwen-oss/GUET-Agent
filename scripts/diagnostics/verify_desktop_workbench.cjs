'use strict';
const assert=require('node:assert/strict');
const {createFullChat}=require('../../desktop/src/full-chat.cjs');
const calls=[];const fileId='0123456789abcdef0123456789abcdef';
const send=async(path,opt)=>{calls.push({path,opt});
 if(path==='/api/conversations')return {id:7,title:'测试'};
 if(path.endsWith('/messages'))return [{id:17,role:'user',content:'问题'},{id:18,role:'assistant',content:'答复'}];
 if(path.endsWith('/files'))return {file:{file_id:fileId,filename:'表.csv',size:3}};
 if(path.endsWith('/describe'))return {status:'ok',data:{columns:['a'],rows:1,sample:[{a:1}]}};
 if(path.endsWith('/export/md'))return Buffer.from('# 答复');
 throw Error('unexpected: '+path)};
(async()=>{
 const chat=createFullChat({enabled:true,fail(c){throw Error(c)},services:{},withSession:fn=>fn(send,()=>{},true)});
 const m=chat.methods, {id}=await m.conversationCreate({title:'测试'});
 const fixture=await m.attachTable({id,name:'表.csv',bytes:new Uint8Array([97,10,49])});
 assert.equal(calls.at(-1).path,'/api/conversations/7/files');assert(calls.at(-1).opt.form.get('file'));
 assert(fixture.handle!==fileId);assert.equal(fixture.name,'表.csv');
 const profile=await m.describeTable({id,handle:fixture.handle});
 assert.equal(profile.data.rows,1);
 const history=await m.conversationMessages({id});
 const out=await m.exportAnswer({id,handle:history[1].id,format:'md'});
 assert.match(Buffer.from(out.bytes).toString(),/答复/);
 await assert.rejects(async()=>m.exportAnswer({id,handle:history[0].id,format:'md'}));
 chat.reset();await assert.rejects(async()=>m.describeTable({id,handle:fixture.handle}));
 console.log('PASS: scoped upload, inspect, assistant export, invalidation on logout');
})().catch(e=>{console.error(e);process.exitCode=1});

