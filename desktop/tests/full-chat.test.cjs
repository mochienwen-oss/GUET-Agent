"use strict";
const assert=require("node:assert/strict");
const test=require("node:test");
const {createCampusClient}=require("../src/campus-client.cjs");
const {readChatStream}=require("../src/full-chat.cjs");

const origin="https://127.0.0.1:18443";
const account="fixture-test";
const token="2".repeat(64);
function setup({model=true,hold=false,probe=false,advertisedProbe=false,live=false,advertisedLive=false,directSend=false,advertisedDirect=false,liveProvider="dashscope",expectedMode="synthetic-school",messages=[{id:51,role:"assistant",content:"reply",files:["ignored"]}],frames='data: {"content":"reply"}\r\n\r\ndata: {"message_id":51}\n\ndata: [DONE]\n\n'}={}){
  const calls=[];
  const client=createCampusClient({serviceOrigin:origin,fullBackend:true,dashscopeProbe:probe,dashscopeLive:live,directSend,expectedMode,fetchImpl:async(url,init)=>{
    const path=new URL(url).pathname;
    calls.push({path,init});
    if(path==="/api/desktop/health")return Response.json({status:"ok",service:"guet-full-desktop-v1",mode:expectedMode,rag:false,school_auth:true,schedule:true,model,...(advertisedProbe?{dashscope_probe:true}:{}),...(advertisedLive?{dashscope_live:true,model_live:true,model_provider:liveProvider}:{}),...(advertisedDirect?{dashscope_direct_send:true}:{})});
    if(path==="/api/auth/school/challenge")return Response.json({challenge_id:"start",captcha_required:false,expires_in:120});
    if(path==="/api/auth/school/login")return Response.json({user:{role:"user",name:"Fixture",username:account},csrf_token:"a".repeat(64)},
      {headers:{"set-cookie":"sai_session="+token+"; Secure; HttpOnly; Path=/; Max-Age=259200"}});
    assert.equal(init.headers.cookie,"sai_session="+token);
    if(path==="/api/conversations"&&init.method==="POST")return Response.json({id:101,title:JSON.parse(init.body).title,updated_at:"2026-01-01T00:00:00"});
    if(path==="/api/conversations")return Response.json([{id:101,title:"Fixture",updated_at:"2026-01-01T00:00:00"}]);
    if(path==="/api/conversations/101/messages")return Response.json(messages);
    if(path==="/api/auth/logout")return Response.json({ok:true});
    if(path==="/api/chat"){
      if(hold)return new Response(new ReadableStream({start(c){
        c.enqueue(Buffer.from('data: {"content":"partial"}\n\n'));
        init.signal.addEventListener("abort",()=>c.error(Error("aborted")),{once:true});
      }}),{headers:{"content-type":"text/event-stream"}});

      const stream=new ReadableStream({start(c){for(const byte of Buffer.from(frames))c.enqueue(Uint8Array.of(byte));c.close();}});
      return new Response(stream,{headers:{"content-type":"text/event-stream; charset=utf-8"}});
    }
    assert.fail("Unexpected endpoint: "+path);
  }});
  const login=async()=>{
    const c=await client.challenge({username:account});
    await client.signIn({username:account,password:"synthetic-test-password",challenge_id:c.challenge_id});
  };
  return {client,calls,login};
}
test("full backend uses original endpoints, private credentials and ephemeral renderer handles",async()=>{
  const f=setup(); await assert.rejects(f.client.conversationList({}),{code:"sign_in_required"});
  await f.login();
  assert.equal((await f.client.status()).chatAvailable,true);
  const [row]=await f.client.conversationList({});
  assert.match(row.id,/^[a-f0-9]{40}$/);
  const [msg]=await f.client.conversationMessages({id:row.id});
  assert.deepEqual(Object.keys(msg),["id","role","content"]);
  const streamId="abcdefghijklmnop", seen=[];
  assert.deepEqual(await f.client.request("chatStream",{id:row.id,retryId:msg.id,streamId},v=>seen.push(v)),{saved:true});
  assert.deepEqual(seen,[{streamId,kind:"delta",text:"reply"}]);
  const stream=f.calls.find(c=>c.path==="/api/chat");
  assert.deepEqual(JSON.parse(stream.init.body),{conversation_id:101,retry_message_id:51,message:""});
  assert.equal(stream.init.headers.accept,"text/event-stream");
  assert.equal(stream.init.headers["x-csrf-token"],"a".repeat(64));
  await assert.rejects(f.client.conversationMessages({id:101}),{code:"access_denied"});
  f.client.abandonRenderer();
  await assert.rejects(f.client.conversationMessages({id:row.id}),{code:"access_denied"});
  const [reminted]=await f.client.conversationList({});
  assert.notEqual(reminted.id,row.id);
  await f.client.signOut();
  await assert.rejects(f.client.conversationMessages({id:reminted.id}),{code:"sign_in_required"});
  assert.equal(f.calls.some(c=>c.path==="/api/campus/chat"),false);
});
test("does not start unconfigured model or count a stream without commit receipt",async()=>{
  for(const opts of [{model:false},{frames:"data: [DONE]\n\n"}]){
    const f=setup(opts);
    await f.login();
    const [row]=await f.client.conversationList({});
    await assert.rejects(f.client.request("chatStream",{id:row.id,text:"fixture",streamId:"abcdefghijklmnop"},()=>{}),
      {code:opts.model===false?"campus_model_unavailable":"invalid_service_response"});
    assert.equal(f.calls.some(c=>c.path==="/api/chat"),opts.model!==false);
  }
});
test("context usage IPC publishes only numeric counts and known labels without disrupting a reply",async()=>{
  const frame={type:"context_usage",scope:"local_history",mode:"estimated",used_tokens:130000,max_tokens:258000,
    compression_threshold_tokens:206400,target_tokens:167700,compressed:true,compression_status:"committed",
    compression_round:2,public_compression_round:1,public_compression_status:"committed",
    raw_public_history:"not a telemetry field",system_message:"do not forward",breakdown:{system:5,tools:0,recent:123000,
      summary:9,retrieval:12,question:20,output_reserve:4096,password:"do not forward"}};
  const malformed={...frame,max_tokens:0};
  const frames=[malformed,frame,{content:"reply"},{message_id:51}]
    .map(value=>"data: "+JSON.stringify(value)+"\n\n").join("")+"data: [DONE]\n\n";
  const f=setup({frames});await f.login();
  const [row]=await f.client.conversationList({});
  const streamId="abcdefghijklmnop",seen=[];
  assert.deepEqual(await f.client.request("chatStream",{id:row.id,text:"fixture",streamId},v=>seen.push(v)),{saved:true});
  const {type,system_message,raw_public_history,...usage}=frame;
  const {password,...breakdown}=usage.breakdown;
  assert.deepEqual(seen,[{streamId,kind:"context_usage",usage:{...usage,breakdown}},{streamId,kind:"delta",text:"reply"}]);
});
test("incremental UTF-8 and multiline SSE decode without concatenating distinct events",async()=>{
  const source=':keep\r\ndata: {\r\ndata: "content":"\u6d4b\u8bd5\ud83c\udf0a"}\r\n\r\ndata: [DONE]\r\n\r\n';
  const stream=new ReadableStream({start(c){for(const b of Buffer.from(source))c.enqueue(Uint8Array.of(b));c.close();}});
  const events=[];
  await readChatStream(new Response(stream,{headers:{"content-type":"text/event-stream"}}),
    new AbortController(),v=>events.push(v),code=>{throw Error(code);});
  assert.deepEqual(events,[{content:"\u6d4b\u8bd5\ud83c\udf0a"}]);
});

