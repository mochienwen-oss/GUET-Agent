'use strict';
// Actual ASGI synthetic output -> unmodified native client -> actual Vue source dialog.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),http=require('node:http');
const {spawn,spawnSync}=require('node:child_process'),{createRequire}=require('node:module');
const {createCampusClient}=require('../../desktop/src/campus-client.cjs');
const root=path.resolve(__dirname,'../..'),deps=path.resolve(process.argv[2]),chrome=process.argv[3],python=process.argv[4];
const req=createRequire(path.join(deps,'package.json')),esbuild=req('esbuild'),sfc=req('@vue/compiler-sfc');
const dir=path.join(root,'frontend/src/features/campus-desktop');
async function run(){
 const fixture=spawnSync(python,['-X','utf8','-B',path.join(__dirname,'verify_native_highlight_http.py'),'--fixture'],
   {cwd:root,encoding:'utf8',windowsHide:true,timeout:30000});
 assert.equal(fixture.status,0,fixture.stderr);
 const actual=JSON.parse(fixture.stdout.trim().split(/\r?\n/).at(-1));
 const origin='https://127.0.0.1:15110',health={mode:'real-school',model:false,rag:true,schedule:true,
   school_auth:true,service:'guet-full-desktop-v1',status:'ok'};
 const frames=[{delta:actual.text},{result:actual}].map(f=>'data: '+JSON.stringify(f)+'\n\n').join('')+'data: [DONE]\n\n';
 function client(){
  return createCampusClient({fullBackend:true,localRegulations:true,dashscopeProbe:false,dashscopeLive:false,
   directSend:false,serviceOrigin:origin,expectedMode:'real-school',fetchImpl:async url=>{
    if(url.endsWith('/health'))return Response.json(health);
    if(url.endsWith('/stream'))return new Response(frames,{headers:{'Content-Type':'text/event-stream; charset=utf-8'}});
    return Response.json(actual);
   }});
 }
 let c=client(),projected;
 try{projected=await c.guestChat({message:'合成查询'});assert.deepEqual(projected,actual)}finally{c.dispose()}
 c=client();
 try{const received=await c.guestChatStream({message:'合成查询',streamId:'8544999d-28c3-4c6f-b8fd-2ff4d41dea82'},()=>{});
  assert.deepEqual(received.result,actual)}finally{c.dispose()}
 assert.equal(projected.regulation_cards[0].highlights.length,1);
 assert.equal(projected.regulation_cards[1].highlights.length,0);
 const code=[
  "import {createApp,h,nextTick} from 'vue';import Card from './CampusSources.vue';",
  "const data="+JSON.stringify(projected.regulation_cards)+";const ok=(v,m)=>{if(!v)throw Error(m)};",
  "async function test(){createApp({render:()=>h(Card,{cards:data})}).mount('#app');await nextTick();",
  "const button=document.querySelector('[data-campus-source]');ok(button&&!button.disabled,'missing source button');ok(!document.querySelector('[data-campus-source-dialog]'),'dialog prematurely rendered');",
  "button.click();await nextTick();await nextTick();const dialog=document.querySelector('[data-campus-source-dialog]');ok(dialog?.open,'click did not open actual source dialog');",
  "const first=dialog.querySelector('[data-source-section=first]'),second=dialog.querySelector('[data-source-section=second]');ok(first&&second,'lost source identity');",
  "ok(first.querySelectorAll('mark').length===data[0].highlights.length,'highlight count changed');ok(first.querySelector('mark').textContent===data[0].highlights[0].text,'Unicode original altered');ok(first.querySelector('.regulation-card-text').textContent===data[0].text,'source text changed');",
  "ok(second.querySelectorAll('mark').length===0,'irrelevant source highlighted');ok(second.querySelector('.regulation-card-text').textContent===data[1].text,'second source changed');",
  "dialog.querySelector('[data-campus-source-close]').click();await new Promise(r=>setTimeout(r,50));ok(!document.querySelector('[data-campus-source-dialog]'),'source close failed');ok(button.getAttribute('aria-expanded')==='false','aria state wrong');document.body.dataset.result='GUET_PASS';}test().catch(e=>document.body.dataset.result='GUET_FAIL_'+e)"
 ].join('\n');
 const compiled=await esbuild.build({stdin:{contents:code,resolveDir:dir,sourcefile:'source-highlight-fixture.js'},write:false,bundle:true,logLevel:'silent',
  nodePaths:[path.join(deps,'node_modules')],format:'iife',platform:'browser',define:{'process.env.NODE_ENV':'"production"','__VUE_OPTIONS_API__':'true','__VUE_PROD_DEVTOOLS__':'false','__VUE_PROD_HYDRATION_MISMATCH_DETAILS__':'false'},
  plugins:[{name:'fixture-vue',setup(build){
    build.onLoad({filter:/\.vue$/},args=>{const filename=args.path,raw=fs.readFileSync(filename,'utf8');
      const {descriptor,errors}=sfc.parse(raw,{filename});if(errors.length)throw errors[0];
      const script=sfc.compileScript(descriptor,{id:'fixture',inlineTemplate:true,templateOptions:{compilerOptions:{}}});
      // Use existing component CSS as authored; no visual code in product is changed.
      const css=descriptor.styles.map(s=>s.content).join('\n');
      return {contents:script.content+"\n{const style=document.createElement('style');style.textContent="+JSON.stringify(css)+";document.head.appendChild(style)}",loader:'ts',resolveDir:path.dirname(filename)};
    });
  }}]});
 const server=http.createServer((r,res)=>{if(r.url==='/test.js'){res.writeHead(200,{'Content-Type':'text/javascript'});res.end(compiled.outputFiles[0].text);}
   else{res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'});res.end('<!doctype html><html><body><div id="app"></div><script src="/test.js"></script></body></html>');}});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const temp=fs.realpathSync(os.tmpdir()),profile=fs.mkdtempSync(path.join(temp,'guet-highlight-'));
 try{
   const args=['--headless=new','--disable-gpu','--no-first-run','--disable-extensions','--disable-sync','--disable-background-networking',
     '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--user-data-dir='+profile,'--dump-dom','--virtual-time-budget=5000','http://127.0.0.1:'+server.address().port];
   const child=spawn(chrome,args,{stdio:['ignore','pipe','ignore'],windowsHide:true});let html='';
   child.stdout.setEncoding('utf8');child.stdout.on('data',v=>{html=(html+v).slice(-200000)});
   const timer=setTimeout(()=>child.kill(),25000);
   try{await new Promise((ok,bad)=>{child.on('error',bad);child.on('close',ok)})}finally{clearTimeout(timer)}
   assert.equal(/data-result="([^"]+)"/.exec(html)?.[1],'GUET_PASS');
   console.log('PASS: actual synthetic backend guest result accepted by native desktop JSON and SSE; unchanged Vue source dialog opens, displays exact Unicode mark and full original, leaves unrelated card unmarked, closes.');
 }finally{
   await new Promise(r=>server.close(r));
   const resolved=fs.realpathSync(profile);
   if(path.dirname(resolved)===temp&&path.basename(resolved).startsWith('guet-highlight-'))fs.rmSync(resolved,{recursive:true,force:true,maxRetries:3});
 }
}
run().catch(e=>{console.error(e);process.exitCode=1});
