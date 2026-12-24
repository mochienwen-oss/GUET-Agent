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
  "import {createApp,h,nextTick} from 'vue';import Reply from './CampusRankedReply.vue';",
  "const one={title:'合成制度',heading_path:['甲条'],text:'😀原文两处互异。',highlights:[{start:1,end:3,text:'原文'}],doc_id:'dc',version_id:'first',section_id:'a',rank_group:'primary'};",
  "const two={...one,version_id:'second',section_id:'b',rank_group:'related'};",
  "createApp({render:()=>h(Reply,{cards:[one,two],interpretation:'合成测试'})}).mount('#app');",
  "async function check(){for(const [kind,x,i] of [['primary',one,1],['related',two,2]]){",
  "document.querySelector('[data-campus-source='+kind+']').click();await nextTick();await nextTick();",
  "const dlg=document.querySelector('dialog[open]'),card=dlg?.querySelector('[data-source-section]');",
  "if(!card||card.dataset.sourceSection!==x.section_id||card.dataset.sourceVersion!==x.version_id||!card.textContent.includes('收录版本 '+i+'/2（先后未核实）')||card.querySelector('mark')?.textContent!=='原文')throw Error('bad '+kind);",
  "dlg.querySelector('[data-campus-source-close]').click();await new Promise(r=>setTimeout(r,50));await nextTick();",
  "if(document.querySelector('dialog[open]'))throw Error('not closed');}",
  "document.body.setAttribute('data-result','GUET_PASS');}",
  "check().catch(e=>document.body.setAttribute('data-result','GUET_FAIL_'+String(e)));"
 ].join('\n');
 const opts={stdin:{contents:code,resolveDir:dir,sourcefile:'synthetic-render.js'},write:false,bundle:true,logLevel:'silent',
  nodePaths:[path.join(deps,'node_modules')],format:'iife',platform:'browser',define:{'process.env.NODE_ENV':'"production"','__VUE_OPTIONS_API__':'true','__VUE_PROD_DEVTOOLS__':'false','__VUE_PROD_HYDRATION_MISMATCH_DETAILS__':'false'},
  plugins:[{name:'fixture-vue',setup(build){
    build.onLoad({filter:/\.vue$/},args=>{const filename=args.path,raw=fs.readFileSync(filename,'utf8');
     const {descriptor,errors}=sfc.parse(raw,{filename});if(errors.length)throw errors[0];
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
  console.log('PASS actual Vue desktop renderer: two source buttons opened/closed native dialogs; both versions distinct; originals and astral Unicode highlights preserved.');
 }finally{
  await new Promise(r=>server.close(r));
  const resolved=fs.realpathSync(profile),tmp=fs.realpathSync(os.tmpdir());
  if(path.dirname(resolved)===tmp&&path.basename(resolved).startsWith('guet-ui-'))
    fs.rmSync(resolved,{recursive:true,force:true,maxRetries:4,retryDelay:250});
 }
}
run().catch(e=>{console.error(String(e));process.exitCode=1;});