test("first send creates history within the same invocation, then supports cancelling the scoped stream",async()=>{
  const f=setup({hold:true});await f.login();
  const streamId="abcdefghijklmnop", events=[];
  let emitted;
  const partial=new Promise(resolve=>emitted=resolve);
  const running=f.client.request("chatStream",{text:"fixture",streamId,title:"First"},event=>{
    events.push(event);
    if(event.kind==="delta")emitted();
  });
  const result=assert.rejects(running,{code:"cancelled"});
  await partial;
  assert.deepEqual(events.map(e=>e.kind),["conversation","delta"]);
  assert.match(events[0].conversation.id,/^[a-f0-9]{40}$/);
  assert.equal(events[0].conversation.title,"First");
  assert.deepEqual(await f.client.cancelChatStream({streamId}),{cancelled:true});
  await result;
  assert.equal(events.length,2);
  assert.deepEqual(f.calls.filter(c=>["/api/conversations","/api/chat"].includes(c.path)).map(c=>c.path),["/api/conversations","/api/chat"]);
});

test("opt-in DashScope marker requires both expected synthetic mode and an exact handshake",async()=>{
  const unauthorized=setup({advertisedProbe:true});
  await assert.rejects(unauthorized.login(),{code:"service_mode_mismatch"});
  const mismatch=setup({probe:true,expectedMode:"real-school",advertisedProbe:true});
  assert.equal((await mismatch.client.status()).configured,false);
  assert.equal(mismatch.calls.length,0);
  for(const options of [{probe:true},{probe:true,advertisedProbe:true,model:false}]){
    const f=setup(options);
    await assert.rejects(f.login(),{code:"service_mode_mismatch"});
    assert.equal(f.calls.some(c=>c.path.startsWith("/api/auth/")),false);
  }
});
test("one-shot probe refuses non-exact prompts and retry before network, including after reset",async()=>{
  const f=setup({probe:true,advertisedProbe:true});await f.login();
  assert.equal((await f.client.status()).dashscopeProbe,true);
  const [row]=await f.client.conversationList({});
  const streamId="abcdefghijklmnop", fixed="\u8bf7\u53ea\u56de\u7b54\uff1a\u8fde\u63a5\u6210\u529f";
  for(const args of [{text:fixed+" "},{text:"other"},{retryId:"untrusted"}]){
    await assert.rejects(f.client.request("chatStream",{...args,id:row.id,streamId},()=>{}),{code:"request_rejected"});
  }
  await f.client.request("chatStream",{id:row.id,streamId,text:fixed},()=>{});
  f.client.abandonRenderer();
  await assert.rejects(f.client.request("chatStream",{streamId,text:fixed},()=>{}),{code:"request_rejected"});
  const paths=f.calls.filter(c=>c.path==="/api/chat");
  assert.equal(paths.length,1);
  assert.equal(JSON.parse(paths[0].init.body).message,fixed);
});

