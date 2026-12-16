
"use strict";
// Exact Windows Electron + private test service, never the user's open app or profile.
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const {run,key,wait,sleep}=require("./verify_campus_layout_packaged.cjs");
const [exe,,out,,version]=process.argv.slice(2);
assert.ok(["0.8.10","0.8.11"].includes(version));
assert.equal(path.basename(exe).toLowerCase(),version==="0.8.11"?"guet-campus-breath-0811.exe":"guet-campus-sidebar-0810.exe");
const stamp=JSON.parse(fs.readFileSync(path.join(path.dirname(exe),"resources/BUILD-INFO.json"),"utf8"));
const report=path.resolve(out);
const toggle="#campus-chat-sidebar-toggle",drawerClose="#campus-chat-sidebar-close";
const results={version,commit:stamp.commit,renderer:"actual packaged Electron on Windows, synthetic loopback only",captures:{}};
fs.mkdirSync(report,{recursive:true});
function readLayout(){
  const shell=document.querySelector("#campus-chat-shell"),aside=document.querySelector("#campus-chat-sidebar");
  const main=document.querySelector(".campus-chat-main"),scrim=document.querySelector(".campus-chat-scrim");
  const label=document.querySelector(".campus-chat-nav-item .campus-chat-side-label"),toggler=document.querySelector("#campus-chat-sidebar-toggle");
  const heading=document.querySelector(".campus-chat-welcome"), glyph=toggler.querySelector(".campus-sidebar-toggle-arrow");
  const icon=document.querySelector(".campus-chat-nav-item svg").getBoundingClientRect();
  const a=aside.getBoundingClientRect(), m=main.getBoundingClientRect(), w=heading?.getBoundingClientRect();
  return {sidebar:shell.dataset.sidebar,expanded:toggler.getAttribute("aria-expanded"),sidebarX:a.left,sidebarRight:a.right,width:a.width,
    mainX:m.left,mainWidth:m.width,mainInert:main.inert,drawerInert:aside.inert,drawerVisibility:getComputedStyle(aside).visibility,
    dim:scrim?Number(getComputedStyle(scrim).opacity):0,scrimVis:scrim?getComputedStyle(scrim).visibility:"absent",
    coversOutside:!!scrim&&document.elementFromPoint(innerWidth-14,Math.round(innerHeight*.55))===scrim,
    word:Number(getComputedStyle(label).opacity),iconX:icon.x+icon.width/2,iconY:icon.y+icon.height/2,
    glyph:glyph?getComputedStyle(glyph).transform:"none",focus:document.activeElement?.id||"",
    onboard:document.querySelector(".campus-chat-history").inert,viewport:innerWidth,overflow:document.documentElement.scrollWidth,
    welcomeX:w?.x??null,welcomeWidth:w?.width??null};
}
const state=ui=>ui.run(readLayout);
function observe(read,limit){
  return new Promise(resolve=>{
    const p=[];
    const first=performance.now();
    function step(ts){
      p.push({time:Math.round(ts-first),...read()});
      if(ts-first>=limit)resolve(p);
      else requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  });
}
async function record(ui,name,act){
  const picture=[];
  const stop=await ui.screencast(event=>{
    if(picture.length<166)picture.push({ts:event.metadata.timestamp||Date.now()/1000,data:event.data});
  });
  try{
    await sleep(105);
    const capture=ui.cdp("Runtime.evaluate",{expression:"("+observe.toString()+")("+readLayout.toString()+",850)",awaitPromise:true,returnByValue:true});
    await act();
    const samples=(await capture).result.value;
    assert.ok(samples.length>=16,name+" rendered frames");
    let unique=0,prev="";
    for(const row of picture)if(row.data!==prev){prev=row.data;unique++;}
    assert.ok(unique>=5,name+" actual screen pixels changed");
    const dest=path.join(report,name);fs.mkdirSync(dest,{recursive:true});
    const origin=picture[0].ts;
    const timing=picture.map((frame,i)=>{
      const file="frame-"+String(i).padStart(3,"0")+".jpg";
      fs.writeFileSync(path.join(dest,file),Buffer.from(frame.data,"base64"));
      return {file,ms:Math.round((frame.ts-origin)*1000)};
    });
    fs.writeFileSync(path.join(dest,"frames.json"),JSON.stringify(timing));
    fs.writeFileSync(path.join(dest,"motion.json"),JSON.stringify(samples));
    results.captures[name]={screenFrames:picture.length,unique,measurements:samples.length};
    return samples;
  }finally{await stop();}
}
async function layout(ui,value){
  const p=await wait(async()=>{const s=await state(ui);return s.sidebar===value&&s},value);
  assert.equal(p.expanded,String(value==="open"||value==="drawer-open"));
  return p;
}
async function stable(ui,value){
  await layout(ui,value);
  if(value==="open"||value==="rail"){
    return wait(async()=>{const s=await state(ui);return Math.abs(s.width-(value==="open"?252:64))<.01&&s},"stable "+value);
  }
  return wait(async()=>{
    const s=await state(ui);
    return (value==="drawer-closed"?s.drawerVisibility==="hidden"&&s.scrimVis==="hidden":Math.abs(s.sidebarX)<.1&&s.dim===1)&&s;
  },"stable "+value);
}
async function viewport(ui,w,h,mobile){
  await ui.cdp("Emulation.setDeviceMetricsOverride",{width:w,height:h,deviceScaleFactor:1,mobile,screenWidth:w,screenHeight:h});
  await ui.cdp("Emulation.setTouchEmulationEnabled",{enabled:mobile,maxTouchPoints:1});
}
async function touch(ui,selector){
  const point=typeof selector==="string"?await ui.run(s=>{
    const e=document.querySelector(s),r=e.getBoundingClientRect();
    const x=r.left+r.width/2,y=r.top+r.height/2;
    return e.contains(document.elementFromPoint(x,y))?{x,y}:null;
  },selector):selector;
  assert.ok(point,"Touchable target "+selector);
  await ui.cdp("Input.dispatchTouchEvent",{type:"touchStart",touchPoints:[point]});
  await ui.cdp("Input.dispatchTouchEvent",{type:"touchEnd",touchPoints:[]});
}
function desktop(samples,expect,name){
  assert.ok(samples.every(s=>Math.abs(s.sidebarRight-s.mainX)<1&&s.overflow<=s.viewport+1),name+" flex edges always meet");
  assert.ok(Math.max(...samples.map(p=>p.iconX))-Math.min(...samples.map(p=>p.iconX))<1,name+" anchor icon stays put");
  const mid=samples.filter(s=>s.width>70&&s.width<245);
  assert.ok(new Set(mid.map(s=>Math.round(s.width))).size>=5,name+" visibly intermediate widths");
  assert.ok(mid.some(s=>s.word>.015&&s.word<.985),name+" label fading while panel moves");
  assert.ok(mid.some(s=>s.glyph!=="none"&&s.glyph!=="matrix(-1, 0, 0, -1, 0.8, 0)"),name+" toggle reframing");
  const start=samples[0],end=samples.at(-1);
  assert.equal(start.width,expect==="rail"?252:64);assert.equal(end.width,expect==="rail"?64:252);
  assert.ok(Math.abs(end.welcomeX-start.welcomeX)>65,name+" real home centering follows side width");
  assert.equal(end.focus,toggle.slice(1));
  results.captures[name].sizes={start:start.width,end:end.width,mid:Math.round(mid[Math.floor(mid.length/2)].width),iconDriftPX:Number((Math.max(...samples.map(p=>p.iconX))-Math.min(...samples.map(p=>p.iconX))).toFixed(2)),homeShiftPX:Math.round(end.welcomeX-start.welcomeX)};
}
function mobile(samples,w,name,direction){
  assert.ok(samples.every(s=>s.mainX===0&&Math.abs(s.mainWidth-w)<=1&&Math.abs(s.mainWidth-samples[0].mainWidth)<.05&&s.overflow<=w+1),name+" drawer never reflows main");
  assert.ok(samples.every(s=>s.width<=w&&s.sidebarRight<=w+1),name+" drawer fits viewport");
  const mid=samples.filter(s=>s.sidebarX<-3&&s.sidebarX>-268&&s.dim>0&&s.dim<1);
  assert.ok(new Set(mid.map(s=>Math.round(s.sidebarX))).size>=4,name+" actually slides with backdrop fade");
  if(direction==="close")assert.ok(mid.some(s=>s.drawerInert&&!s.mainInert&&s.coversOutside),name+" blocks stray pointer clicks");
  if(direction==="open")assert.ok(mid.some(s=>!s.drawerInert&&s.mainInert&&s.coversOutside),name+" backdrop and dialog protect main");
  results.captures[name].viewport=w;
  results.captures[name].horizontalTravelPX=Math.round(Math.abs(samples[0].sidebarX-samples.at(-1).sidebarX));
}
async function shiftTab(ui){
  for(const type of ["keyDown","keyUp"])await ui.cdp("Input.dispatchKeyEvent",
    {type,key:"Tab",code:"Tab",modifiers:8,nativeVirtualKeyCode:9,windowsVirtualKeyCode:9});
}
async function main(){
  await run(120,async ui=>{
    await viewport(ui,1124,806,false);
    await stable(ui,"open");
    assert.equal(await ui.run(x=>document.querySelector(x).getAttribute("aria-controls"),toggle),"campus-chat-sidebar");
    let motion=await record(ui,"01-collapse",async()=>{await ui.click(toggle);await stable(ui,"rail");});
    desktop(motion,"rail","01-collapse");
    assert.ok((await state(ui)).onboard,"Hidden history cannot steal focus");
    const railLogo=await ui.run(()=>document.querySelector(".campus-chat-brand .logo").getBoundingClientRect().width);
    assert.ok(railLogo>=26,"GUET mark remains visible in the rail");
    motion=await record(ui,"02-expand",async()=>{await key(ui.cdp,"Enter");await stable(ui,"open");});
    desktop(motion,"open","02-expand");
    assert.equal((await state(ui)).onboard,false);
    motion=await record(ui,"03-reverse",async()=>{
      await ui.click(toggle);
      await wait(async()=>{const x=(await state(ui)).width;return x>115&&x<217},"in-flight desktop rail");
      await key(ui.cdp,"Enter");
      await stable(ui,"open");
    });
    const min=Math.min(...motion.map(s=>s.width));
    assert.ok(min>70&&min<222,"No stale collapsed endpoint during reversal: "+min);
    assert.ok(motion.every(s=>Math.abs(s.mainX-s.sidebarRight)<1));
    results.captures["03-reverse"].turnWidth=Math.round(min);
    await ui.click(toggle);await stable(ui,"rail");
    await ui.click("#campus-nav-profile");await ui.has("#campus-profile");
    await ui.click("#campus-nav-chat");await ui.has(".campus-chat-composer");
    await viewport(ui,430,758,true);await stable(ui,"drawer-closed");
    assert.ok((await state(ui)).drawerInert);
    motion=await record(ui,"04-touch-open",async()=>{
      await touch(ui,toggle);await stable(ui,"drawer-open");
    });
    mobile(motion,430,"04-touch-open","open");
    assert.equal((await state(ui)).focus,drawerClose.slice(1));
    await shiftTab(ui);assert.equal((await state(ui)).focus,"campus-chat-account","Keyboard focus stays within drawer");
    await key(ui.cdp,"Tab");assert.equal((await state(ui)).focus,drawerClose.slice(1));
    motion=await record(ui,"05-touch-dismiss",async()=>{
      await touch(ui,{x:411,y:440});await stable(ui,"drawer-closed");
    });
    mobile(motion,430,"05-touch-dismiss","close");
    assert.equal((await state(ui)).focus,toggle.slice(1));
    await viewport(ui,360,772,true);await stable(ui,"drawer-closed");
    await touch(ui,toggle);await stable(ui,"drawer-open");
    motion=await record(ui,"06-touch-reverse",async()=>{
      await touch(ui,{x:350,y:455});
      await wait(async()=>{const s=await state(ui);return s.sidebar==="drawer-closed"&&s.sidebarX<-30&&s.sidebarX>-215},"in-flight touch drawer");
      await touch(ui,toggle);await stable(ui,"drawer-open");
    });
    const mobileMin=Math.min(...motion.map(s=>s.sidebarX));
    assert.ok(mobileMin>-278&&mobileMin<-36,"Touch reversal does not reach a stale closed endpoint: "+mobileMin);
    assert.ok(motion.every(s=>s.mainX===0&&Math.abs(s.mainWidth-360)<=1&&Math.abs(s.mainWidth-motion[0].mainWidth)<.05&&s.overflow<=361));
    results.captures["06-touch-reverse"].turnX=Math.round(mobileMin);
    await key(ui.cdp,"Escape");await stable(ui,"drawer-closed");assert.equal((await state(ui)).focus,toggle.slice(1));
    await touch(ui,toggle);await stable(ui,"drawer-open");await touch(ui,"#campus-nav-schedule");
    await ui.has("#campus-schedule-gate");await stable(ui,"drawer-closed");
    assert.equal((await state(ui)).focus,"campus-live-main","Route selection moves focus to content");
    await viewport(ui,1124,806,false);await stable(ui,"rail");
    // Rapid motion is off in both preferences; dimensions and focus still update.
    await ui.cdp("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"}]});
    await ui.click(toggle);
    let s=await state(ui);assert.equal(s.width,252);assert.equal(s.focus,toggle.slice(1));
    await viewport(ui,430,758,true);await stable(ui,"drawer-closed");
    await touch(ui,toggle);s=await state(ui);assert.equal(s.sidebarX,0);assert.equal(s.dim,1);
    await key(ui.cdp,"Escape");s=await state(ui);assert.equal(s.scrimVis,"hidden");assert.equal(s.drawerVisibility,"hidden");
    await viewport(ui,1124,806,false);await stable(ui,"open");
    await ui.cdp("Emulation.setEmulatedMedia",{features:[{name:"forced-colors",value:"active"}]});
    await ui.click(toggle);s=await state(ui);assert.equal(s.width,64);assert.equal(s.focus,toggle.slice(1));
    await key(ui.cdp,"Tab");await shiftTab(ui);
    assert.equal((await state(ui)).focus,toggle.slice(1));
    assert.equal(await ui.run(x=>getComputedStyle(document.querySelector(x)).outlineStyle,toggle),"solid");
    await key(ui.cdp,"Enter");s=await state(ui);assert.equal(s.width,252);
    assert.deepEqual(ui.calls("/api/campus/chat"),[]);assert.deepEqual(ui.calls("/api/portal/overview"),[]);
    results.modes=["desktop 1124","touch 430","touch 360","reduced motion","forced colors"];
    results.noRendererHTTP=true;results.campusQueries=0;
  });
  results.status="PASS";
  fs.writeFileSync(path.join(report,"sidebar-results.json"),JSON.stringify(results,null,2)+"\n");
  console.log(JSON.stringify(results));
}
main().catch(error=>{console.error(error.stack);process.exitCode=1;});
