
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
const [exeArg,pythonArg,reportsArg,sourceArg,version]=process.argv.slice(2);
const after=["0.8.7","0.8.8","0.8.9","0.8.10","0.8.11"].includes(version);
const profilePrefix=version==="0.8.11"?"guet-breath-0811-qa-":version==="0.8.10"?"guet-sidebar-0810-qa-":version==="0.8.9"?"guet-signals-089-qa-":version==="0.8.8"?"guet-motion-088-qa-":after?"guet-ui-087-qa-":"guet-mfa-086-qa-";
const exe=fs.realpathSync(exeArg), python=fs.realpathSync(pythonArg);
const source=fs.realpathSync(sourceArg);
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
  const profiles=fs.readdirSync(directory,{withFileTypes:true}).filter(v=>v.isDirectory()&&v.name.startsWith(profilePrefix));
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
    },"actual 0.8.6 Windows application");
    const debug=new URL(page.webSocketDebuggerUrl);
    assert.equal(debug.hostname,"127.0.0.1");assert.equal(debug.port,String(port));
    ws=new WebSocket(debug);
    await new Promise((r,j)=>{ws.addEventListener("open",r,{once:true});ws.addEventListener("error",j,{once:true});});
    const sent=new Map();let seq=0,http=0,frames=null;
    ws.addEventListener("message",e=>{
      const m=JSON.parse(e.data);
      if(m.method==="Page.screencastFrame"&&frames){
        frames(m.params);
        void cdp("Page.screencastFrameAck",{sessionId:m.params.sessionId}).catch(()=>{});
      }
      if(m.method==="Network.requestWillBeSent"&&m.params.request.url.startsWith("http"))http++;
      const slot=sent.get(m.id);
      if(slot){sent.delete(m.id);clearTimeout(slot.timer);if(m.error)slot.reject(Error("CDP "+slot.method));else slot.resolve(m.result);}
    });
    const cdp=(method,params={})=>new Promise((resolve,reject)=>{
      const id=++seq,timer=setTimeout(()=>{sent.delete(id);reject(Error("CDP timeout: "+method));},5500);
      sent.set(id,{resolve,reject,timer,method});ws.send(JSON.stringify({method,id,params}));
    });
    const run=async(fn,...args)=>{
      const r=await cdp("Runtime.evaluate",{expression:"("+fn.toString()+")(..."+JSON.stringify(args)+")",returnByValue:true,awaitPromise:true});
      if(r.exceptionDetails)fail("Unexpected packaged renderer exception");
      return r.result.value;
    };
    const screencast=async onFrame=>{
      assert.ok(!frames,"One recorder at a time");
      frames=onFrame;
      await cdp("Page.startScreencast",{format:"jpeg",quality:86,maxWidth:1152,maxHeight:904,everyNthFrame:1});
      return async()=>{try{await cdp("Page.stopScreencast");}finally{frames=null;}};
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
    await body({audit,calls,run,seen,has,missing,click,fill,snap,aud,nothingPrivate,cdp,screencast});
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


async function key(cdp,key,code=key){
  const vk={Enter:13,Escape:27,ArrowRight:39,Tab:9}[key];
  await cdp("Input.dispatchKeyEvent",{type:"keyDown",key,code,nativeVirtualKeyCode:vk,windowsVirtualKeyCode:vk,
    ...(key==="Enter"?{text:"\r",unmodifiedText:"\r"}:{})});
  await cdp("Input.dispatchKeyEvent",{type:"keyUp",key,code,nativeVirtualKeyCode:vk,windowsVirtualKeyCode:vk});
}
const countState=(state)=>({
  chars:state.text.replace(/\s+/g,"").length,
  prose:state.prose.map(s=>s.length),
  headings:state.headings,
  contentWidth:state.width,
});
async function sample(ui,root,name){
  await sleep(190);
  await ui.snap(name);
  return countState(await ui.run(s=>{
    const area=document.querySelector(s),visible=x=>x.getClientRects().length>0&&getComputedStyle(x).visibility!=="hidden";
    const text=x=>x.innerText.trim();
    return {text:area.innerText,prose:[...area.querySelectorAll("p,small")].filter(visible).map(text).filter(Boolean),
      headings:[...area.querySelectorAll("h1,h2,h3")].filter(visible).map(text).filter(Boolean),
      width:Math.round(area.getBoundingClientRect().width)};
  },root));
}
async function main(){
  assert.equal(process.platform,"win32");
  const info=JSON.parse(fs.readFileSync(path.join(path.dirname(exe),"resources/BUILD-INFO.json")));
  assert.equal(info.version,version);
  assert.equal(info.development,false);assert.equal(info.rag,false);
  fs.mkdirSync(reports,{recursive:true});
  const measures={};
  const m=async(ui,sect,label)=>{measures[label]=await sample(ui,sect,label);};
  async function viewport(ui,width,height){
    await ui.cdp("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:false,screenWidth:width,screenHeight:height});
  }
  await run(120,async ui=>{
    await viewport(ui,1140,810);
    await ui.cdp("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"no-preference"}]});
    assert.deepEqual(ui.calls("/api/portal/overview"),[]);
    await m(ui,".campus-chat-route-body","01-home");
    await ui.click(sel.login);await ui.has(sel.user);
    if(after){
      const a=await ui.run(s=>{
        const el=document.querySelector(s), label=el.labels?.[0];
        return !!label?.textContent.trim()&&label.control===el&&document.activeElement===el;
      },sel.user);
      assert.equal(a,true,"Username focus and floating label");
    }
    await m(ui,"#desktop-campus-login","02-login");
    await ui.fill(sel.user,USER);await ui.click(sel.next);await ui.has(sel.password);await ui.fill(sel.password,PW);
    await ui.fill(sel.captcha,CAPTCHA);await ui.click(sel.submit);await ui.has(sel.otp);await ui.missing(sel.password);
    await m(ui,"#desktop-campus-login","03-mfa");
    await ui.click(sel.send);await ui.aud(auth+"reauth-code",200);
    await ui.fill(sel.otp,OTP);await ui.click(sel.submit);await ui.has(sel.signed);
    assert.deepEqual(ui.calls(auth+"login"),[200]);assert.deepEqual(ui.calls(auth+"continue"),[200]);
    await ui.fill("#campus-chat-question","\u67e5\u4e00\u4e0b\u660e\u5929\u4e0a\u5348\u7684\u7a7a\u6559\u5ba4");
    await ui.click("#campus-chat-send");await ui.has("[data-tool=empty_classroom]");
    const panel="#campus-notification-panel",tab="#campus-notification-tab-notifications";
    await ui.click(sel.bell);await ui.has(panel);
    const openMotion=await ui.run(s=>document.querySelector(s).querySelector("svg").getAnimations().length,sel.bell);
    if(after)assert.ok(openMotion>0,"Packaged bell swing on native Enter");
    await key(ui.cdp,"ArrowRight");await ui.has("#campus-notification-tab-todos[aria-selected=true]");
    await key(ui.cdp,"Escape");await ui.missing(panel);
    assert.equal(await ui.run(s=>document.activeElement===document.querySelector(s),sel.bell),true);
    assert.deepEqual(ui.calls("/api/portal/overview"),[]);
    if(after){await key(ui.cdp,"Enter");await ui.has(panel);}
    else {await ui.click(sel.bell);await ui.has(panel);}
    await ui.click("#campus-services-portal-refresh");await ui.has("#campus-portal-mfa-start");
    await ui.click("#campus-portal-mfa-start");await ui.has("#campus-portal-mfa-code");
    assert.equal(await ui.run(()=>{const x=document.querySelector("#campus-portal-mfa-code");x.focus();return document.activeElement===x;}),true);
    await ui.cdp("Input.insertText",{text:OTP});
    await ui.click("#campus-portal-mfa-verify");
    await ui.has(panel+" .item .row");
    assert.equal(await ui.run(()=>document.querySelector("#campus-portal-auto-refresh").checked),false,"No automatic reads default");
    await m(ui,panel,"04-notifications");
    await ui.click("#campus-notification-tab-todos");
    await m(ui,panel,"05-todos");
    await viewport(ui,420,690);await sleep(350);
    const bounds=await ui.run(s=>{
      const r=document.querySelector(s).getBoundingClientRect(), v=document.documentElement;
      return [r.left,r.right,r.top,r.bottom,v.clientWidth,v.clientHeight];
    },panel);
    assert.ok(bounds[0]>=0&&bounds[1]<=bounds[4]+1&&bounds[2]>=0&&bounds[3]<=bounds[5]+1,"Narrow bell containment");
    await ui.cdp("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"}]});
    await ui.click(sel.bell);await ui.missing(panel);await ui.click(sel.bell);await ui.has(panel);
    assert.equal(await ui.run(s=>document.querySelector(s).querySelector("svg").getAnimations().length,sel.bell),0);
    await m(ui,panel,"06-narrow-notifications");
    await ui.click("#campus-notification-close");await ui.missing(panel);await viewport(ui,1140,810);
    await ui.click("#campus-nav-schedule");await ui.has("#campus-schedule-sync");
    await ui.click("#campus-schedule-sync");await ui.has("#campus-schedule-week");
    await ui.has("#campus-period-grid"); await m(ui,"#campus-schedule","07-schedule");
    const firstWeek=await ui.run(()=>{
      const select=document.querySelector("#campus-schedule-week"), original=select.value;
      select.value="0";select.dispatchEvent(new Event("change",{bubbles:true}));
      return original;
    });
    assert.notEqual(firstWeek,"0");
    await wait(()=>ui.run(()=>{
      const reset=document.querySelector("#campus-schedule .tb__right .chip-btn--active:not([aria-pressed])");
      return !!reset?.textContent.trim();
    }),"current week reset visible when all weeks selected");
    await ui.click("#campus-schedule .tb__right .chip-btn--active:not([aria-pressed])");
    assert.equal(await ui.run(()=>document.querySelector("#campus-schedule-week").value),firstWeek);
    await ui.click("#campus-nav-profile");await ui.has("#campus-profile-edit-name");
    await m(ui,"#campus-profile","08-profile");await ui.click("#campus-profile-edit-name");
    await ui.has("#campus-profile-display-name");
    assert.equal(await ui.run(()=>!!document.querySelector("#campus-profile-display-name").labels?.[0]),true);
    await ui.click("#campus-nav-email");await ui.has("#campus-mail-preview");await ui.click("#campus-mail-preview");
    await ui.has("#campus-mail-review");await m(ui,"#campus-services","09-mail-settings");
    await ui.run(()=>document.querySelector("#campus-mail-review").scrollIntoView({block:"start"}));
    await m(ui,"#campus-mail-review","10-mail-preview");
    await ui.click("#campus-mail-cancel");await ui.missing("#campus-mail-review");
    await ui.click("#campus-nav-chat");await ui.has(sel.signed);await ui.click(sel.login);await ui.has(sel.guest);
    assert.equal(await ui.nothingPrivate(),true);
    assert.equal(ui.calls("/api/profile/email-notifications/send").length,0);
    assert.equal(await ui.run(s=>document.querySelector(s).disabled,"#campus-chat-question"),true);
    return tab;
  });
  const outcome={version:info.version,status:"PASS",commit:info.commit,measures,isolatedFixture:true,
    verified:["cold welcome","associated input labels and keyboard","CAS MFA","synthetic tool and retention","bell native keyboard/focus, no automatic portal calls, reduced motion, narrow fit","weekly schedule controls","profile nickname control","email preview and cancel, no send"]};
  fs.writeFileSync(path.join(reports,"layout-results.json"),JSON.stringify(outcome,null,2)+"\n","utf8");
  console.log(JSON.stringify(outcome));
}
module.exports={run,key,wait,sleep,sel,auth};
if(require.main===module)main().catch(error=>{console.error(error.message);process.exitCode=1;});
