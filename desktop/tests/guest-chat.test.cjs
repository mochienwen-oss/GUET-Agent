"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const {createCampusClient} = require("../src/campus-client.cjs");

const origin = "https://127.0.0.1:15110";
const options = {
  fullBackend:true, localRegulations:true, dashscopeProbe:false, dashscopeLive:false,
  directSend:false, serviceOrigin:origin, expectedMode:"real-school",
};
const health = {
  mode:"real-school", model:false, rag:true, schedule:true,
  school_auth:true, service:"guet-full-desktop-v1", status:"ok",
};

test("guest requests use configured TLS and the composer header, never auth or arbitrary response fields", async () => {
  const seen = [];
  let answer = {text:"Public answer",regulation_cards:[{
    title:"Policy",text:"A𠀀B",heading_path:["Section"],highlights:[{start:1,end:2,text:"𠀀"}],
  }]};
  const client = createCampusClient({...options, fetchImpl:async (url, init) => {
    seen.push([url, init]);
    return Response.json(url.endsWith("/health") ? health : answer);
  }});
  try {
    assert.equal((await client.status()).guestChatAvailable, true);
    assert.deepEqual(await client.guestChat({message:"question"}), answer);
    const [url, init] = seen.at(-1);
    assert.equal(url, origin + "/api/campus/guest-chat");
    assert.equal(init.method, "POST");
    assert.equal(init.credentials, "omit");
    assert.equal(init.cache, "no-store");
    assert.equal(init.headers["X-GUET-Guest-Composer"], "v1");
    assert.equal(init.headers.cookie, undefined);
    assert.equal(init.headers["x-csrf-token"], undefined);
    assert.deepEqual(JSON.parse(init.body), {message:"question"});
    const before = seen.length;
    await assert.rejects(client.guestChat({message:"𠀀".repeat(241)}), {code:"invalid_input"});
    await assert.rejects(client.guestChat({message:"q",token:"fake"}), {code:"invalid_input"});
    await assert.rejects(client.guestChat({message:"q",previousReply:"obsolete"}), {code:"invalid_input"});
    assert.equal(seen.length, before);
    answer = {text:"fallback",fallback:true,privateRows:[]};
    await assert.rejects(client.guestChat({message:"q"}), {code:"invalid_service_response"});
  } finally { client.dispose(); }
  const disabled = createCampusClient({...options,serviceOrigin:"https://example.com:15110",
    fetchImpl:async () => assert.fail("unexpected network request")});
  try {
    await assert.rejects(disabled.guestChat({message:"q"}), {code:"service_unavailable"});
  } finally { disabled.dispose(); }
});

test("guest requests reject bursts and stop on renderer abandonment", async () => {
  let released;
  let gate = new Promise(resolve => { released = resolve; });
  const answer = {text:"scope notice"};
  const client = createCampusClient({...options, fetchImpl:async url => {
    if (url.endsWith("/health")) return Response.json(health);
    await gate;
    return Response.json(answer);
  }});
  try {
    const first = client.guestChat({message:"one"});
    await assert.rejects(client.guestChat({message:"two"}), {code:"rate_limited"});
    released();
    assert.deepEqual(await first, answer);
    gate = new Promise(resolve => { released = resolve; });
    const next = client.guestChat({message:"three"});
    client.abandonRenderer();
    released();
    await assert.rejects(next, {code:"cancelled"});
  } finally { client.dispose(); }
});

test("cold guest lookup survives 22 seconds and still times out at sixty", async t => {
  let started, complete;
  let pending = new Promise(resolve => { started = resolve; });
  const client = createCampusClient({...options, timeoutMs:15000, fetchImpl:async (url, init) => {
    if (url.endsWith("/health")) return Response.json(health);
    return await new Promise((resolve, reject) => {
      complete = resolve;
      init.signal.addEventListener("abort", () => reject(new Error("aborted")), {once:true});
      started(init.signal);
    });
  }});
  try {
    await client.status();
    t.mock.timers.enable({apis:["setTimeout"]});
    const first = client.guestChat({message:"cold policy"});
    const firstSignal = await pending;
    t.mock.timers.tick(22000);
    assert.equal(firstSignal.aborted, false);
    complete(Response.json({text:"public evidence"}));
    assert.deepEqual(await first, {text:"public evidence"});

    pending = new Promise(resolve => { started = resolve; });
    const second = client.guestChat({message:"blocked retrieval"});
    const failure = assert.rejects(second, {code:"timeout"});
    const secondSignal = await pending;
    t.mock.timers.tick(59999);
    assert.equal(secondSignal.aborted, false);
    t.mock.timers.tick(1);
    assert.equal(secondSignal.aborted, true);
    await failure;
  } finally { client.dispose(); }
});

