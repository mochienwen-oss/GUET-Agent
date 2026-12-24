'use strict';
// Actual candidate Vue components in a fresh headless desktop Chromium context.
// Only synthetic cards. Renderer checks both buttons + native dialogs. No campus or model service.
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),http=require('node:http');
const {spawn}=require('node:child_process'),{createRequire}=require('node:module');
const {randomUUID}=require('node:crypto');
const root=path.resolve(__dirname,'../..'), deps=path.resolve(process.argv[2]);
const req=createRequire(path.join(deps,'package.json')),esbuild=req('esbuild'),sfc=req('@vue/compiler-sfc');
const dir=path.join(root,'frontend/src/features/campus-desktop');
async function run(){
 const code=[
  "import {createApp,h,ref,nextTick} from 'vue';import Tables from './CampusTableTools.vue';import Mail from './CampusServices.vue';import {initializeCampus} from './runtime';",
  "const calls=[],status={serviceMode:'real-school',configured:true,authenticated:true,state:'authenticated'};const sources=['notification','todo','exam'];const prefs={enabled:false,mode:'scheduled',send_time:'18:00',scheduled_sources:{notification:true,todo:true,exam:true},template:'compact',availability:'ready',mail_ready:true,verified_email:'student@example.invalid',pending_email:null};",
  "window.guetCampus={async request(op,args){calls.push(op);const value=op==='status'?status:op==='emailSettings'?prefs:op==='emailDeliveries'?[]:op==='attachTable'?{handle:'h',name:'fixture.csv'}:op==='describeTable'?{status:'ok',data:{columns:['项目','分数'],rows:1,sample:[{项目:'测试',分数:8}],sheets:['表1'],sheet:'表1'}}:op==='computeTable'?{status:'ok',data:{summary:'已计算'},file:{name:'output.xlsx',handle:'f'}}:op==='downloadArtifact'?{saved:true}:op==='previewEmail'?{subject:'合成复核',body:'仅内存，绝不发送',template:'compact',sources,source_status:{},previewId:'p',recipient:prefs.verified_email,simulation:false,delivery_available:true}:op==='sendReviewedEmail'?{status:'sent'}:null;if(value===null)throw Error(op);return {ok:true,value}}};",
  "const tick=()=>new Promise(r=>setTimeout(r,35));const ok=(v,m)=>{if(!v)throw Error(m)};const btn=s=>[...document.querySelectorAll('button')].find(b=>b.textContent.includes(s));",
  "async function test(){await initializeCampus();const attached=ref();const app=createApp({setup:()=>()=>h('div',[h(Tables,{conversation:'owner',ensureConversation:async()=>'owner',attached:attached.value,onAttached:x=>attached.value=x}),h(Mail)])});app.config.globalProperties.$t=x=>x;app.mount('#app');await tick();",
  "const input=document.querySelector('input[type=file]'),dt=new DataTransfer();dt.items.add(new File(['a,b\\n1,8'],'fixture.csv',{type:'text/csv'}));input.files=dt.files;input.dispatchEvent(new Event('change',{bubbles:true}));await tick();ok(btn('fixture.csv'),'uploaded file not visible');btn('fixture.csv').click();await tick();ok(document.querySelector('[role=dialog] table')?.textContent.includes('测试8'),'preview did not render');btn('运行分析').click();await tick();ok(document.querySelector('[role=dialog]').textContent.includes('已计算'),'computed result not visible');btn('保存结果').click();await tick();ok(calls.includes('downloadArtifact'),'no scoped save');document.querySelector('.dlg__scrim').click();await tick();",
  "document.querySelector('#campus-mail-preview').click();await tick();ok(!calls.includes('sendReviewedEmail'),'preview sent');document.querySelector('#campus-mail-request-confirm').click();await tick();ok(!calls.includes('sendReviewedEmail'),'starting review sent');document.querySelector('#campus-mail-confirm-back').click();await tick();ok(!calls.includes('sendReviewedEmail'),'cancel sent');document.querySelector('#campus-mail-request-confirm').click();await tick();document.querySelector('#campus-mail-confirm-send').click();await tick();ok(calls.filter(x=>x==='sendReviewedEmail').length===1,'explicit send missing');ok(document.body.textContent.includes('邮件服务已接收'),'receipt not visible');document.body.dataset.result='GUET_PASS'}test().catch(e=>document.body.dataset.result='GUET_FAIL_'+e)"
 ].join('\n');
 const opts={stdin:{contents:code,resolveDir:dir,sourcefile:'synthetic-render.js'},write:false,bundle:true,logLevel:'silent',
  nodePaths:[path.join(deps,'node_modules')],format:'iife',platform:'browser',define:{'process.env.NODE_ENV':'"production"','__VUE_OPTIONS_API__':'true','__VUE_PROD_DEVTOOLS__':'false','__VUE_PROD_HYDRATION_MISMATCH_DETAILS__':'false'},
  plugins:[{name:'fixture-vue',setup(build){
    build.onResolve({filter:/^@\//},(args)=>{let p=path.join(root,'frontend/src',args.path.slice(2));for(const ext of ['', '.ts','.vue'])if(fs.existsSync(p+ext))return {path:p+ext};return {errors:[{text:'unresolved local '+args.path}]};});
    build.onLoad({filter:/\.vue$/},args=>{const filename=args.path,raw=fs.readFileSync(filename,'utf8');
     const {descriptor,errors}=sfc.parse(raw,{filename});if(errors.length)throw errors[0];
     if(!descriptor.script&&!descriptor.scriptSetup){const x=sfc.compileTemplate({source:descriptor.template.content,id:'s',filename});return {contents:x.code+'\nexport default {render}',loader:'js',resolveDir:path.dirname(filename)}}
     const script=sfc.compileScript(descriptor,{id:'fixture',inlineTemplate:true,templateOptions:{compilerOptions:{}}});
     return {contents:script.content,loader:'ts',resolveDir:path.dirname(filename)};
    });
  }}]};
 const js=(await esbuild.build(opts)).outputFiles[0].text;
 const server=http.createServer((r,res)=>{if(r.url==='/test.js'){res.writeHead(200,{'Content-Type':'text/javascript'});res.end(js);}
 else{res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'});res.end('<!doctype html><html><body><div id="app"></div><script src="/test.js"></script></body></html>');}});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const profile=fs.mkdtempSync(path.join(os.tmpdir(),'guet-ui-'+randomUUID()+'-'));
 try{
  const edge=process.argv[3],url='http://127.0.0.1:'+server.address().port;
  const args=['--headless=new','--disable-gpu','--no-first-run','--disable-extensions','--disable-sync','--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--user-data-dir='+profile,'--dump-dom','--virtual-time-budget=8000',url];
  const child=spawn(edge,args,{stdio:['ignore','pipe','ignore'],windowsHide:true});let html='';
  child.stdout.setEncoding('utf8');child.stdout.on('data',v=>{html=(html+v).slice(-200000)});
  const t=setTimeout(()=>child.kill(),25000);try{await new Promise((ok,bad)=>{child.on('error',bad);child.on('close',ok)})}finally{clearTimeout(t);}
  const status=/data-result="([^"]+)"/.exec(html)?.[1];if(status!=='GUET_PASS')throw Error(status||'browser assertion did not finish');
  console.log('PASS actual Vue renderer with synthetic IPC: selected CSV -> preview -> compute -> explicit save; review/cancel did not send, final confirmation alone requested send. No school or mail server contacted.');
 }finally{
  await new Promise(r=>server.close(r));
  const resolved=fs.realpathSync(profile),tmp=fs.realpathSync(os.tmpdir());
  if(path.dirname(resolved)===tmp&&path.basename(resolved).startsWith('guet-ui-'))
    fs.rmSync(resolved,{recursive:true,force:true,maxRetries:4,retryDelay:250});
 }
}
run().catch(e=>{console.error(String(e));process.exitCode=1;});