test("live mode fails closed on unsolicited, wrong, or missing provider capabilities",async()=>{
  for(const options of [{advertisedLive:true},{live:true},{live:true,advertisedLive:true,liveProvider:"other"},{live:true,advertisedLive:true,model:false}]){
    const f=setup(options);
    await assert.rejects(f.login(),{code:"service_mode_mismatch"});
    assert.equal(f.calls.some(x=>x.path.includes("/api/auth/")),false);
  }
  const mixed=setup({probe:true,live:true,advertisedLive:true});
  assert.equal((await mixed.client.status()).configured,false);
  assert.deepEqual(mixed.calls,[]);
});
test("live dispatch requires boolean consent and only forwards exact text, scoped ID and consent",async()=>{
  const f=setup({live:true,advertisedLive:true,expectedMode:"real-school"});await f.login();
  assert.equal((await f.client.status()).dashscopeLive,true);
  const [row]=await f.client.conversationList({});
  const streamId="abcdefghijklmnop";
  const make=(fields)=>f.client.request("chatStream",{id:row.id,streamId,...fields},()=>{});
  for(const args of [{text:"first"},{text:"first",outboundConsent:1},{text:"first",outboundConsent:"true"},{text:"first",outboundConsent:false},{retryId:"known",outboundConsent:true}]){
    await assert.rejects(make(args),{code:"request_rejected"});
  }
  for(const entry of [{provider:"other"},{history:["private synthetic history"]},{outbound_consent:true}]){
    await assert.rejects(make({text:"first",outboundConsent:true,...entry}),{code:"invalid_input"});
  }
  assert.equal(f.calls.filter(x=>x.path==="/api/chat").length,0);
  for(const text of ["first approved draft","second separately approved draft"])await make({text,outboundConsent:true});
  assert.deepEqual(f.calls.filter(x=>x.path==="/api/chat").map(x=>JSON.parse(x.init.body)),[
    {conversation_id:101,message:"first approved draft",outbound_consent:true},
    {conversation_id:101,message:"second separately approved draft",outbound_consent:true}
  ]);
});
test("ordinary mode cannot project a forged live consent field",async()=>{
  const f=setup();await f.login();const [row]=await f.client.conversationList({});
  await assert.rejects(f.client.request("chatStream",{id:row.id,streamId:"abcdefghijklmnop",text:"ordinary",outboundConsent:true},()=>{}),{code:"invalid_input"});
  assert.equal(f.calls.filter(x=>x.path==="/api/chat").length,0);
});