test("preload accepts a trusted click or Enter once, only for the pinned guest draft", async () => {
  const handlers = {}, exposed = {}, ipc = [];
  const button = {contains:() => true}, field = {value:"question"};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../src/preload.cjs"),"utf8"), {
    navigator:{userActivation:{isActive:true}},
    document:{getElementById:id => id.endsWith("send") ? button : field},
    addEventListener:(name,handler) => { handlers[name] = handler; },
    setTimeout:() => {},
    require:() => ({
      contextBridge:{exposeInMainWorld:(name,value) => { exposed[name] = value; }},
      ipcRenderer:{invoke:(...args) => { ipc.push(args); return Promise.resolve({ok:true}); }},
    }),
  });
  const send = (message="question") => exposed.guetCampus.request("guestChat",{message});
  const click = (isTrusted=true) => handlers.click({type:"click",isTrusted,button:0,target:button});
  assert.equal((await send()).error.code, "user_activation_required");
  click(false);
  assert.equal((await send()).error.code, "user_activation_required");
  click();
  assert.equal((await send("changed")).error.code, "user_activation_required");
  click();
  assert.equal((await send()).ok, true);
  assert.equal((await send()).error.code, "user_activation_required");
  handlers.keydown({type:"keydown",target:field,key:"Enter",isTrusted:true});
  assert.equal((await send()).ok, true);
  assert.equal(ipc.length, 2);
});

const streamId = "8544999d-28c3-4c6f-b8fd-2ff4d41dea82";
const requested = {streamId,message:"guest question"};
const guestSequence = (frames, done=true) => frames.map(frame=>"data: "+JSON.stringify(frame)+"\n\n").join("")+(done?"data: [DONE]\n\n":"");
const guestSse = text => {
  const data = new TextEncoder().encode(text);
  let position = 0;
  return new Response(new ReadableStream({pull(controller){
    if(position>=data.length){controller.close();return;}
    controller.enqueue(data.slice(position,position+=5));
  }}),{headers:{"Content-Type":"text/event-stream; charset=utf-8"}});
};

test("guest stream sends observable phases without cookies, validates exact result/spans and terminal marker", async () => {
  const seen=[], requests=[];
  const result={text:"A𠀀 B",answer_highlights:[{start:1,end:2,text:"𠀀",source:"must not leak"}],
    regulations_status:"ok",regulation_cards:[{title:"Policy",text:"A𠀀 B",heading_path:["Section"],highlights:[],rank_group:"related"}]};
  const client=createCampusClient({...options, fetchImpl:async (url, init)=>{
    requests.push([url,init]);
    if(url.endsWith("/health"))return Response.json(health);
    return guestSse(guestSequence([{status:"Looking up"},{delta:"A𠀀"},{delta:" "},{delta:"B"},{result}]));
  }});
  try {
    const receipt=await client.request("guestChatStream",requested,e=>seen.push(e));
    const [url,init]=requests.at(-1);
    assert.equal(url,origin+"/api/campus/guest-chat/stream");
    assert.equal(init.headers.accept,"text/event-stream");
    assert.equal(init.headers["X-GUET-Guest-Composer"],"v1");
    assert.equal(init.headers.cookie,undefined);
    assert.equal(init.headers["x-csrf-token"],undefined);
    assert.deepEqual(JSON.parse(init.body),{message:requested.message});
    assert.deepEqual(seen.map(event=>event.kind),["guest_status","delta","delta","delta","guest_result","guest_done"]);
    assert(seen.every(e=>e.streamId===streamId));
    assert.equal(seen[0].text,"Looking up");
    assert.equal(seen[2].text," ");
    assert.deepEqual(seen.at(-2).result,{...result,answer_highlights:[{start:1,end:2,text:"𠀀"}]});
    assert.deepEqual(receipt,{completed:true,result:seen.at(-2).result});
  } finally {client.dispose();}
});

test("guest stream rejects missing/trailing terminal, mixed frame fields, incorrect or missing result without committing",async()=>{
  for(const [frames,done] of [
    [[{delta:"hello"},{result:{text:"not hello"}}],true],
    [[{delta:"hello"},{result:{text:"hello"}}],false],
    [[{delta:"hello"},{result:{text:"hello"}},{status:"later"}],true],
    [[{delta:"hello",status:"mixed"}],true],
    [[{delta:"hello"}],true],
    [[{result:{text:"hello"}}],true],
  ]){
    const seen=[];
    const client=createCampusClient({...options,fetchImpl:async url=>url.endsWith("/health")?
      Response.json(health):guestSse(guestSequence(frames,done))});
    try{
      await assert.rejects(client.guestChatStream(requested,event=>seen.push(event)),{code:"invalid_service_response"});
      assert(seen.every(event=>event.kind!=="guest_result"&&event.kind!=="guest_done"));
    }finally{client.dispose();}
  }
});

