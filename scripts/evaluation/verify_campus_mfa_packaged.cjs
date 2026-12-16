
"use strict";
// Exact Windows Electron entry, synthetic loopback only. Audit records route metadata, never bodies.
const assert=require("node:assert/strict");
const fs=require("node:fs");
const https=require("node:https");
const net=require("node:net");
const os=require("node:os");
const path=require("node:path");
const {spawn}=require("node:child_process");
const {once}=require("node:events");
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const USER="fixture-mfa",PW="fixture-password",OTP="271828",CAPTCHA="3141";
const expected="guet-campus-mfa-086-preview";
const [exeArg,pythonArg,reportsArg]=process.argv.slice(2);
const exe=fs.realpathSync(exeArg), python=fs.realpathSync(pythonArg);
const source=path.resolve(__dirname,"../..");
const reports=path.resolve(reportsArg);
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
    const request=https.get(ready.origin+"/api/health",{ca:fs.readFileSync(ready.ca_cert),rejectUnauthorized:true,timeout:3000},res=>{
      const chunks=[];res.on("data",c=>chunks.push(c));res.on("end",()=>{try{resolve(JSON.parse(Buffer.concat(chunks)));}catch(e){reject(e);}});
    });request.on("error",reject);request.on("timeout",()=>request.destroy(Error("TLS health timed out")));
  });
  assert.deepEqual(output,{status:"ok",service:expected,mode:"synthetic-school",rag:false,school_auth:true,schedule:true});
}
function scanProfile(directory){
  const profiles=fs.readdirSync(directory,{withFileTypes:true}).filter(v=>v.isDirectory()&&v.name.startsWith("guet-breath-0811-qa-"));
  assert.equal(profiles.length,1,"Refusing to inspect any directory other than this isolated Electron test profile");
  const values=[PW,OTP,"907142"].flatMap(x=>[Buffer.from(x),Buffer.from(x,"utf16le")]); // Only known fake test input.
  let checked=0;
  function walk(dir){
    for(const entry of fs.readdirSync(dir,{withFileTypes:true})){
      const file=path.join(dir,entry.name);
      if(entry.isDirectory())walk(file);
      if(!entry.isFile())continue;
      const bytes=fs.readFileSync(file);
      if(values.some(v=>bytes.includes(v)))fail("One of the synthetic secrets was found in the disposable Chromium profile");
      checked++;
    }
  }
  walk(path.join(directory,profiles[0].name));return checked;
}
async function run(ttl,body){
  let application,service,ws;
  const owned=fs.mkdtempSync(path.join(os.tmpdir(),"guet-086-packaged-"));
  const tmpReal=fs.realpathSync(os.tmpdir());
  assert.equal(path.dirname(fs.realpathSync(owned)).toLowerCase(),tmpReal.toLowerCase());
  const env={...process.env,TEMP:owned,TMP:owned,NO_PROXY:"127.0.0.1"};
  for(const name of Object.keys(env))if(/^(guet_campus_|node_options$|node_extra_ca_certs$|node_tls_reject_unauthorized$|electron_|https?_proxy$|all_proxy$)/i.test(name))delete env[name];
  try{
    const audit=[];let buffer="",ready,serviceError;
    service=spawn(python,["-I","-B",path.join(source,"scripts/runtime/campus_real_local.py"),"--synthetic-test",
      "--audit","--challenge-seconds",String(ttl),"--minutes","2","--parent-pid",String(process.pid)],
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
      env:{...env,GUET_CAMPUS_EXPECT_MODE:"synthetic-school",GUET_CAMPUS_QA_BACKGROUND:"1",
        GUET_CAMPUS_SERVICE_ORIGIN:ready.origin,NODE_EXTRA_CA_CERTS:ready.ca_cert},
    });
    const page=await wait(async()=>{
      if(application.exitCode!==null)fail("Packaged application exited before DevTools was ready");
      try{
        const all=await (await fetch("http://127.0.0.1:"+port+"/json/list",{signal:AbortSignal.timeout(250)})).json();
        return all.find(item=>item.type==="page"&&item.url.startsWith("guet://app/desktop.html"));
      }catch{return false;}
    },"actual 0.8.11 Windows application");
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
    return scanProfile(owned);
  }finally{
    if(ws)ws.close();
    await stop(application);
    await stop(service);
    const actual=fs.existsSync(owned)?fs.realpathSync(owned):null;
    if(actual&&path.dirname(actual).toLowerCase()===tmpReal.toLowerCase()&&/^guet-086-packaged-/.test(path.basename(actual)))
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

async function main(){
  assert.equal(process.platform,"win32");
  assert.equal(path.basename(exe).toLowerCase(),"guet-campus-breath-0811.exe");
  const info=JSON.parse(fs.readFileSync(path.join(path.dirname(exe),"resources/BUILD-INFO.json")));
  assert.equal(info.version,"0.8.11");assert.equal(info.variant,"campus-breath-0811-preview");
  assert.equal(info.development,false);assert.equal(info.rag,false);
  fs.mkdirSync(reports,{recursive:true});
  const largest=await run(120,async ui=>{
    // On a fresh page, before any trusted pointer signal, outbound code sending is denied.
    const rejected=await ui.run(async()=>{
      const active=navigator.userActivation.isActive;
      const reply=await window.guetCampus.request("requestCode",{});
      return {active,code:reply.error.code};
    });
    assert.deepEqual(rejected,{active:false,code:"user_activation_required"});
    await mfa(ui);assert.deepEqual(ui.calls(auth+"login"),[200]);
    assert.deepEqual(ui.calls(auth+"reauth-code"),[]);
    assert.equal(await ui.nothingPrivate(),true);
    await ui.snap("MFA-code-only");
    assert.deepEqual(ui.calls(auth+"reauth-code"),[]);
    await ui.click(sel.send);await ui.aud(auth+"reauth-code",200);
    await ui.missing(sel.password);
    await ui.fill(sel.otp,"907142");await ui.click(sel.submit);await ui.has(sel.error);await ui.aud(auth+"continue",422);
    assert.equal(await ui.run(x=>document.querySelector(x).value.length,sel.otp),0);
    await ui.missing(sel.password);assert.equal(await ui.nothingPrivate(),true);
    await ui.snap("MFA-wrong-code-stays");
    await ui.fill(sel.otp,OTP);await ui.click(sel.submit);await ui.has(sel.signed);
    assert.deepEqual(ui.calls(auth+"login"),[200]);assert.deepEqual(ui.calls(auth+"reauth-code"),[200]);
    assert.deepEqual(ui.calls(auth+"continue"),[422,200]);assert.equal(await ui.nothingPrivate(),true);
    await ui.click("#campus-nav-schedule");await ui.has("#campus-schedule-sync");
    await ui.click("#campus-schedule-sync");await ui.has("#campus-schedule-week");
    assert.deepEqual(ui.calls("/api/campus/course-table/sync"),[200]);
    await ui.click("#campus-nav-chat");await ui.has(sel.signed);await ui.click(sel.bell);
    await ui.has("#campus-notification-panel");await ui.click(sel.bell);await ui.missing("#campus-notification-panel");
    await ui.click(sel.login);await ui.has(sel.guest);await ui.aud("/api/auth/logout",200);

    await mfa(ui);await ui.click(sel.back);await ui.has(sel.next);await ui.missing(sel.otp);await ui.aud(auth+"cancel",200);
    assert.equal(await ui.run(x=>{const input=document.querySelector(x);input.value="";input.dispatchEvent(new Event("input",{bubbles:true}));return document.activeElement===input;},sel.user),true);
    await ui.fill(sel.user,"fixture-student");await ui.click(sel.next);await ui.has(sel.password);
    assert.equal(await ui.run(x=>document.querySelector(x).value.length,sel.password),0);
    await ui.fill(sel.password,PW);await ui.click(sel.submit);await ui.has(sel.signed);
    assert.deepEqual(ui.calls(auth+"login"),[200,200,200]);assert.deepEqual(ui.calls(auth+"continue"),[422,200]);
    await ui.click(sel.login);await ui.has(sel.guest);
    await mfa(ui);await ui.click(sel.home);await ui.has(sel.guest);
    await wait(()=>ui.calls(auth+"cancel").length===2,"cancel to homepage");
    assert.equal(await ui.nothingPrivate(),true);
  });
  let autoExpiry;
  const short=await run(8,async ui=>{
    await mfa(ui);await ui.has(sel.otp);
    // BrowserWindow showInactive may throttle a renderer timer; prove expiry from the UI
    // and the native gate even in that case, with no submission reaching the service.
    await sleep(9500);
    const hasExpiry=()=>ui.run(x=>document.querySelector(x)?.textContent.includes("\u8fc7\u671f"),sel.error);
    autoExpiry=Boolean(await hasExpiry());
    if(!autoExpiry){
      await ui.fill(sel.otp,OTP);
      await ui.click(sel.submit);
      await wait(hasExpiry,"expired MFA blocked at submit",8500);
    }
    await ui.has(sel.next);await ui.missing(sel.otp);await ui.missing(sel.password);
    assert.deepEqual(ui.calls(auth+"continue"),[]);assert.deepEqual(ui.calls(auth+"reauth-code"),[]);
    assert.equal(await ui.nothingPrivate(),true);
    await ui.snap("MFA-expired-start-again");
  });
  console.log(JSON.stringify({status:"PASS",exe:path.basename(exe),revision:info.commit,
    native:"Windows Electron packaged x64",tls:"verified synthetic loopback",onePassword:true,sendUserActivation:true,
    sameChallengeWrongRetry:true,backAndSwitch:true,cancelToHome:true,expiry:true,autoExpiry,logout:true,
    timetable:true,bellToggle:true,rendererNetworkRequests:0,syntheticProfileFilesChecked:largest+short,realCampusCalls:0}));
}
main().catch(error=>{console.error(error.message);process.exitCode=1;});
