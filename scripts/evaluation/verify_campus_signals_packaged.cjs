
"use strict";
// Real packaged Windows render + input, isolated synthetic TLS/school only. Never dumps fields, session data or response bodies.
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const {run,key,wait,sleep,sel,auth}=require("./verify_campus_layout_packaged.cjs");
const [exe,,out,,version]=process.argv.slice(2);
assert.ok(["0.8.9","0.8.10","0.8.11"].includes(version));
assert.equal(path.basename(exe).toLowerCase(),version==="0.8.11"?"guet-campus-breath-0811.exe":version==="0.8.10"?"guet-campus-sidebar-0810.exe":"guet-campus-signals-089.exe");
const reports=path.resolve(out);
const results={version,commit:JSON.parse(fs.readFileSync(path.join(path.dirname(exe),"resources/BUILD-INFO.json"))).commit,
  input:["Pointer","Keyboard","Touch emulation (Windows Electron, not a phone OS)"],mode:"synthetic-school",
  evidence:{},reduced:false,unavailable:false,noExternalMail:true,rapidReplay:false};
fs.mkdirSync(reports,{recursive:true});
async function record(ui,name,selectors,act){
  const raw=[];
  const close=await ui.screencast(frame=>{
    if(raw.length<180)raw.push({time:frame.metadata.timestamp||Date.now()/1000,data:frame.data});
  });
  try{
    await sleep(130);
    const probe=ui.run((queries,endAfter)=>new Promise(resolve=>{
      const begin=performance.now(), samples=[];
      function sample(now){
        const state={_ms:Math.round(now-begin)};
        for(const [label,query] of Object.entries(queries)){
          const [selector,pseudo]=query.split("::"), el=document.querySelector(selector);
          if(!el)continue;
          const css=getComputedStyle(el,pseudo?"::"+pseudo:null);
          state[label]={transform:css.transform,translate:css.translate,scale:css.scale,rotate:css.rotate,
            opacity:Number(css.opacity),clip:css.clipPath,an:css.animationName,
            running:el.getAnimations().map(a=>({id:a.id||a.animationName||a.transitionProperty,duration:a.effect.getTiming().duration,
              time:Number(a.currentTime),state:a.playState}))};
        }
        samples.push(state);
        if(now-begin>=endAfter)resolve(samples);
        else requestAnimationFrame(sample);
      }
      requestAnimationFrame(sample);
    }),selectors,820);
    await act();
    const samples=await probe;
    assert.ok(samples.length>=14,"Recorded timeline needs real rendered frames: "+name);
    assert.ok(raw.length>=5,"DevTools did not capture enough real images: "+name);
    let unique=0,prev="";
    for(const row of raw)if(row.data!==prev){prev=row.data;unique++;}
    assert.ok(unique>=4,"Action didn't produce distinguishable frames: "+name);
    const dir=path.join(reports,name);fs.mkdirSync(dir,{recursive:true});
    const base=raw[0].time;
    const timing=raw.map((f,i)=>{
      const file="frame-"+String(i).padStart(3,"0")+".jpg";
      fs.writeFileSync(path.join(dir,file),Buffer.from(f.data,"base64"));
      return {file,ms:Math.round((f.time-base)*1000)};
    });
    fs.writeFileSync(path.join(dir,"frames.json"),JSON.stringify(timing));
    fs.writeFileSync(path.join(dir,"motion.json"),JSON.stringify(samples));
    results.evidence[name]={images:raw.length,unique,sampleFrames:samples.length};
    return samples;
  }finally{await close();}
}
function values(samples,part,fn){return samples.flatMap(q=>q[part]?[fn(q[part])]:[]);}
function related(samples,part,id,ms){
  assert.ok(values(samples,part,s=>s.running).flat().some(a=>a.id?.includes(id)&&a.duration===ms),part+" motion "+id+" "+ms);
}
function matrix(css,axis){
  const m=css.transform?.match(/^matrix\((.*)\)$/);
  if(!m)return 0;
  const values=m[1].split(",").map(Number);
  return values[axis==="x"?4:5]||0;
}
function translation(css,axis){
  const n=css.translate?.split(/\s+/)[axis==="x"?0:1];
  return Number.parseFloat(n)||0;
}
function extent(samples,name,get,min,max=Infinity){
  const distance=Math.max(...values(samples,name,get));
  assert.ok(distance>=min&&distance<=max,name+" live displacement="+distance);
  return Math.round(distance*100)/100;
}
async function viewport(ui,width,height,touch=false){
  await ui.cdp("Emulation.setDeviceMetricsOverride",{width,height,deviceScaleFactor:1,mobile:touch,screenWidth:width,screenHeight:height});
  await ui.cdp("Emulation.setTouchEmulationEnabled",{enabled:touch,maxTouchPoints:1});
}
async function touch(ui,s){
  const point=await ui.run(q=>{
    const e=document.querySelector(q),r=e.getBoundingClientRect();
    return {x:r.left+r.width/2,y:r.top+r.height/2};
  },s);
  await ui.cdp("Input.dispatchTouchEvent",{type:"touchStart",touchPoints:[point]});
  await ui.cdp("Input.dispatchTouchEvent",{type:"touchEnd",touchPoints:[]});
}
const bellPanel="#campus-notification-panel";
const tabNews="#campus-notification-tab-notifications";
const tabTodo="#campus-notification-tab-todos";
async function bellBounds(ui,w){
  const sizes=await ui.run(s=>{
    const d=document.documentElement,r=document.querySelector(s).getBoundingClientRect();
    return [r.left,r.right,r.top,r.bottom,d.clientWidth,d.clientHeight,d.scrollWidth];
  },bellPanel);
  assert.ok(sizes[0]>=0&&sizes[1]<=w+1&&sizes[2]>=0&&sizes[3]<=sizes[5]+1&&sizes[6]<=w+1,
    "Viewport bounds "+JSON.stringify(sizes));
}
async function main(){
  await run(160,async ui=>{
    await viewport(ui,1124,806);
    assert.deepEqual(ui.calls("/api/portal/overview"),[]);
    assert.ok(await ui.run(()=>document.querySelector("#campus-chat-send").disabled));
    const emptySession=await ui.run(()=>document.querySelector("#campus-chat-scope").dataset.access);
    assert.equal(emptySession,"guest");
    await ui.click(sel.login);
    await ui.fill(sel.user,"fixture-mfa");
    let frames=await record(ui,"01-account",{trace:".campus-login__command-trace",panel:".campus-login__stage"},
      async()=>{await ui.click(sel.next);await ui.has(sel.password);});
    related(frames,"trace","auth-command",340);related(frames,"panel","auth-step",340);
    results.evidence["01-account"].panelPX=extent(frames,"panel",s=>matrix(s,"x"),7);
    await ui.fill(sel.password,"fixture-password");await ui.fill(sel.captcha,"3141");
    await ui.click(sel.submit);await ui.has(sel.otp);await ui.missing(sel.password);
    frames=await record(ui,"02-password-step",{alert:"#desktop-login-error"},async()=>{
      await ui.click(sel.submit);await ui.has(sel.error);
    });
    related(frames,"alert","auth-warning",330);
    results.evidence["02-password-step"].errorPX=extent(frames,"alert",s=>Math.abs(matrix(s,"x")),3);
    await ui.click(sel.send);await ui.aud(auth+"reauth-code",200);
    await ui.fill(sel.otp,"271828");await ui.click(sel.submit);await ui.has(sel.signed);
    await ui.fill("#campus-chat-question","\u67e5\u4e00\u4e0b\u660e\u5929\u4e0a\u5348\u7684\u7a7a\u6559\u5ba4");
    const sendFrames=await record(ui,"03-campus-question",{send:"#campus-chat-send",arrow:"#campus-chat-send-motion",
      bubble:".campus-chat-message--user,[data-desktop-motion-message]"},async()=>{
      await ui.click("#campus-chat-send");await ui.has("[data-tool=empty_classroom]");
    });
    results.evidence["03-campus-question"].renderedTool=true;
    related(sendFrames,"arrow","chat-send",360);
    related(sendFrames,"bubble","chat-outgoing",350);
    results.evidence["03-campus-question"].launchPX=extent(sendFrames,"arrow",s=>translation(s,"x"),8,13);
    results.evidence["03-campus-question"].bubblePX=extent(sendFrames,"bubble",s=>translation(s,"y"),7,15);
    frames=await record(ui,"04-sidebar",{rail:".campus-chat-primary-nav::before"},async()=>{
      await ui.click("#campus-nav-schedule");await ui.has("#campus-schedule");
    });
    assert.ok(values(frames,"rail",s=>matrix(s,"y")).some(y=>y>6&&y<36),"Sidebar actually travelled between routes");
    results.evidence["04-sidebar"].endPX=extent(frames,"rail",s=>matrix(s,"y"),40,44);
    await ui.click("#campus-schedule-sync");await ui.has("#campus-schedule-week");await ui.has("#campus-period-grid");
    const toolbar="#campus-schedule .stepper .step-btn", prior=toolbar+":first-of-type", next=toolbar+":last-of-type";
    const active=await ui.run(()=>+document.querySelector("#campus-schedule-week").value);
    const canAdvance=await ui.run(s=>!document.querySelector(s).disabled,next);
    frames=await record(ui,"05-timetable-week",{row:"#campus-schedule .day-preview"},async()=>{
      await ui.click(canAdvance?next:prior);
      assert.equal(await ui.run(()=>+document.querySelector("#campus-schedule-week").value),active+(canAdvance?1:-1));
    });
    related(frames,"row","schedule-week",340);
    results.evidence["05-timetable-week"].directionalPX=extent(frames,"row",s=>translation(s,"x")*(canAdvance?1:-1),12,25);
    const reset="#campus-schedule .tb__right .chip-btn--active:not([aria-pressed])";
    frames=await record(ui,"06-timetable-today",{row:"#campus-schedule .day-preview"},async()=>{
      await ui.click(reset);await ui.missing(reset);
      assert.equal(await ui.run(()=>+document.querySelector("#campus-schedule-week").value),active);
    });
    related(frames,"row","schedule-week",390);
    results.evidence["06-timetable-today"].verticalPX=extent(frames,"row",s=>translation(s,"y"),6,14);
    // Confirm neither a normal campus action nor a cold launch initiates portal polling.
    assert.deepEqual(ui.calls("/api/portal/overview"),[]);
    await ui.click(sel.bell);await ui.has(bellPanel);await key(ui.cdp,"Escape");await ui.missing(bellPanel);
    await key(ui.cdp,"Enter");await ui.has(bellPanel);
    await viewport(ui,430,760,true);await sleep(360);await bellBounds(ui,430);
    frames=await record(ui,"07-bell-tabs-touch",{body:".bell-tab-content-motion",line:".bell-tabs::after"},async()=>{
      await touch(ui,tabTodo);await ui.has(tabTodo+"[aria-selected=true]");
    });
    related(frames,"body","tab-content",310);
    results.evidence["07-bell-tabs-touch"].bodyPX=extent(frames,"body",s=>translation(s,"x"),8,19);
    assert.ok(values(frames,"line",s=>matrix(s,"x")).some(x=>x>15&&x<148),"Bell underline in transit");
    await viewport(ui,360,760,true);await sleep(420);await bellBounds(ui,360);
    await touch(ui,tabNews);await ui.has(tabNews+"[aria-selected=true]");
    assert.ok(await ui.run(()=>{
      window.__qaPreviousMotion=document.querySelector(".bell-tab-content-motion").getAnimations().find(a=>a.id==="desktop-tab-content");
      return window.__qaPreviousMotion?.playState==="running";
    }));
    await touch(ui,tabTodo);await ui.has(tabTodo+"[aria-selected=true]");
    assert.deepEqual(await ui.run(()=>{
      const previous=window.__qaPreviousMotion;
      delete window.__qaPreviousMotion;
      const current=document.querySelector(".bell-tab-content-motion").getAnimations().find(a=>a.id==="desktop-tab-content");
      return [previous.playState,current?.playState,current!==previous];
    }),["idle","running",true]);
    await touch(ui,tabNews);await ui.has(tabNews+"[aria-selected=true]");
    await ui.cdp("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"},{name:"forced-colors",value:"active"}]});
    await touch(ui,tabTodo);await ui.has(tabTodo+"[aria-selected=true]");
    const quiet=await ui.run(()=>({
      running:document.querySelector(".bell-tab-content-motion").getAnimations().length,
      line:getComputedStyle(document.querySelector(".bell-tabs"),"::after").transitionDuration,
    }));
    assert.equal(quiet.running,0);assert.ok(Number.parseFloat(quiet.line)<=0.000011);results.reduced=true;results.rapidReplay=true;
    await key(ui.cdp,"Escape");await ui.missing(bellPanel);
    await viewport(ui,1124,806);await ui.cdp("Emulation.setEmulatedMedia",{features:[]});await sleep(130);
    await ui.click("#campus-nav-profile");await ui.has("#campus-profile-edit-name");
    frames=await record(ui,"08-profile-edit",{form:".desktop-profile-name-form"},async()=>{
      await ui.click("#campus-profile-edit-name");await ui.has("#campus-profile-display-name");
      assert.equal(await ui.run(()=>document.activeElement?.id),"campus-profile-display-name");
    });
    related(frames,"form","profile-editor",330);
    results.evidence["08-profile-edit"].fieldPX=extent(frames,"form",s=>matrix(s,"x"),8,19);
    await ui.click(".desktop-profile-name-form button[type=button]");
    await ui.has("#campus-profile-edit-name");assert.equal(await ui.run(()=>document.activeElement?.id),"campus-profile-edit-name");
    frames=await record(ui,"09-profile-dialog",{dialog:".dlg"},async()=>{
      await ui.click("#campus-profile-reauth");await ui.has(".dlg[aria-modal=true]");
    });
    related(frames,"dialog","campus-dialog-rise",350);
    results.evidence["09-profile-dialog"].dialogPX=extent(frames,"dialog",s=>matrix(s,"y"),10,28);
    await key(ui.cdp,"Escape");await ui.missing(".dlg");assert.equal(await ui.run(()=>document.activeElement?.id),"campus-profile-reauth");
    await ui.click("#campus-nav-email");await ui.has("#campus-mail-preview:not(:disabled)");
    const sourceCheck="#campus-services-email-delivery .choice input[type=checkbox]";
    const wasChecked=await ui.run(s=>document.querySelector(s).checked,sourceCheck);
    await ui.click(sourceCheck);
    assert.deepEqual(await ui.run(s=>{
      const e=document.querySelector(s);
      return [e.checked,e.getAnimations().find(a=>a.id==="desktop-toggle")?.effect.getTiming().duration];
    },sourceCheck),[!wasChecked,300]);
    await ui.click(sourceCheck);
    assert.equal(await ui.run(s=>document.querySelector(s).checked,sourceCheck),wasChecked);
    await ui.run(()=>document.querySelector("#campus-services-email-delivery").scrollIntoView({block:"start"}));await sleep(200);
    frames=await record(ui,"10-mail-preview",{mail:".review-wrap"},async()=>{
      await ui.click("#campus-mail-preview");await ui.has("#campus-mail-review");
    });
    related(frames,"mail","desktop-letter-in",390);
    results.evidence["10-mail-preview"].paperPX=extent(frames,"mail",s=>matrix(s,"y"),11,28);
    await ui.click(".preview-sources summary");await ui.has(".preview-sources[open] .preview-sources-body");
    const reduceMotion=await ui.run(()=>matchMedia("(prefers-reduced-motion:reduce)").matches);
    assert.equal(reduceMotion,false);
    frames=await record(ui,"11-mail-close",{mail:".review-wrap"},async()=>{
      await ui.click("#campus-mail-cancel");
      const inert=await ui.run(()=>document.querySelector(".review-wrap")?.inert);
      assert.ok(inert,"Folding draft cannot receive accidental clicks");
      await ui.missing("#campus-mail-review");assert.equal(await ui.run(()=>document.activeElement?.id),"campus-mail-preview");
    });
    related(frames,"mail","desktop-letter-out",270);
    assert.equal(ui.calls("/api/profile/email-notifications/send").length,0);
    await ui.click("#campus-nav-chat");await ui.click(sel.login);await ui.has(sel.guest);
    assert.equal(await ui.nothingPrivate(),true);
    assert.ok(await ui.run(()=>document.querySelector("#campus-chat-send").disabled));
    results.unavailable=true;
  });
  results.status="PASS";
  fs.writeFileSync(path.join(reports,"signals-results.json"),JSON.stringify(results,null,2)+"\n");
  console.log(JSON.stringify(results));
}
main().catch(error=>{console.error(error.message);process.exitCode=1;});
