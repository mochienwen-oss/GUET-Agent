
"use strict";
// Desktop intro review: only test-owned Electron/Chrome, loopback, synthetic bridge where noted.
const fs=require("node:fs");
const path=require("node:path");
const os=require("node:os");
const net=require("node:net");
const http=require("node:http");
const assert=require("node:assert/strict");
const {spawn}=require("node:child_process");
const {once}=require("node:events");
const {chromium}=require(process.env.GUET_TEST_PLAYWRIGHT||"playwright");
const jpeg=require(process.env.GUET_TEST_JPEG||"jpeg-js");

const [mode,app,output,chrome]=process.argv.slice(2);
const dest=path.resolve(output);
const current=mode==="new";
const expectBreathing=process.env.GUET_TEST_COMPOSER_BREATH==="1";
const expectComposerLight=expectBreathing||process.env.GUET_TEST_COMPOSER_LIGHT==="1";
assert.ok(mode==="new"||mode==="baseline");
fs.mkdirSync(dest,{recursive:true});
const exe=fs.realpathSync(app);
assert.ok((current?["guet-campus-motion-088.exe","guet-campus-signals-089.exe","guet-campus-sidebar-0810.exe","guet-campus-breath-0811.exe"]:["guet-campus-ui-087.exe"]).includes(path.basename(exe).toLowerCase()));
const renderer=path.join(path.dirname(exe),"resources","renderer");
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const q=(values,percent)=>{
  if(!values.length)return null;
  const ordered=[...values].sort((a,b)=>a-b);
  return Math.round(ordered[Math.floor((ordered.length-1)*percent)]*10)/10;
};
async function wait(fn,label,ms=9500){
  const deadline=Date.now()+ms;
  while(Date.now()<deadline){
    const value=await fn(); if(value)return value;
    await sleep(35);
  }
  throw Error("Timed out: "+label);
}
async function waitPort(){
  const server=net.createServer().listen(0,"127.0.0.1");
  await once(server,"listening");
  const port=server.address().port;
  await new Promise(resolve=>server.close(resolve));
  return port;
}
function pageProbe(useBridge,reducedPre=null){
  let claims=0;
  if(useBridge){
    const listeners=new Set();
    Object.defineProperty(window,"guetWindowChrome",{value:{
      getState:async()=>({visible:true,startupPending:!claims,maximized:false}),
      onState:(fn)=>{listeners.add(fn);return()=>listeners.delete(fn);},
      claimStartup:async()=>{if(claims)return false;claims++;return true;},
    }});
  }
  const result=window.__introQa={timeOrigin:performance.timeOrigin,states:[],gaps:[],windows:[],reveals:0,
    readyAt:null,claims:null,decorated:null,maxBackdropOnlyGap:0,earlyFocus:false,
    light:{samples:0,feedAt:null,forkAt:null,iconAt:null,maxEndpointError:0,breath:{upper:[],lower:[]}},prism:[]};
  window.addEventListener("campus-startup-revealed",()=>{
    result.reveals++;result.readyAt=performance.now();
    // This is test instrumentation; no credentials are read.
    result.claims=useBridge?claims:null;
  });
  const style=x=>x?getComputedStyle(x):null;
  const measured=()=>{
    const live=document.querySelector("#campus-content");
    const composer=document.querySelector(".campus-chat-composer");
    const layer=document.querySelector("#campus-startup");
    const mark=document.querySelector("#campus-startup-logo");
    const realMark=document.querySelector(".campus-chat-welcome .logo");
    const bound=x=>{
      const r=x?.getBoundingClientRect();return r?{x:r.x+r.width/2,y:r.y+r.height/2,width:r.width,height:r.height}:null;
    };
    return {shell:style(live)?.visibility||null,composer:style(composer)?.opacity||null,
      layer:style(layer)?.opacity||null,mark:bound(mark),land:bound(realMark),
      active:document.activeElement?.tagName||null,route:location.hash,
      width:document.documentElement.clientWidth,docWidth:document.documentElement.scrollWidth,
      ownsInert:live?.inert??null};
  };
  let prior,priorFrame=performance.now(),lastMeasured=-200;
  function tick(ts){
    const content=document.querySelector("#campus-content");
    const phase=content?.dataset.startupPhase||"before";
    if(phase!==prior){
      prior=phase;result.states.push({phase,t:ts,...measured()});
    }
    if(phase==="playing"||phase==="transition"){
      result.gaps.push(ts-priorFrame);
      const active=document.activeElement;
      if(active&&active!==document.body&&content?.contains(active))result.earlyFocus=true;
    }
    if(phase==="transition"){
      const light=document.querySelector("#campus-composer-light[data-running=true]");
      const send=document.querySelector("#campus-chat-send");
      if(light&&send&&content.dataset.composerHandoff==="live"){
        const q=result.light, halo=light.querySelector(".trunk-core"),upper=light.querySelector(".fork-core.upper"),lower=light.querySelector(".fork-core.lower");
        const icon=document.querySelector("#campus-chat-send-motion");
        q.samples++;
        if(q.feedAt===null&&+getComputedStyle(halo).opacity>.16)q.feedAt=ts;
        if(q.forkAt===null&&+getComputedStyle(upper).opacity>.16&&+getComputedStyle(lower).opacity>.16)q.forkAt=ts;
        if(q.iconAt===null&&Number.parseFloat(getComputedStyle(icon).scale)>1.015)q.iconAt=ts;
        for(const [name,core] of [["upper",upper],["lower",lower]]){
          const ink=getComputedStyle(core);
          if(+ink.opacity<.12)continue;
          const haloStyle=getComputedStyle(light.querySelector(".fork-halo."+name));
          const pathProgress=Math.min(.997,Math.max(.018,(8-Number.parseFloat(ink.strokeDashoffset))/100));
          const total=core.getTotalLength(), matrix=core.getScreenCTM();
          if(!matrix||!total)continue;
          const p=core.getPointAtLength(total*pathProgress).matrixTransform(matrix);
          const p1=core.getPointAtLength(Math.min(total,total*pathProgress+1.7)).matrixTransform(matrix);
          const norm=Math.hypot(p1.y-p.y,p1.x-p.x)||1;
          q.breath[name].push({t:ts,halo:+Number.parseFloat(haloStyle.strokeWidth).toFixed(2),
            alpha:+Number.parseFloat(haloStyle.strokeOpacity).toFixed(3),core:+Number.parseFloat(ink.strokeWidth).toFixed(2),
            coreAlpha:+Number.parseFloat(ink.strokeOpacity).toFixed(3),opacity:+ink.opacity,
            x:p.x,y:p.y,nx:(p1.y-p.y)/norm,ny:-(p1.x-p.x)/norm,width:innerWidth,height:innerHeight,progress:pathProgress});
        }
        if(q.samples%8===1){
          const r=send.getBoundingClientRect();
          for(const leg of [upper,lower]){
            const point=leg.getPointAtLength(leg.getTotalLength()).matrixTransform(leg.getScreenCTM());
            q.maxEndpointError=Math.max(q.maxEndpointError,Math.hypot(point.x-r.x-r.width/2,point.y-r.y-r.height/2));
          }
        }
      }
    }
    if(phase==="transition"){
      const prism=document.querySelector("#campus-refraction"),front=prism?.querySelector("[data-refraction-front]");
      const send=document.querySelector("#campus-chat-send");
      if(prism&&front&&send&&getComputedStyle(prism).display!=="none"){
        const box=send.getBoundingClientRect(), value=getComputedStyle(front).transform;
        const x=+prism.dataset.originX,y=+prism.dataset.originY;
        result.prism.push({t:ts,x,y,angle:+prism.dataset.angle,direction:prism.dataset.direction,
          front:value==="none"?0:new DOMMatrixReadOnly(value).m41,
          glint:+getComputedStyle(prism.querySelector(".refraction__facet")).opacity,
          centerError:Math.hypot(x-box.left-box.width/2,y-box.top-box.height/2),width:innerWidth,height:innerHeight});
      }
    }
    if(ts-lastMeasured>95&&["playing","transition","revealed"].includes(phase)){
      lastMeasured=ts;result.windows.push({t:ts,phase,...measured()});
    }
    priorFrame=ts;
    if(!result.readyAt||ts-result.readyAt<1450)requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}
async function snapshot(s){
  const {data}=await s.send("Page.captureScreenshot",{format:"png",fromSurface:true});
  return Buffer.from(data,"base64");
}
async function attachFrames(s,options={}){
  const frames=[];
  let open=true, failure=null;
  s.on("Page.screencastFrame",event=>{
    if(open&&frames.length<260){
      const clock=event.metadata.timestamp??Date.now()/1000;
      frames.push({clock,meta:event.metadata,image:Buffer.from(event.data,"base64")});
    }
    void s.send("Page.screencastFrameAck",{sessionId:event.sessionId}).catch(()=>{if(open)failure="ack";});
  });
  await s.send("Page.startScreencast",{format:"jpeg",quality:82,maxWidth:1000,maxHeight:1000,everyNthFrame:1,...options});
  return async ()=>{
    open=false;
    await s.send("Page.stopScreencast").catch(()=>{});
    if(failure)throw Error("Could not acknowledge observation frames");
    return frames;
  };
}
function comparePixels(previous,bytes){
  const {data,width,height}=jpeg.decode(bytes,{useTArray:true});
  const step=Math.max(1,Math.floor(Math.min(width,height)/52));
  const samples=[],ls=[],tones=new Set();let white=0;
  for(let y=4;y<height-4;y+=step)for(let x=4;x<width-4;x+=step){
    const i=4*(y*width+x), r=data[i],g=data[i+1],b=data[i+2];
    const l=Math.round((r*3+g*6+b)/10);
    samples.push([r,g,b]);ls.push(l);tones.add([r>>5,g>>5,b>>5].join(","));if(Math.min(r,g,b)>=249)white++;
  }
  const varied=ls.filter(l=>l<202).length/ls.length;
  const avg=ls.reduce((a,b)=>a+b,0)/ls.length;
  let moving=null;
  if(previous?.length===samples.length)
    moving=samples.filter(([r,g,b],i)=>Math.abs(r-previous[i][0])+Math.abs(g-previous[i][1])+Math.abs(b-previous[i][2])>=19).length/samples.length;
  return {samples,width,height,tones:tones.size,varied:Math.round(varied*1000)/10,
    avg:Math.round(avg*10)/10,white:Math.round(white/ls.length*1000)/10,moving:moving===null?null:Math.round(moving*1000)/10};
}
function measuredBreath(probe,transfer){
  const peaks={}, summary={};
  for(const [name,rows] of Object.entries(probe.light.breath)){
    assert.ok(rows.length>22,name+" breathing frames in the live renderer");
    const peak=rows.reduce((a,b)=>a.halo>b.halo?a:b);
    const rise=rows.filter(v=>v.t<=peak.t),after=rows.filter(v=>v.t>peak.t);
    const min=rise[0],fall=after.at(-1);
    const mid=rise.reduce((a,b)=>Math.abs(a.halo-9)<Math.abs(b.halo-9)?a:b);
    assert.ok(min.halo<5&&mid.halo>=6&&mid.halo<=11&&peak.halo>=13.15&&fall?.halo<=peak.halo*.64,
      name+" physical halo min/mid/peak/exhale: "+JSON.stringify([min.halo,mid.halo,peak.halo,fall?.halo]));
    assert.ok(min.alpha<.17&&peak.alpha>=.34&&fall.alpha<.25&&fall.alpha*fall.opacity<.18&&peak.core>2.6&&peak.coreAlpha>.94,
      name+" alpha modulation plus a stable core highlight");
    assert.ok(peak.progress>.72&&peak.t<probe.light.iconAt,name+" peaks near the real convergence, before the send feedback");
    assert.ok(rise.every((r,i)=>i===0||r.halo+.15>=rise[i-1].halo)&&after.every((r,i)=>i===0||r.halo-.15<=after[i-1].halo),
      name+" envelope swells once and then expires, no flashing");
    peaks[name]=peak.t;
    summary[name]=Object.fromEntries(Object.entries({minimum:min,mid,peak,exhale:fall})
      .map(([k,v])=>[k,{...v,transferMs:Math.round(v.t-transfer.t),visibleAlpha:+(v.opacity*v.alpha).toFixed(3)}]));
  }
  const stagger=Math.round(peaks.lower-peaks.upper);
  assert.ok(stagger>=10&&stagger<=43,"Distinct, gently staggered peaks: "+stagger+"ms");
  return {stagger,branches:summary};
}
function pixelFootprint(frame,row){
  const {data,width,height}=jpeg.decode(frame.bytes,{useTArray:true});
  const sx=width/row.width, sy=height/row.height;
  const envelope=[],surround=[];
  for(const k of [3,4,5,6,7,9,11])for(const sides of [-1,1])for(const tangent of [-2,0,2]){
    const x=Math.round((row.x+row.nx*k*sides-row.ny*tangent)*sx);
    const y=Math.round((row.y+row.ny*k*sides+row.nx*tangent)*sy);
    if(x<0||y<0||x>=width||y>=height)continue;
    const i=(y*width+x)*4;
    (k<8?envelope:surround).push((data[i+1]+data[i+2])*.5-data[i]);
  }
  return envelope.length&&surround.length?+((envelope.reduce((a,b)=>a+b,0)/envelope.length)
    -(surround.reduce((a,b)=>a+b,0)/surround.length)).toFixed(2):null;
}
function refractionTint(frame,prism){
  const {data,width,height}=jpeg.decode(frame.bytes,{useTArray:true});
  const sx=width/prism.width,sy=height/prism.height,angle=prism.angle*Math.PI/180;
  const nx=Math.cos(angle),ny=Math.sin(angle);
  const bands=[[],[],[]],step=Math.max(2,Math.floor(width/165));
  for(let y=2;y<height-2;y+=step)for(let x=2;x<width-2;x+=step){
    const projected=(x/sx-prism.x)*nx+(y/sy-prism.y)*ny-prism.front;
    const band=(projected>-23&&projected<20)?0:(projected>-102&&projected<-65)?1:
      (projected>66&&projected<107)?2:-1;
    if(band<0)continue;
    const i=(y*width+x)*4;
    bands[band].push(data[i+2]-data[i]);
  }
  const v=bands.map(a=>a.length>20?a.reduce((sum,x)=>sum+x,0)/a.length:null);
  return v.every(x=>x!==null)?+(v[0]-Math.max(v[1],v[2])).toFixed(2):null;
}
function measuredRefraction(probe,transfer,mapped,compositorSamples,breath){
  const rows=probe.prism;
  assert.ok(rows.length>35,"One painted full-window prism pass");
  const portrait=rows[0].height>rows[0].width*1.10;
  assert.ok(rows.every(q=>q.direction===(portrait?"up":"diagonal")&&q.angle===(portrait?90:36)&&q.centerError<1.6),
    "Prism normal and origin track real screen and send button");
  const first=rows[0],last=rows.at(-1);
  assert.ok(first.front>80&&last.front<-135&&rows.every((v,i)=>i===0||v.front<=rows[i-1].front+1),
    "A single ongoing sweep, starting beyond the far edge and finishing beyond the opposite edge");
  const theta=last.angle*Math.PI/180;
  const edge=Math.min(...[[0,0],[last.width,0],[0,last.height],[last.width,last.height]]
    .map(([x,y])=>(x-last.x)*Math.cos(theta)+(y-last.y)*Math.sin(theta)));
  const clearance=edge-last.front-40;
  assert.ok(clearance>12,"Last measured frame already clears the entire viewport including the feather");
  const pass=rows.reduce((a,b)=>Math.abs(a.front)<Math.abs(b.front)?a:b);
  assert.ok(Math.abs(pass.front)<33&&Math.abs(pass.t-breath.branches.lower.peak.t)<65&&pass.glint>.5,
    "Visible prism front passes the real send button at the second breath peak");
  const paints=rows.filter(v=>v.glint>.48&&v.front<62&&v.front>last.front*.72)
    .filter((_,i)=>i%2===0).map(frame=>{
      const nearest=mapped.reduce((a,b)=>Math.abs(a.t-frame.t)<Math.abs(b.t-frame.t)?a:b);
      return {time:Math.round(frame.t-transfer.t),tint:refractionTint(nearest,frame),frame:mapped.indexOf(nearest)};
    });
  const color=paints.reduce((best,v)=>v.tint===null?best:(best===null||v.tint>best.tint?v:best),null);
  assert.ok(color&&color.tint>3.8,"The recorded UI contains a distinct diagonal or bottom-up colored front: "+JSON.stringify(paints));
  const swept=compositorSamples.filter(v=>v.phase==="transition");
  assert.ok(swept.every((f,i)=>f.white<72&&(i===0||Math.abs(f.avg-swept[i-1].avg)<21)),
    "No whole-field pale flash or abrupt dark flash during the wipe");
  return {direction:first.direction,origin:{x:first.x,y:first.y},frontStart:first.front,frontEnd:last.front,
    centerCrossMs:Math.round(pass.t-transfer.t),centerGapPx:+Math.abs(pass.front).toFixed(2),clearancePx:+clearance.toFixed(2),
    centerPeakOffsetMs:Math.round(pass.t-breath.branches.lower.peak.t),
    bestColorSample:color,maxWhitePct:Math.max(...swept.map(f=>f.white)),processedFrames:swept.length};
}
function verifyCapture(frames,probe,dir,mobile=false){
  const states=probe.states;
  const first=states.find(x=>["playing","static"].includes(x.phase));
  const transfer=states.find(x=>x.phase==="transition"), done=states.find(x=>x.phase==="revealed");
  assert.ok(first&&done,"Genuine intro playing and reveal, not bypass");
  assert.equal(probe.earlyFocus,false,"Non-startup control focused while shell inert");
  assert.equal(done.ownsInert,false);
  assert.ok(done.docWidth<=done.width+1,"No horizontal overflow");
  let previous=null;
  if(expectComposerLight){
    const l=probe.light;
    assert.ok(l.samples>8&&l.feedAt&&l.forkAt&&l.iconAt,"Actual feed, two fork paths and live send icon were sampled");
    assert.ok(l.feedAt<l.forkAt&&l.forkAt<l.iconAt&&l.iconAt<probe.readyAt,"Light reaches the real control before interaction unlocks: "+JSON.stringify({light:l,readyAt:probe.readyAt}));
    assert.ok(l.maxEndpointError<1.6,"Both paths end within 1.6px of the actual send button");
  }
  const mapped=frames.map((f,i)=>{
    const t=f.clock*1000-probe.timeOrigin;
    const pn=states.filter(x=>x.t<=t+14).at(-1)?.phase||"before";
    return {i,t,pn,bytes:f.image};
  }).filter(f=>f.t>first.t-22&&f.t<done.t+420);
  const measured=[];
  for(const f of mapped){
    const p=comparePixels(previous,f.bytes);previous=p.samples;
    const {samples,...rest}=p;measured.push({t:Math.round(f.t),phase:f.pn,...rest});
  }
  const active=measured.filter(f=>f.phase==="playing"||f.phase==="transition");
  assert.ok(active.length>=3,"Visible native painted motion (not just a CSS flag)");
  assert.ok(active.some(f=>f.moving>0.2),"Actual surface pixel changes");
  if(transfer){
    const hand=active.filter(x=>x.phase==="transition");
    assert.ok(hand.length>=3&&hand.some(f=>f.moving>1),"Measured live handoff frames");
    if(current){
      assert.ok(hand.some(f=>f.varied>0.3&&f.tones>=6),"No blank handoff, scene and shell compose visibly");
      assert.ok(hand.every(f=>f.avg>113),"No abrupt all-dark strobe/blank during handoff");
      const targets=probe.windows.filter(x=>x.phase==="transition"&&x.mark&&x.land);
      if(targets.length>1){
        const d=([a,b])=>Math.hypot(a.x-b.x,a.y-b.y);
        assert.ok(d([targets.at(-1).mark,targets.at(-1).land])<d([targets[0].mark,targets[0].land])+2,
          "Brand travels toward real homepage landmark");
      }
    }
  }
  fs.mkdirSync(dir,{recursive:true});const files=[];
  for(const f of mapped){
    const name="frame-"+String(files.length+1).padStart(3,"0")+".jpg";
    fs.writeFileSync(path.join(dir,name),f.bytes);
    files.push({file:name,t:f.t-first.t,phase:f.pn});
  }
  const gaps=active.slice(1).map((r,i)=>r.t-active[i].t);
  let breath,refraction;
  if(expectBreathing){
    breath=measuredBreath(probe,transfer);
    for(const readings of Object.values(breath.branches)){
      for(const sample of Object.values(readings)){
        const nearest=mapped.reduce((a,b)=>Math.abs(a.t-sample.t)<Math.abs(b.t-sample.t)?a:b);
        const index=mapped.indexOf(nearest);
        sample.image=files[index].file;
        sample.paintDeltaMs=Math.round(nearest.t-sample.t);
        sample.colorFootprint=pixelFootprint(nearest,sample);
      }
    }
    refraction=measuredRefraction(probe,transfer,mapped,measured,breath);
  }
  const {breath:rawBreathing,...light} = probe.light;
  const summary={mobile,phaseStartMs:Math.round(first.t),visibleIntroMs:Math.round(done.t-first.t),
    transferMs:transfer?Math.round(done.t-transfer.t):null,observedFrames:active.length,
    capturedIntervalMedianMs:q(gaps,.5),capturedIntervalP95Ms:q(gaps,.95),
    rafMedianMs:q(probe.gaps.slice(1),.5),rafP95Ms:q(probe.gaps.slice(1),.95),
    changedFrames:active.filter(f=>f.moving>.2).length,largestSampledPixelChangePct:Math.max(...active.map(f=>f.moving||0)),
    frames:files,states,windows:probe.windows,light,breath,refraction};
  fs.writeFileSync(path.join(dir,"frames.json"),JSON.stringify(summary,null,2)+"\n");
  return {...summary,frames:undefined,windows:undefined};
}
function serve(){
  const mime={".html":"text/html;charset=utf-8",".js":"text/javascript;charset=utf-8",".css":"text/css;charset=utf-8",
    ".woff2":"font/woff2",".png":"image/png",".svg":"image/svg+xml",".webmanifest":"application/manifest+json",
    ".ico":"image/x-icon"};
  const server=http.createServer((request,response)=>{
    if(!["GET","HEAD"].includes(request.method)){response.writeHead(405).end();return;}
    try{
      const req=new URL(request.url,"http://127.0.0.1");
      const file=path.resolve(renderer,"."+decodeURIComponent(req.pathname));
      const type=mime[path.extname(file)];
      if(!type||!file.startsWith(renderer+path.sep)||!fs.statSync(file).isFile()){response.writeHead(404).end();return;}
      response.writeHead(200,{"content-type":type,"cache-control":"no-store"});
      if(request.method==="HEAD")response.end();else fs.createReadStream(file).pipe(response);
    }catch{response.writeHead(404).end();}
  });
  server.listen(0,"127.0.0.1");return server;
}
async function mobileProfiles(){
  assert.ok(chrome&&fs.existsSync(chrome),"Named Chrome executable for Playwright");
  const server=serve();
  await once(server,"listening");
  const url="http://127.0.0.1:"+server.address().port+"/desktop.html";
  const browser=await chromium.launch({executablePath:chrome,headless:true,
    args:["--disable-background-networking","--disable-component-update","--no-default-browser-check"]});
  try{
    const profiles=[["mobile-360",360,780,2,true],["mobile-390",390,844,3,true],["mobile-landscape",844,390,2,true]];
    const tested=[];
    for(const [name,width,height,dpr,touch] of profiles){
      const context=await browser.newContext({viewport:{width,height},isMobile:true,hasTouch:touch,
        deviceScaleFactor:dpr,colorScheme:"light",reducedMotion:"no-preference",serviceWorkers:"block"});
      let foreign=0;
      await context.route("**/*",route=>{
        if(new URL(route.request().url()).origin!==new URL(url).origin){foreign++;return route.abort();}
        return route.continue();
      });
      await context.addInitScript(pageProbe,true);
      const page=await context.newPage();
      const dev=await context.newCDPSession(page);
      const collect=await attachFrames(dev,{maxWidth:width,maxHeight:height});
      try{
        await page.goto(url,{waitUntil:"domcontentloaded"});
        await page.locator("#campus-content[data-startup-ready=true]").waitFor();
        await sleep(245);
        const frames=await collect();
        const p=await page.evaluate(()=>window.__introQa);
        assert.equal(p.claims,1);assert.equal(p.reveals,1);
        assert.equal(foreign,0);
        const viewport=await page.evaluate(()=>({width:innerWidth,height:innerHeight,dpr:devicePixelRatio,c:document.documentElement.scrollWidth,
          coarse:matchMedia("(pointer:coarse)").matches,noHover:matchMedia("(hover:none)").matches}));
        assert.ok(viewport.c<=width+1&&viewport.coarse&&viewport.noHover);
        const dir=path.join(dest,name);const data=verifyCapture(frames,p,dir,true);
        fs.writeFileSync(path.join(dir,"final.png"),await snapshot(dev));
        assert.equal(await page.locator("#campus-startup").count(),0);
        const heading=page.locator(".campus-chat-welcome h2");
        assert.ok(await heading.isVisible());
        if(width<700){
          const toggle=page.locator("#campus-chat-sidebar-toggle");
          await toggle.tap();assert.equal(await toggle.getAttribute("aria-expanded"),"true");
          await page.locator("#campus-chat-sidebar-close").tap();assert.equal(await toggle.getAttribute("aria-expanded"),"false");
        }
        assert.equal(await page.locator("#campus-startup").count(),0);
        tested.push({profile:name,viewport,...data});
      }finally{await context.close();}
    }
    const context=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:2,reducedMotion:"reduce"});
    await context.addInitScript(pageProbe,true);
    const page=await context.newPage();
    await page.goto(url,{waitUntil:"domcontentloaded"});
    await page.locator("#campus-content[data-startup-ready=true]").waitFor();
    const reduced=await page.evaluate(()=>({result:document.querySelector("#campus-content").dataset.startupResult, ...window.__introQa}));
    assert.equal(reduced.result,"reduced");assert.ok(reduced.states.find(x=>x.phase==="static"));
    assert.ok(!reduced.states.some(x=>["playing","transition"].includes(x.phase)));
    assert.ok(reduced.readyAt-reduced.states.find(x=>x.phase==="static").t<440);
    await context.close();
    assert.equal(reduced.light.samples,0,"Reduced motion does not play the light paths");
    assert.deepEqual(reduced.prism,[],"Reduced motion never draws a refraction mask");
    let skipped=null, flipped=null, fallback=null, resized=null;
    if(current){
      const touch=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:2});
      await touch.addInitScript(pageProbe,true);
      const tab=await touch.newPage();
      await tab.goto(url,{waitUntil:"domcontentloaded"});
      await tab.getByRole("button",{name:/\u8df3\u8fc7\u5f00\u573a/}).tap({timeout:1700});
      await tab.locator("#campus-content[data-startup-result=skipped]").waitFor();
      assert.equal(await tab.locator("#campus-startup").count(),0);
      skipped=await tab.evaluate(()=>window.__introQa.reveals);
      assert.equal(skipped,1);
      const toggle=await touch.newPage();
      await toggle.goto(url,{waitUntil:"domcontentloaded"});
      await toggle.locator("#campus-content[data-startup-phase=playing]").waitFor({state:"attached",timeout:2500});
      await toggle.emulateMedia({reducedMotion:"reduce"});
      await toggle.locator("#campus-content[data-startup-ready=true]").waitFor();
      flipped=await toggle.locator("#campus-content").getAttribute("data-startup-result");
      assert.equal(flipped,"reduced");
      if(expectComposerLight){
        const resize=await touch.newPage();
        await resize.goto(url,{waitUntil:"domcontentloaded"});
        await resize.locator("#campus-composer-light[data-running=true]").waitFor({state:"attached",timeout:2700});
        await resize.setViewportSize({width:414,height:650});
        await resize.locator("#campus-content[data-startup-ready=true]").waitFor();
        resized=await resize.locator("#campus-content").getAttribute("data-startup-result");
        assert.equal(resized,"skipped","Resizing during the measured handoff safely cancels the stale path");
        assert.equal(await resize.locator("#campus-composer-light").count(),0);
        assert.equal(await resize.locator("#campus-refraction").count(),0);
      }
      await touch.close();
      const noBridge=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:2});
      const fallbackPage=await noBridge.newPage();
      await fallbackPage.goto(url,{waitUntil:"domcontentloaded"});
      await fallbackPage.locator("#campus-content[data-startup-ready=true]").waitFor();
      fallback=await fallbackPage.locator("#campus-content").getAttribute("data-startup-result");
      assert.equal(fallback,"skipped","No native bridge does not leave the homepage blocked");
      await noBridge.close();
    }
    return {profile:"Windows Chrome / Playwright touch and DPR emulation, not real phone OS",tested,
      reduced:{result:reduced.result,staticMs:Math.round(reduced.readyAt-reduced.states.find(x=>x.phase==="static").t)},
      skipped,flipped,fallback,resized};
  }finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
}
async function native(name){
  const base=fs.mkdtempSync(path.join(os.tmpdir(),"guet-motion-nonce-"));
  const port=await waitPort();
  const env={...process.env,TEMP:base,TMP:base};
  for(const n of Object.keys(env))if(/^(GUET_CAMPUS_|NODE_OPTIONS|NODE_EXTRA_CA_CERTS|NODE_TLS_REJECT_UNAUTHORIZED|ELECTRON_|HTTPS?_PROXY|ALL_PROXY)/i.test(n))delete env[n];
  env.GUET_CAMPUS_EXPECT_MODE="synthetic-school";
  env.GUET_CAMPUS_QA_BACKGROUND="1";
  const launch=spawn(exe,["--remote-debugging-port="+port,"--remote-debugging-address=127.0.0.1"],{
    env,cwd:path.dirname(exe),stdio:"ignore",windowsHide:true,
  });
  let browser,ended=false,err=null;
  launch.on("exit",()=>{ended=true;});launch.on("error",e=>{err=e;});
  try{
    const endpoint="http://127.0.0.1:"+port;
    await wait(async()=>{
      if(err||ended)throw err||Error("Packaged test application exited");
      try{return (await fetch(endpoint+"/json/version",{signal:AbortSignal.timeout(210)})).ok;}
      catch{return false;}
    },"test-owned Electron CDP");
    browser=await chromium.connectOverCDP(endpoint,{timeout:3500});
    const context=browser.contexts()[0];
    const page=context.pages()[0]||await context.waitForEvent("page",{timeout:4000});
    const dev=await context.newCDPSession(page);
    await dev.send("Emulation.setFocusEmulationEnabled",{enabled:true});
    const collect=await attachFrames(dev);
    await dev.send("Runtime.evaluate",{expression:"("+pageProbe.toString()+")(false)",
      returnByValue:true,awaitPromise:false}).catch(()=>{});
    await page.locator("#campus-content[data-startup-ready=true]").waitFor({timeout:4500});
    await sleep(275);
    const frames=await collect();
    const telemetry=await page.evaluate(()=>window.__introQa);
    assert.ok(telemetry,"Actual startup observation installed");
    const finalDir=path.join(dest,name);
    const recorded=verifyCapture(frames,telemetry,finalDir);
    fs.writeFileSync(path.join(finalDir,"final.png"),await snapshot(dev));
    assert.equal(await page.locator("#campus-chat-question").isDisabled(),true,"No unconfigured outbound query");
    // Reload the same native process: claim cannot succeed again.
    await page.reload({waitUntil:"domcontentloaded"});
    await page.locator("#campus-content[data-startup-ready=true]").waitFor();
    assert.equal(await page.locator("#campus-content").getAttribute("data-startup-result"),"skipped");
    return {...recorded,oneIntroPerProcess:true};
  }finally{
    if(browser)await browser.close().catch(()=>{});
    if(!ended){
      await Promise.race([once(launch,"exit").catch(()=>{}),new Promise(resolve=>{launch.kill();setTimeout(resolve,3250);})]);
    }
    const check=fs.realpathSync(base);
    if(path.dirname(check).toLowerCase()===fs.realpathSync(os.tmpdir()).toLowerCase()&&path.basename(check).startsWith("guet-motion-nonce-"))
      fs.rmSync(check,{recursive:true,maxRetries:5,retryDelay:120,force:true});
  }
}
async function main(){
  assert.equal(process.platform,"win32");
  const plan=process.env.GUET_INTRO_TEST||"all";
  const result={mode,actualUserProfileUsed:false,realServiceRequests:0};
  if(plan!=="mobile")result.native=[await native("windows-first"),await native("windows-reopened")];
  if(plan!=="native")result.mobile=await mobileProfiles();
  fs.writeFileSync(path.join(dest,"RESULTS-"+plan+".json"),JSON.stringify(result,null,2)+"\n");
  console.log(JSON.stringify(result));
}
main().catch(error=>{console.error(error.stack);process.exitCode=1;});
