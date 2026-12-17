
"use strict";
// Exact Windows Electron entry, synthetic loopback only. Audit records route metadata, never bodies.
const assert=require("node:assert/strict");
const fs=require("node:fs");
const https=require("node:https");
const net=require("node:net");
const {createHash,randomBytes}=require("node:crypto");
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
  assert.deepEqual(output,{status:"ok",service:expected,mode:"synthetic-school",rag:false,school_auth:true,schedule:true,model:true,dashscope_live:true,model_live:true,model_provider:"dashscope"});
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
  const owned=fs.mkdtempSync(path.join(os.tmpdir(),"guet-092-live-fixture-"));
  const tmpReal=fs.realpathSync(os.tmpdir());
  assert.equal(path.dirname(fs.realpathSync(owned)).toLowerCase(),tmpReal.toLowerCase());
  const env={TEMP:owned,TMP:owned,NO_PROXY:"127.0.0.1"};
  const allowed=/^(SystemRoot|Windir|SystemDrive|ComSpec|Path|PathExt|UserProfile|LocalAppData|AppData|ProgramData|Username|HomeDrive|HomePath)$/i;
  for(const [key,value] of Object.entries(process.env))if(allowed.test(key))env[key]=value;
  try{
    const audit=[];let buffer="",ready,serviceError;
    service=spawn(python,["-I","-B",path.join(source,"scripts/runtime/campus_full_local.py"),"--pg-config",pg,"--synthetic-test","--dashscope-live-fixture","--audit",
      ...(process.env.GUET_FULL_TEST_DEPS?["--deps",process.env.GUET_FULL_TEST_DEPS]:[]),"--challenge-seconds",String(ttl),"--minutes","2","--parent-pid",String(process.pid)],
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
          if(event.kind==="request"){
            if(Object.keys(event).sort().join(",")!=="kind,method,path,status")serviceError=Error("Unexpected sensitive audit fields");
            audit.push(event);
          }
        }catch{serviceError=Error("Unexpected audit format");}
      }
    });
    await wait(()=>{if(serviceError||service.exitCode!==null)throw serviceError||Error("Synthetic service failed");return ready;},"isolated TLS fixture");
    await health(ready);
    const port=await freePort();
    application=spawn(exe,["--remote-debugging-address=127.0.0.1","--remote-debugging-port="+port],{
      cwd:path.dirname(exe),windowsHide:true,stdio:"ignore",
      env:{...env,GUET_CAMPUS_EXPECT_MODE:"synthetic-school",GUET_CAMPUS_QA_BACKGROUND:"1",GUET_CAMPUS_FULL_BACKEND:"1",GUET_CAMPUS_DASHSCOPE_LIVE:"1",
        GUET_CAMPUS_SERVICE_ORIGIN:ready.origin,NODE_EXTRA_CA_CERTS:ready.ca_cert},
    });
    const page=await wait(async()=>{
      if(application.exitCode!==null)fail("Packaged application exited before DevTools was ready");
      try{
        const all=await (await fetch("http://127.0.0.1:"+port+"/json/list",{signal:AbortSignal.timeout(250)})).json();
        return all.find(item=>item.type==="page"&&item.url.startsWith("guet://app/desktop.html"));
      }catch{return false;}
    },"actual 0.9.2 Windows application");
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
    const snap=async name=>{
      const {data}=await cdp("Page.captureScreenshot",{format:"png"});
      fs.writeFileSync(path.join(reports,name+".png"),Buffer.from(data,"base64"));
    };
    const calls=path=>audit.filter(x=>x.path===path).map(x=>x.status);
    const aud=(route,status)=>wait(()=>calls(route).includes(status),"audit "+route+" "+status);
    const nothingPrivate=()=>run(needles=>{
      const data=[document.cookie,...Object.values(localStorage),...Object.values(sessionStorage),document.body.textContent];
      return !needles.some(value=>data.some(row=>String(row).includes(value)));
    },[PW,OTP,"907142"]);
    await cdp("Network.enable");await cdp("Emulation.setFocusEmulationEnabled",{enabled:true});
    await has(sel.ready);await has(sel.guest);
    await body({audit,calls,run,has,missing,click,fill,snap,aud,nothingPrivate,cdp});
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
    if(actual&&path.dirname(actual).toLowerCase()===tmpReal.toLowerCase()&&/^guet-092-live-fixture-/.test(path.basename(actual)))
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
const overlay="dialog.campus-consent", yes="#campus-live-confirm";
const fixturePrefix="\u5408\u6210\u6a21\u578b\uff1a";
const nonce=randomBytes(5).toString("hex");
const first="First separate topic "+nonce, second="Second separate topic "+nonce;
const beginConsent=async(ui,text)=>{
  await ui.fill(question,text);await ui.click(send);await ui.has(overlay+"[open]");
  assert.equal(await ui.run(s=>document.querySelector(s)?.textContent,".campus-consent-question"),text.trim());
};
const anyAnswer=async(ui,text)=>ui.run((s,v)=>[...document.querySelectorAll(s)].some(x=>x.textContent.trim()===v),answer,text);
const idle=async ui=>wait(()=>ui.run(()=>!document.querySelector("form[aria-busy=true]")),"turn finished");
const count=ui=>ui.audit.filter(e=>e.path==="/api/chat"&&e.method==="POST").length;
const stableCount=async(ui,n)=>{await sleep(650);assert.equal(count(ui),n,"No implicit replay or unconfirmed POST");};
async function main(){
  assert.equal(process.platform,"win32");
  assert.match(path.basename(exe),/^GUET-Campus-[a-z0-9-]*092\.exe$/i);
  const info=JSON.parse(fs.readFileSync(path.join(path.dirname(exe),"resources/BUILD-INFO.json")));
  assert.equal(info.version,"0.9.2");
  assert.equal(info.development,false);
  assert.equal(info.rag,false);
  fs.mkdirSync(reports,{recursive:true});
  const checks={};
  try {
    await run(120,async ui=>{
      checks.guest401=true;
      assert.equal(await ui.run(s=>document.querySelector(s).disabled,question),true);
      await mfa(ui);await ui.click(sel.send);await ui.fill(sel.otp,OTP);await ui.click(sel.submit);await ui.has(sel.signed);
      assert.equal(await ui.nothingPrivate(),true);
      await beginConsent(ui,"  "+first+"  ");
      await ui.cdp("Input.dispatchKeyEvent",{type:"rawKeyDown",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
      await ui.cdp("Input.dispatchKeyEvent",{type:"keyUp",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
      await ui.missing(overlay+"[open]");
      assert.equal(await ui.run(s=>document.querySelector(s).value,question),"  "+first+"  ");
      await stableCount(ui,0);checks.cancelPreservedDraft=true;
      await ui.click(send);await ui.has(overlay+"[open]");
      await ui.run(s=>{document.querySelector(s).click();},yes);await stableCount(ui,0);
      await ui.click(yes);
      await wait(()=>anyAnswer(ui,fixturePrefix+first),"first native stream");
      await idle(ui);await stableCount(ui,1);checks.trustedNativeStream=true;
      await beginConsent(ui,second);
      await stableCount(ui,1);
      await ui.click(yes);await wait(()=>anyAnswer(ui,fixturePrefix+second),"second independent reply");
      await idle(ui);await stableCount(ui,2);checks.freshSecondConsent=true;
      await ui.cdp("Page.reload",{ignoreCache:true});await ui.has(sel.ready);await ui.has(sel.signed);
      const rows=await wait(()=>ui.run(()=>{
        const a=[...document.querySelectorAll("[data-campus-session]")];
        return a.length>=2?a.map(v=>v.getAttribute("data-campus-session")):null;
      }),"saved history list");
      let restored=false;
      for(const id of rows) {
        assert.match(id,/^[a-zA-Z0-9_-]+$/);
        await ui.click('[data-campus-session="'+id+'"]');
        for(let i=0;i<10;i++){if(await anyAnswer(ui,fixturePrefix+second)){restored=true;break;}await sleep(100);}
        if(restored)break;
      }
      assert.equal(restored,true);
      assert.equal(await anyAnswer(ui,fixturePrefix+first),true);
      checks.savedHistory=true;
      await ui.click("#campus-chat-new");
      const campus="\u67e5\u8be2\u660e\u5929\u4e0a\u5348\u7684\u7a7a\u6559\u5ba4";
      await beginConsent(ui,campus);await ui.click(yes);await ui.has(answer);await idle(ui);await stableCount(ui,3);
      assert.equal(await anyAnswer(ui,fixturePrefix+campus),false);checks.campusLocalRefusal=true;
      await ui.click("#campus-chat-new");
      const suspicious="API key: sk-fixture-not-a-real-key-099";
      await beginConsent(ui,suspicious);await ui.click(yes);await idle(ui);await stableCount(ui,4);
      assert.ok(ui.audit.some(e=>e.method==="POST"&&e.path==="/api/chat"&&e.status===422));
      assert.equal(await anyAnswer(ui,fixturePrefix+suspicious),false);checks.secretRejected=true;
      const failed="Synthetic provider failure";
      await ui.click("#campus-chat-new");
      await beginConsent(ui,failed);await ui.click(yes);await idle(ui);await stableCount(ui,5);
      assert.equal(await anyAnswer(ui,fixturePrefix+failed),false);checks.noRetryOnFailure=true;
      await ui.click("#campus-chat-new");
      const stopped="Synthetic cancellation probe";
      await beginConsent(ui,stopped);await ui.click(yes);await wait(()=>anyAnswer(ui,fixturePrefix),"initial partial frame");
      await ui.click(".campus-chat-composer-actions button:not(#campus-chat-send)");
      await idle(ui);await stableCount(ui,6);
      assert.equal(await anyAnswer(ui,fixturePrefix+stopped),false);
      checks.noRetryAfterStop=true;
      await ui.click(sel.login);await ui.has(sel.guest);await stableCount(ui,6);
      assert.equal(ui.audit.some(e=>e.path==="/api/campus/chat"),false);
      checks.legacyChatUnused=true;
    });
    checks.rendererHttpZero=true;
  }finally{
    const receipt={version:info.version,commit:info.commit,
      sha256:createHash("sha256").update(fs.readFileSync(exe)).digest("hex"),checks};
    fs.writeFileSync(path.join(reports,"dashscope-live-fixture-windows.json"),JSON.stringify(receipt,null,2)+"\n");
    console.log(JSON.stringify(receipt));
  }
}
main().catch(e=>{console.error(e.message);process.exitCode=1;});