test("guest stream shares guest limiter, validates UUIDs, cancels only its own request",async()=>{
  const seen=[];
  let started;
  const onStart=new Promise(resolve=>{started=resolve;});
  const client=createCampusClient({...options,fetchImpl:async(url,init)=>{
    if(url.endsWith("/health"))return Response.json(health);
    return new Response(new ReadableStream({start(controller){
      init.signal.addEventListener("abort",()=>controller.error(new Error("abort")),{once:true});
      controller.enqueue(new TextEncoder().encode(guestSequence([{status:"Looking up"}],false)));
      started();
    }}),{headers:{"Content-Type":"text/event-stream"}});
  }});
  try{
    await assert.rejects(client.guestChatStream({...requested,streamId:"not-uuid"},()=>{}),{code:"invalid_input"});
    const pending=client.guestChatStream(requested,event=>seen.push(event));
    await onStart;
    await assert.rejects(client.guestChat({message:"blocked while streaming"}),{code:"rate_limited"});
    assert.deepEqual(client.cancelGuestChatStream({streamId:"0af32228-b6d2-43a5-9dcf-6c00d75e0f20"}),{cancelled:false});
    assert.deepEqual(client.cancelGuestChatStream({streamId}),{cancelled:true});
    await assert.rejects(pending,{code:"cancelled"});
    assert(seen.every(event=>event.kind!=="guest_result"&&event.kind!=="guest_done"));
  }finally{client.dispose();}
});

test("guest streaming consumes the same trusted pinned draft and supports unpinned cancellation",async()=>{
  const handlers={},exposed={},calls=[],button={contains:()=>true},field={value:requested.message};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../src/preload.cjs"),"utf8"), {
    navigator:{userActivation:{isActive:true}},
    document:{getElementById:id=>id.endsWith("send")?button:field},
    addEventListener:(name,handler)=>{handlers[name]=handler;},
    setTimeout:()=>{},
    require:()=>({contextBridge:{exposeInMainWorld:(name,value)=>{exposed[name]=value;}},
      ipcRenderer:{invoke:(...args)=>{calls.push(args);return Promise.resolve({ok:true});}}}),
  });
  const api=exposed.guetCampus, click=()=>handlers.click({type:"click",isTrusted:true,button:0,target:button});
  assert.equal((await api.request("guestChatStream",requested)).error.code,"user_activation_required");
  click();
  assert.equal((await api.request("guestChatStream",{...requested,message:"changed"})).error.code,"user_activation_required");
  click();
  assert.equal((await api.request("guestChatStream",requested)).ok,true);
  assert.equal((await api.request("guestChat",{message:requested.message})).error.code,"user_activation_required");
  assert.equal((await api.request("cancelGuestChatStream",{streamId})).ok,true);
  assert.equal(calls.length,2);
});

test("guest histories supply only an opaque per-session header and replacement clears earlier text",async()=>{
  const tokens=[],events=[];
  const client=createCampusClient({...options,dashscopeLive:true,guestCloudToken:"ab".repeat(32),fetchImpl:async(url,init)=>{
    if(url.endsWith("/health"))return Response.json({...health,model:true,dashscope_live:true,model_live:true,model_provider:"dashscope"});
    assert.deepEqual(JSON.parse(init.body),{message:requested.message});
    tokens.push(init.headers["X-GUET-Guest-Session"]);
    assert.equal(init.headers.cookie,undefined);
    return guestSse(guestSequence([{delta:"draft"},{replace:""},{delta:"final"},{result:{text:"final"}}]));
  }});
  try {
    const sessionId="0af32228-b6d2-43a5-9dcf-6c00d75e0f20";
    await client.guestChatStream({...requested,sessionId},e=>events.push(e));
    await client.guestChatStream({...requested,sessionId},()=>{});
    await client.guestChatStream({...requested,sessionId:"0af32228-b6d2-43a5-9dcf-6c00d75e0f21"},()=>{});
    client.abandonRenderer();
    await client.guestChatStream({...requested,sessionId},()=>{});
    assert.match(tokens[0],/^[0-9a-f]{64}$/);
    assert.equal(tokens[0],tokens[1]);assert.notEqual(tokens[0],tokens[2]);assert.notEqual(tokens[0],tokens[3]);
    assert.deepEqual(events.map(e=>e.kind),["delta","replace","delta","guest_result","guest_done"]);
    assert.equal(events[1].text,"");
  }finally{client.dispose()}
});

test("32 unique full public cards fit one native terminal frame while oversized card counts fail",async()=>{
  const cards=Array.from({length:32},(_,i)=>({title:"Policy "+i,text:"\u6761".repeat(4000),heading_path:["Section "+i],highlights:[],
     doc_id:"doc",version_id:"v1",section_id:"section-"+i}));
  const result={text:"final",regulation_cards:cards,regulations_status:"ok"};
  const client=createCampusClient({...options,fetchImpl:async url=>url.endsWith("/health")?Response.json(health):guestSse(guestSequence([{delta:"final"},{result}]))});
  try{
    const receipt=await client.guestChatStream(requested,()=>{});
    assert.equal(receipt.result.regulation_cards.length,32);
    const {projectSourceCards}=require("../src/full-chat.cjs");
    const fail=code=>{throw Error(code)};
    assert.equal(projectSourceCards(cards,{fail}).length,32);
    assert.throws(()=>projectSourceCards([...cards,{...cards[0],section_id:"extra"}],{fail}),/invalid_service_response/);
  }finally{client.dispose()}
});
