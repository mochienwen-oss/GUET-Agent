
"use strict";
// One approved DashScope probe through the exact Windows Electron entry and isolated PostgreSQL.
// Never log credentials, model output, user content, or upstream error bodies.
const assert=require("node:assert/strict");
const fs=require("node:fs");
const https=require("node:https");
const net=require("node:net");
const {createHash}=require("node:crypto");
const os=require("node:os");
const path=require("node:path");
const {spawn}=require("node:child_process");
const {once}=require("node:events");
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const USER="fixture-mfa",PW="fixture-password",OTP="271828",CAPTCHA="3141";
const expected="guet-full-desktop-v1";
const [exeArg,pythonArg,pgArg,reportsArg]=process.argv.slice(2);
const exe=fs.realpathSync(exeArg), python=fs.realpathSync(pythonArg);
const source=path.resolve(__dirname,"../..");
const reports=path.resolve(reportsArg), pg=fs.realpathSync(pgArg);
const sel={
  ready:"#campus-content[data-startup-ready=true]", guest:"#campus-chat-scope[data-access=guest]",
  signed:"#campus-chat-account[data-account-action=logout]", login:"#campus-chat-account",
  user:"#desktop-login-username", next:"#desktop-login-continue", password:"#desktop-login-password",
  captcha:"#desktop-login-captcha", submit:"#desktop-login-submit", otp:"#desktop-login-code",
  send:"#desktop-login-resend", info:"#desktop-login-verify-note", error:"#desktop-login-error",
  back:"#desktop-login-back", home:"#desktop-login-guest", bell:"#campus-notification-bell",
};
function fail(message){throw Error(message);}
async function wait(fn,label,ms=11000){
  const end=Date.now()+ms;
  while(Date.now()<end){const x=await fn();if(x)return x;await sleep(45);}
  fail("Timed out: "+label);
}
async function freePort(){
  const server=net.createServer().listen(0,"127.0.0.1");
  await once(server,"listening");const port=server.address().port;await new Promise(r=>server.close(r));return port;
}
async function stop(proc){
  if(proc?.exitCode!==null||proc?.signalCode!==null)return;
  try{proc.kill();await Promise.race([once(proc,"exit"),sleep(3000)]);}catch{}
}
async function health(ready){
  assert.equal(ready.mode,"synthetic-school");
  assert.match(ready.origin,/^https:\/\/127\.0\.0\.1:[1-9]\d{3,4}$/);
  const output=await new Promise((resolve,reject)=>{
    const request=https.get(ready.origin+"/api/desktop/health",{ca:fs.readFileSync(ready.ca_cert),rejectUnauthorized:true,timeout:3000},res=>{
      const chunks=[];res.on("data",c=>chunks.push(c));res.on("end",()=>{try{resolve(JSON.parse(Buffer.concat(chunks)));}catch(e){reject(e);}});
    });request.on("error",reject);request.on("timeout",()=>request.destroy(Error("TLS health timed out")));
  });
  assert.deepEqual(output,{status:"ok",service:expected,mode:"synthetic-school",rag:false,school_auth:true,schedule:true,model:true,dashscope_probe:true});
  const unauth=await new Promise((resolve,reject)=>{
    const request=https.get(ready.origin+"/api/conversations",{ca:fs.readFileSync(ready.ca_cert),rejectUnauthorized:true,timeout:3000},res=>{
      res.resume();res.on("end",()=>resolve(res.statusCode));
    });
    request.on("error",reject);request.on("timeout",()=>request.destroy(Error("TLS auth probe timed out")));
  });
  assert.equal(unauth,401);

}
async function run(ttl,body){
  let application,service,ws;
  const owned=fs.mkdtempSync(path.join(os.tmpdir(),"guet-091-dashscope-"));
  const tmpReal=fs.realpathSync(os.tmpdir());
  assert.equal(path.dirname(fs.realpathSync(owned)).toLowerCase(),tmpReal.toLowerCase());
  const env={TEMP:owned,TMP:owned,NO_PROXY:"127.0.0.1"};
  const inherited=new Set(["SYSTEMROOT","WINDIR","SYSTEMDRIVE","COMSPEC","PATH","PATHEXT","USERPROFILE",
    "LOCALAPPDATA","APPDATA","PROGRAMDATA","USERNAME","HOMEDRIVE","HOMEPATH"]);
  for(const [name,value] of Object.entries(process.env))if(inherited.has(name.toUpperCase()))env[name]=value;
  try{
    let buffer="",ready,serviceError;
    const audit=receipt.routes;
    service=spawn(python,["-I","-B",path.join(source,"scripts/runtime/campus_full_local.py"),"--pg-config",pg,"--synthetic-test","--dashscope-probe","--dashscope-key-file","D:\\guet-agent\\.env","--audit",
      ...(process.env.GUET_FULL_TEST_DEPS?["--deps",process.env.GUET_FULL_TEST_DEPS]:[]),"--challenge-seconds",String(ttl),"--minutes","3","--parent-pid",String(process.pid)],
    {cwd:source,env,windowsHide:true,stdio:["ignore","pipe","ignore"]});
    service.on("error",e=>{serviceError=e;});
    service.stdout.setEncoding("utf8");
    service.stdout.on("data",chunk=>{
      buffer+=chunk;let n;
      while((n=buffer.indexOf("\n"))>=0){
        const line=buffer.slice(0,n).trim();buffer=buffer.slice(n+1);
        try{
          const event=JSON.parse(line);
          if(event.kind==="ready")ready=event;
          if(event.kind==="dashscope_probe"){
            const model=event.returned_model ?? event.requested_model;
            const upstream=event.status ?? event.http_status ?? event.status_code;
            const rawUsage=event.usage;
            const usage={};
            for(const key of ["prompt_tokens","completion_tokens","input_tokens","output_tokens","total_tokens"]) {
              if(Number.isSafeInteger(rawUsage?.[key])&&rawUsage[key]>=0)usage[key]=rawUsage[key];
            }
            receipt.provider.push({
              model:typeof model==="string"&&/^[a-zA-Z0-9._-]{1,120}$/.test(model)?model:null,
              status:Number.isInteger(upstream)&&upstream>=100&&upstream<=599?upstream:null,
              networkError:event.outcome==="transport_error"||event.network_error===true,
              outcome:["ok","http_error","transport_error","protocol_error","cancelled"].includes(event.outcome)?event.outcome:null,
              tlsFailureBeforeHTTP:event.transport_stage==="tls_before_http",
              chunks:Number.isSafeInteger(event.chunks)&&event.chunks>=0?event.chunks:null,
              usage
            });
          }
          if(event.kind==="request"){
            if(Object.keys(event).sort().join(",")!=="kind,method,path,status")serviceError=Error("Unexpected sensitive audit fields");
            audit.push(event);
          }
        }catch{serviceError=Error("Unexpected audit format");}
      }
    });
    await wait(()=>{if(serviceError||service.exitCode!==null)throw serviceError||Error("Synthetic service failed");return ready;},"isolated TLS fixture");
    await health(ready);
    receipt.checks.tlsAndGuest401=true; receipt.stage="native-start";
    const port=await freePort();
    application=spawn(exe,["--remote-debugging-address=127.0.0.1","--remote-debugging-port="+port],{
      cwd:path.dirname(exe),windowsHide:true,stdio:"ignore",
      env:{...env,GUET_CAMPUS_EXPECT_MODE:"synthetic-school",GUET_CAMPUS_QA_BACKGROUND:"1",GUET_CAMPUS_FULL_BACKEND:"1",
        GUET_CAMPUS_DASHSCOPE_PROBE:"1",GUET_CAMPUS_SERVICE_ORIGIN:ready.origin,NODE_EXTRA_CA_CERTS:ready.ca_cert},
    });
    const page=await wait(async()=>{
      if(application.exitCode!==null)fail("Packaged application exited before DevTools was ready");
      try{
        const all=await (await fetch("http://127.0.0.1:"+port+"/json/list",{signal:AbortSignal.timeout(250)})).json();
        return all.find(item=>item.type==="page"&&item.url.startsWith("guet://app/desktop.html"));
      }catch{return false;}
    },"actual 0.9.1 Windows application");
    const debug=new URL(page.webSocketDebuggerUrl);
    assert.equal(debug.hostname,"127.0.0.1");assert.equal(debug.port,String(port));
    ws=new WebSocket(debug);
    await new Promise((r,j)=>{ws.addEventListener("open",r,{once:true});ws.addEventListener("error",j,{once:true});});
    const sent=new Map();let seq=0,http=0;
    ws.addEventListener("message",e=>{
      const m=JSON.parse(e.data);
      if(m.method==="Network.requestWillBeSent"&&m.params.request.url.startsWith("http"))http++;
      const slot=sent.get(m.id);
      if(slot){sent.delete(m.id);clearTimeout(slot.timer);if(m.error)slot.reject(Error("CDP "+slot.method));else slot.resolve(m.result);}
    });
    const cdp=(method,params={})=>new Promise((resolve,reject)=>{
      const id=++seq,timer=setTimeout(()=>{sent.delete(id);reject(Error("CDP timeout: "+method));},5500);
      sent.set(id,{resolve,reject,timer,method});ws.send(JSON.stringify({method,id,params}));
    });
    const run=async(fn,...args)=>{
      const r=await cdp("Runtime.evaluate",{expression:"("+fn.toString()+")(..."+JSON.stringify(args)+")",returnByValue:true,awaitPromise:true,userGesture:false});
      if(r.exceptionDetails)fail("Unexpected packaged renderer exception");
      return r.result.value;
    };
    const seen=s=>run(x=>!!document.querySelector(x)?.getClientRects().length,s);
    const has=s=>wait(()=>seen(s),s);
    const missing=s=>wait(async()=>!(await seen(s)),s+" hidden");
    const click=async s=>{
      await has(s);
      const {x,y}=await wait(()=>run(x=>{
        const el=document.querySelector(x);if(!el||el.disabled)return null;
        el.scrollIntoView({block:"nearest"});
        const box=el.getBoundingClientRect();
        const left=box.left+box.width/2,top=box.top+box.height/2;
        return el.contains(document.elementFromPoint(left,top))?{x:left,y:top}:null;
      },s),s+" enabled");
      for(const [type,button] of [["mouseMoved","none"],["mousePressed","left"],["mouseReleased","left"]]){
        await cdp("Input.dispatchMouseEvent",{type,x,y,button,clickCount:button==="left"?1:0});
      }
    };
    const fill=async(s,v)=>{
      await click(s);assert.equal(await run(x=>document.activeElement===document.querySelector(x),s),true);
      await cdp("Input.insertText",{text:v});
      assert.equal(await run((x,n)=>document.querySelector(x)?.value.length===n,s,v.length),true);
    };
    const nothingPrivate=()=>run(needles=>{
      const data=[document.cookie,...Object.values(localStorage),...Object.values(sessionStorage),document.body.textContent];
      return !needles.some(value=>data.some(row=>String(row).includes(value)));
    },[PW,OTP,"907142"]);
    await cdp("Network.enable");await cdp("Emulation.setFocusEmulationEnabled",{enabled:true});
    await has(sel.ready);await has(sel.guest);
    try {await body({run,has,missing,click,fill,nothingPrivate,cdp});}
    finally {receipt.rendererHttp=http;}
    assert.equal(http,0,"Renderer initiated HTTP rather than using private native IPC");
    if(serviceError)throw serviceError;
    ws.close();ws=undefined;
    await stop(application);
    return;
  }finally{
    if(ws)ws.close();
    await stop(application);
    await stop(service);
    const actual=fs.existsSync(owned)?fs.realpathSync(owned):null;
    if(actual&&path.dirname(actual).toLowerCase()===tmpReal.toLowerCase()&&/^guet-091-dashscope-/.test(path.basename(actual)))
      fs.rmSync(actual,{recursive:true,force:true,maxRetries:3,retryDelay:150});
  }
}