test("direct send requires an exact opted-in handshake and only main inserts its marker",async()=>{
  for(const opts of [{advertisedDirect:true},{directSend:true}]){
    const f=setup({live:true,advertisedLive:true,...opts});
    await assert.rejects(f.login(),{code:"service_mode_mismatch"});
  }
  const f=setup({live:true,advertisedLive:true,directSend:true,advertisedDirect:true});
  await f.login();assert.equal((await f.client.status()).dashscopeDirectSend,true);
  const [row]=await f.client.conversationList({});
  const args={id:row.id,streamId:"abcdefghijklmnop",text:"current draft"};
  await assert.rejects(f.client.request("chatStream",{...args,outboundConsent:true},()=>{}),{code:"request_rejected"});
  await assert.rejects(f.client.request("chatIntentionalSend",{...args,intentional_desktop_send:true},()=>{}),{code:"invalid_input"});
  await assert.rejects(f.client.request("chatIntentionalSend",{...args,outboundConsent:true},()=>{}),{code:"request_rejected"});
  await f.client.request("chatIntentionalSend",args,()=>{});
  assert.deepEqual(f.calls.filter(x=>x.path==="/api/chat").map(x=>JSON.parse(x.init.body)),[
    {conversation_id:101,message:"current draft",intentional_desktop_send:true}
  ]);
});

test("isolated preload only spends trusted pinned composer gestures once",async()=>{
  const vm=require("node:vm"),fs=require("node:fs");
  const listeners={},calls=[],apis={},timers=[];
  const field={value:"  current draft  "},button={contains:node=>node===button};
  vm.runInNewContext(fs.readFileSync(require.resolve("../src/preload.cjs"),"utf8"),{
    require:()=>({contextBridge:{exposeInMainWorld:(k,v)=>apis[k]=v},
      ipcRenderer:{invoke:(...args)=>{calls.push(args);return {ok:true};}}}),
    addEventListener:(type,fn)=>listeners[type]=fn,setTimeout:fn=>timers.push(fn),
    navigator:{userActivation:{isActive:true}},
    document:{getElementById:id=>id==="campus-chat-question"?field:button}
  });
  const send=(text="current draft")=>apis.guetCampus.request("chatIntentionalSend",{text});
  const click=(trusted=true)=>listeners.click({isTrusted:trusted,type:"click",button:0,target:button});
  assert.equal((await send()).ok,false);
  click(false);assert.equal((await send()).ok,false);
  click();assert.equal((await send("substitute")).ok,false);assert.equal((await send()).ok,false);
  click();assert.equal((await send()).ok,true);assert.equal((await send()).ok,false);
  listeners.keydown({isTrusted:true,type:"keydown",key:"Enter",target:field,isComposing:true});
  assert.equal((await send()).ok,false);
  listeners.keydown({isTrusted:true,type:"keydown",key:"Enter",target:field});
  assert.equal((await send()).ok,true);
  click();timers.at(-1)();assert.equal((await send()).ok,false);
  assert.equal(calls.length,2);
});


test("public evidence survives stream and history with exact code-point offsets",async()=>{
  const text="开🌊头\n| 表头 | 原文 |";
  const receipt={message_id:51};
  const card={title:"学校规定",text,section_path:["第一章","第三条"],
    rank_group:"primary",doc_id:"opaque-only-server",source_file:"X:/private/never-emit",source_url:"https://fixture.invalid",
    highlights:[{start:1,end:2,text:"🌊",page:4},{start:6,end:8,text:"表头"}]};
  const data={regulations_status:"ok",reason:"partial_source_subsections",regulation_cards:[card]};
  const frames=[{content:"status hint"},data,receipt].map(x=>"data: "+JSON.stringify(x)+"\n\n").join("")+"data: [DONE]\n\n";
  const messages=[{id:50,role:"user",content:"question",...data},{id:51,role:"assistant",content:"status hint",...data}];
  const f=setup({frames,messages});await f.login();
  const [row]=await f.client.conversationList({});
  const seen=[],streamId="abcdefghijklmnop";
  const projected={title:card.title,text,heading_path:card.section_path,rank_group:"primary",
    highlights:[{start:1,end:2,text:"🌊"},{start:6,end:8,text:"表头"}]};
  assert.deepEqual(await f.client.request("chatStream",{id:row.id,text:"fixture",streamId},x=>seen.push(x)),{saved:true});
  assert.deepEqual(seen,[{streamId,kind:"delta",text:"status hint"},{streamId,kind:"regulation_cards",regulationsStatus:"partial",regulationCards:[projected]}]);
  const [user,restored]=await f.client.conversationMessages({id:row.id});
  assert.deepEqual(Object.keys(user),["id","role","content"]);
  assert.equal(restored.regulationsStatus,"partial");
  assert.equal(restored.content,"status hint");
  assert.deepEqual(restored.regulationCards,[projected]);
});