const auth="/api/auth/school/";
async function begin(ui,user=USER){
  await ui.click(sel.login);await ui.fill(sel.user,user);await ui.click(sel.next);await ui.has(sel.password);
}
async function mfa(ui){
  await begin(ui);await ui.fill(sel.password,PW);await ui.fill(sel.captcha,CAPTCHA);
  await ui.click(sel.submit);await ui.has(sel.otp);await ui.missing(sel.password);
  assert.equal(await ui.run(()=>!document.querySelector("#desktop-campus-login input[type=password]")),true);
}



const question="#campus-chat-question", send="#campus-chat-send", answer=".campus-chat-answer";
const exactQuestion="\u8bf7\u53ea\u56de\u7b54\uff1a\u8fde\u63a5\u6210\u529f";
const wanted="\u8fde\u63a5\u6210\u529f";
const receipt={stage:"preflight",outcome:"not_completed",checks:{},provider:[],routes:[]};

async function main(){
  assert.equal(process.platform,"win32");
  assert.match(path.basename(exe),/^GUET-Campus-[a-z0-9-]*091\.exe$/i);
  const info=JSON.parse(fs.readFileSync(path.join(path.dirname(exe),"resources/BUILD-INFO.json")));
  assert.equal(info.version,"0.9.1");
  assert.equal(info.rag,false);
  assert.equal(info.development,false);
  receipt.build={version:info.version,variant:info.variant,commit:info.commit,
    sha256:createHash("sha256").update(fs.readFileSync(exe)).digest("hex")};
  await run(120,async ui=>{
    receipt.stage="fixture-login";
    assert.equal(await ui.run(s=>document.querySelector(s).disabled,question),true);
    await mfa(ui);
    await ui.click(sel.send);
    await ui.fill(sel.otp,OTP);
    await ui.click(sel.submit);
    await ui.has(sel.signed);
    await wait(()=>ui.run(s=>!document.querySelector(s)?.disabled,question),"authenticated composer");
    assert.equal(await ui.nothingPrivate(),true);
    assert.equal(await ui.run(()=>document.querySelectorAll(".campus-chat-turn").length),0);
    receipt.checks.fixtureMfa=true;
    receipt.stage="one-shot-submit";
    await ui.fill(question,exactQuestion);
    await ui.click(send); // Only this click dispatches the sole approved model prompt.
    receipt.checks.submittedOnce=true;
    await wait(()=>receipt.provider.length>0,"redacted provider receipt",50000);
    assert.equal(receipt.provider.length,1,"More than one upstream attempt");
    if(receipt.provider[0].status!==200||receipt.provider[0].outcome!=="ok"||receipt.provider[0].networkError) {
      receipt.stage="provider";
      fail("Provider did not return HTTP 200");
    }
    receipt.stage="stream-ui";
    const hasReply=()=>ui.run((s,v)=>[...document.querySelectorAll(s)].some(x=>x.textContent.trim()===v),answer,wanted);
    await wait(hasReply,"exact answer visible",25000);
    await wait(()=>ui.run(()=>!document.querySelector("form[aria-busy=true]")),"turn finished",25000);
    const chatPosts=receipt.routes.filter(e=>e.method==="POST"&&e.path==="/api/chat");
    assert.equal(chatPosts.length,1);
    assert.equal(chatPosts[0].status,200);
    assert.equal(receipt.routes.some(e=>e.path==="/api/campus/chat"),false);
    receipt.checks.nativeChatSawExactAnswer=true;
    receipt.stage="postgres-reload";
    await ui.cdp("Page.reload",{ignoreCache:true});
    await ui.has(sel.ready);
    await ui.has(sel.signed);
    const rows=await wait(()=>ui.run(()=>[...document.querySelectorAll("[data-campus-session]")]
      .map(x=>x.getAttribute("data-campus-session")).filter(Boolean).length>=2?
        [...document.querySelectorAll("[data-campus-session]")].map(x=>x.getAttribute("data-campus-session")):null),
      "saved conversation list");
    let restored=false;
    for(const id of rows.slice(0,8)){
      assert.match(id,/^[a-zA-Z0-9_-]+$/);
      await ui.click('[data-campus-session="'+id+'"]');
      for(let i=0;i<10;i++){restored=await hasReply();if(restored)break;await sleep(100);}
      if(restored)break;
    }
    assert.equal(restored,true,"Exact answer absent after reload");
    assert.equal(receipt.routes.filter(e=>e.method==="POST"&&e.path==="/api/chat").length,1);
    assert.equal(receipt.provider.length,1);
    assert.ok(receipt.routes.some(e=>e.method==="GET"&&/^\/api\/conversations\/\d+\/messages$/.test(e.path)));
    receipt.checks.pgHistoryReload=true;
  });
  receipt.stage="complete";
  receipt.outcome="passed";
}
(async()=>{
  fs.mkdirSync(reports,{recursive:true});
  const receiptPath=path.join(reports,"dashscope-windows.json");
  // Reserve before starting any runtime. A repeated invocation cannot silently submit again.
  fs.writeFileSync(receiptPath,JSON.stringify({outcome:"reserved_not_completed"})+"\n",{flag:"wx"});
  try {await main();}
  catch {
    // Do not print exception values: an upstream/runtime error can contain private configuration.
    const probe=receipt.provider[0];
    receipt.outcome=receipt.provider.length>1?"multiple_upstream_attempts":
      receipt.rendererHttp>0?"unexpected_renderer_http":
      probe?.networkError?"provider_network_error":
      probe?.status&&probe.status!==200?"provider_http_error":
      probe?.status===200?"provider_http_200_downstream_failure":"probe_not_confirmed";
    process.exitCode=1;
  } finally {
    const routes=receipt.routes;
    receipt.loopback={chatPosts:routes.filter(e=>e.path==="/api/chat"&&e.method==="POST").map(e=>e.status),
      historyReads:routes.filter(e=>e.method==="GET"&&/^\/api\/conversations\/\d+\/messages$/.test(e.path)).length,
      legacyChatRequests:routes.filter(e=>e.path==="/api/campus/chat").length};
    delete receipt.routes;
    fs.writeFileSync(receiptPath,JSON.stringify(receipt,null,2)+"\n");
    console.log(JSON.stringify(receipt));
  }
})().catch(()=>{console.error("Could not write isolated DashScope test receipt.");process.exitCode=1;});