test("invalid regulation highlight is stripped without clipping the immutable source text",async()=>{
  const text="开🌊头\nComplete section";
  const card={title:"Title",text,heading_path:["Part"],highlights:[{start:1,end:3,text:"🌊"}]};
  const data={regulations_status:"ok",regulation_cards:[card]};
  const frames=[data,{message_id:51}].map(x=>"data: "+JSON.stringify(x)+"\n\n").join("")+"data: [DONE]\n\n";
  const f=setup({frames});await f.login();
  const [row]=await f.client.conversationList({});
  const seen=[];
  await f.client.request("chatStream",{id:row.id,text:"fixture",streamId:"abcdefghijklmnop"},x=>seen.push(x));
  assert.deepEqual(seen[0].regulationCards,[{title:"Title",text,heading_path:["Part"],highlights:[]}]);
});

test("rejects malformed, repeated and post-receipt regulations frames",async()=>{
  const data={regulations_status:"not_found",regulation_cards:[]};
  const done={message_id:51};
  for(const entries of [
    [{regulations_status:"ok",regulation_cards:[]},done],
    [{regulation_cards:[]},done],
    [{regulations_status:"not_found",regulation_cards:{length:0}},done],
    [{message_id:51,...data}],
    [done,data],
    [data,data,done],
    [{regulations_status:"ok",regulation_cards:Array(6).fill({title:"Title",text:"parent",heading_path:[]})},done],
  ]){
    const frames=entries.map(x=>"data: "+JSON.stringify(x)+"\n\n").join("")+"data: [DONE]\n\n";
    const f=setup({frames});await f.login();
    const [row]=await f.client.conversationList({});
    await assert.rejects(f.client.request("chatStream",{id:row.id,text:"fixture",streamId:"abcdefghijklmnop"},()=>{}),
      {code:"invalid_service_response"});
  }
});

test("signed-in regulation events expose only exact Unicode answer highlights",async()=>{
  const answer="A𠀀 B";
  for(const [highlights,expected] of [
    [[{start:1,end:2,text:"𠀀",page:2}],[{start:1,end:2,text:"𠀀"}]],
    [[{start:1,end:2,text:"wrong"}],undefined],
  ]){
    const data={regulations_status:"not_found",regulation_cards:[],answer_highlights:highlights};
    const frames=[{content:answer},data,{message_id:51}].map(x=>"data: "+JSON.stringify(x)+"\n\n").join("")+"data: [DONE]\n\n";
    const f=setup({frames});
    await f.login();
    const [row]=await f.client.conversationList({});
    const seen=[];
    await f.client.request("chatStream",{id:row.id,text:"fixture",streamId:"abcdefghijklmnop"},event=>seen.push(event));
    assert.deepEqual(seen.find(event=>event.kind==="regulation_cards").answerHighlights,expected);
  }
});

test("signed-in history restores only exact assistant evidence answer highlights",async()=>{
  const content="A"+String.fromCodePoint(0x20000)+" B";
  const exact=[{start:1,end:2,text:String.fromCodePoint(0x20000),privateExtra:"strip"}];
  const evidence={regulations_status:"ok",regulation_cards:[{title:"Policy",text:content,heading_path:[]}]};
  const messages=[
    {id:50,role:"user",content,...evidence,answer_highlights:exact},
    {id:51,role:"assistant",content,...evidence,answer_highlights:exact},
    {id:52,role:"assistant",content,...evidence,answer_highlights:[{start:1,end:2,text:"wrong"}]},
    {id:53,role:"assistant",content,answer_highlights:exact},
  ];
  const f=setup({messages});await f.login();
  const [row]=await f.client.conversationList({});
  const restored=await f.client.conversationMessages({id:row.id});
  assert.deepEqual(restored.map(x=>x.answerHighlights),[undefined,[{start:1,end:2,text:String.fromCodePoint(0x20000)}],undefined,undefined]);
  assert.equal(restored[1].content,content);
  assert.equal(restored[1].regulationCards[0].text,content);
});
