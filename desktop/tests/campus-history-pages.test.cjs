"use strict";
const test=require("node:test"),assert=require("node:assert/strict");
const {createCampusClient}=require("../src/campus-client.cjs");
const {mergeLatestHistory,prependHistory,overlapsHistory}=require("../../frontend/src/features/campus-desktop/conversation-history.ts");
const origin="https://127.0.0.1:18443";
const mime={md:"text/markdown; charset=utf-8",docx:"application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  xlsx:"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",csv:"text/csv; charset=gb18030"};
const fid=n=>n.toString(16).padStart(32,"0");
const answerFile=(n,ext)=>({role:"result",file_id:fid(n),filename:"fixture."+ext});
function harness(){
  let signed=0,invalidMime=false,huge=false,invalidPage=null,nextHold=null;
  const calls=[],titles=new Map([[101,"新建会话"],[202,"Other account conversation"],[303,"Large history"]]);
  const messages=new Map([[101,Array.from({length:102},(_,i)=>({id:i+1,role:i%2?"assistant":"user",content:"row "+(i+1)}))],
      [202,[{id:301,role:"user",content:"other question"},{id:302,role:"assistant",content:"other answer"}]],
      [303,[{id:401,role:"user",content:"large question"},{id:402,role:"assistant",content:"Large evidence"}]]]);
  messages.get(101)[1].files=[answerFile(10,"md"),answerFile(11,"docx"),answerFile(12,"xlsx"),answerFile(13,"csv")];
  const conv=id=>({id,title:titles.get(id),updated_at:"2026-01-02"});
  const client=createCampusClient({serviceOrigin:origin,expectedMode:"synthetic-school",fullBackend:true,fetchImpl:async(url,init)=>{
    const request=new URL(url),path=request.pathname;
    if(path==="/api/desktop/health")return Response.json({status:"ok",service:"guet-full-desktop-v1",mode:"synthetic-school",rag:false,school_auth:true,schedule:true,model:true});
    if(path==="/api/auth/school/challenge")return Response.json({challenge_id:"fixture",captcha_required:false,expires_in:120});
    if(path==="/api/auth/school/login")return Response.json({user:{role:"user",name:"Fixture"},csrf_token:"a".repeat(64)},
      {headers:{"set-cookie":"sai_session="+String(++signed).padStart(64,"0")+"; Secure; HttpOnly; Path=/; Max-Age=259200"}});
    calls.push({path,query:request.search,method:init.method});
    if(path==="/api/auth/logout")return Response.json({ok:true});
    if(path==="/api/conversations"&&init.method==="GET")return Response.json([101,202,303].map(conv));
    if(path==="/api/chat"){
      const body=JSON.parse(init.body);assert.equal(body.conversation_id,101);
      const rows=messages.get(101);
      if(body.retry_message_id){
        assert.equal(body.retry_message_id,rows.at(-1).id);
        rows.at(-1).content="regenerated";rows.at(-1).files=[answerFile(51,"docx")];
      }else{
        rows.push({id:103,role:"user",content:body.message},{id:104,role:"assistant",content:"new answer",files:[answerFile(50,"md")]});
        titles.set(101,"Server title");
      }
      return new Response('data: '+JSON.stringify({content:rows.at(-1).content})+'\n\ndata: '+JSON.stringify({message_id:rows.at(-1).id,conversation:conv(101)})+'\n\ndata: [DONE]\n\n',
        {headers:{"content-type":"text/event-stream"}});
    }
    const id=Number(path.match(/^\/api\/conversations\/(\d+)/)?.[1]);assert(messages.has(id));
    if(path.endsWith("/messages")){
      const all=messages.get(id);
      if(id===303){
        all[1].regulations_status="ok";
        all[1].regulation_cards=Array.from({length:4},(_,i)=>({title:"Policy "+i,text:"\u6761".repeat(huge?59000:45000),heading_path:["Section"],highlights:[],doc_id:"d",version_id:"v1",section_id:String(i)}));
        if(huge)all[1].content="x".repeat(62000);
      }
      const before=request.searchParams.get("before_id"),limit=Number(request.searchParams.get("limit"));assert(limit>=1&&limit<=100);
      const eligible=all.filter(row=>!before||row.id<Number(before));
      const picked=eligible.slice(-limit);
      const envelope=()=>({messages:picked,has_more:eligible.length>picked.length,next_before_id:eligible.length>picked.length?picked[0].id:null,conversation:conv(id)});
      while(picked.length>1&&Buffer.byteLength(JSON.stringify(envelope()))>450000)picked.shift();
      const value=invalidPage?invalidPage(envelope()):envelope();
      const hold=nextHold;nextHold=null;if(hold){hold.enter();await hold.promise}
      return Response.json(value);
    }
    if(path.includes("/export/")){
      const ext=path.split("/").at(-1);return new Response(Buffer.from("export "+ext),{headers:{"content-type":invalidMime?"application/octet-stream":mime[ext]}});
    }
    if(path.endsWith("/download")){
      const file=path.split("/").at(-2),ref=messages.get(id).flatMap(row=>row.files||[]).find(f=>f.file_id===file);
      assert(ref);const ext=ref.filename.split(".").at(-1);
      return new Response(Buffer.from("download "+ext),{headers:{"content-type":invalidMime?"application/octet-stream":mime[ext]}});
    }
    if(init.method==="PATCH"){
      titles.set(id,JSON.parse(init.body).title);return Response.json(conv(id));
    }
    if(init.method==="DELETE"){messages.delete(id);return Response.json({ok:true,cleanup_complete:false,warning:"conversation_deleted_disk_cleanup_incomplete"})}
    assert.fail("unexpected "+path);
  }});
  async function login(){const c=await client.challenge({username:"fixture-test"});await client.signIn({username:"fixture-test",password:"fixture-password",challenge_id:c.challenge_id})}
  return {client,calls,login,setHuge:v=>huge=v,setInvalidMime:v=>invalidMime=v,setInvalidPage:f=>invalidPage=f,
    holdNext(){let enter,release;const entered=new Promise(r=>enter=r),promise=new Promise(r=>release=r);nextHold={enter,promise};return {entered,release}}};
}
test("51 rounds use page-exclusive opaque cursors, preserve old file links and sync latest send / regeneration / authoritative title",async()=>{
  const f=harness();const {client}=f;await f.login();
  try{
    const [a,b]=await client.conversationList({});
    const first=await client.conversationMessages({id:a.id,limit:50});
    assert.equal(first.messages.length,50);assert.equal(first.messages[0].content,"row 53");
    assert.equal(first.nextBefore,first.messages[0].id);assert.equal(first.hasMore,true);
    assert.match(first.nextBefore,/^[a-f0-9]{40}$/);
    let hits=f.calls.length;
    await assert.rejects(client.conversationMessages({id:b.id,limit:50,before:first.nextBefore}),{code:"access_denied"});
    await assert.rejects(client.conversationMessages({id:a.id,limit:50,before:"53"}),{code:"access_denied"});
    assert.equal(f.calls.length,hits);
    const older=await client.conversationMessages({id:a.id,limit:50,before:first.nextBefore});
    assert.equal(older.messages[0].content,"row 3");
    assert.equal(older.messages.at(-1).content,"row 52");
    const repeated=await client.conversationMessages({id:a.id,limit:50,before:first.nextBefore});
    assert.deepEqual(repeated,older);
    const oldest=await client.conversationMessages({id:a.id,limit:50,before:older.nextBefore});
    assert.equal(oldest.messages.length,2);assert.equal(oldest.hasMore,false);assert.equal(oldest.nextBefore,null);
    let loaded=prependHistory(prependHistory(first,older),oldest);
    assert.equal(loaded.messages.length,102);
    const originalAnswer=loaded.messages[1],ow=originalAnswer.files;
    for(const file of ow){
      const ext=file.name.split(".").at(-1);
      assert.equal(Buffer.from((await client.downloadArtifact({id:a.id,handle:file.handle})).bytes).toString(),"download "+ext);
    }
    for(const format of ["md","docx"])assert.equal(Buffer.from((await client.exportAnswer({id:a.id,handle:originalAnswer.id,format})).bytes).toString(),"export "+format);
    f.setInvalidMime(true);
    await assert.rejects(client.exportAnswer({id:a.id,handle:originalAnswer.id,format:"docx"}),{code:"invalid_service_response"});
    await assert.rejects(client.downloadArtifact({id:a.id,handle:ow[2].handle}),{code:"invalid_service_response"});
    f.setInvalidMime(false);
    const beforeSend=f.calls.length,seen=[];
    await client.request("chatStream",{id:a.id,text:"new question",streamId:"paging-stream-0001"},e=>seen.push(e));
    assert.equal(seen.find(e=>e.kind==="conversation").conversation.title,"Server title");
    const refreshed=await client.conversationMessages({id:a.id,limit:50});
    loaded=mergeLatestHistory(loaded,refreshed);
    assert.equal(loaded.messages.length,104);
    assert.equal(loaded.messages[1].files[0].handle,ow[0].handle);
    assert.equal(f.calls.slice(beforeSend).filter(c=>c.path.endsWith("/messages")).length,1);
    const target=loaded.messages.at(-1);
    await client.request("regenerateAnswer",{id:a.id,retryId:target.id,streamId:"paging-stream-0002"},()=>{});
    loaded=mergeLatestHistory(loaded,await client.conversationMessages({id:a.id,limit:50}));
    assert.equal(loaded.messages.length,104);assert.equal(loaded.messages.at(-1).id,target.id);assert.equal(loaded.messages.at(-1).content,"regenerated");
    const newFile=loaded.messages.at(-1).files[0];
    assert.equal(Buffer.from((await client.downloadArtifact({id:a.id,handle:newFile.handle})).bytes).toString(),"download docx");
    const renamed=await client.conversationRename({id:a.id,title:"Manual name"});
    assert.equal((await client.conversationMessages({id:a.id,limit:50})).conversation.title,renamed.title);
    await client.signOut();await f.login();
    const [reminted]=await client.conversationList({});assert.notEqual(reminted.id,a.id);
    await assert.rejects(client.conversationMessages({id:reminted.id,limit:50,before:first.nextBefore}),{code:"access_denied"});
    await assert.rejects(client.downloadArtifact({id:reminted.id,handle:newFile.handle}),{code:"access_denied"});
  }finally{client.dispose()}
});
test("history page may contain one complete >450k byte assistant with full sources, reject oversized or malformed cursor",async()=>{
  const f=harness();const {client}=f;await f.login();
  try{
    const [a,,large]=await client.conversationList({});
    const page=await client.conversationMessages({id:large.id,limit:50});
    assert.equal(page.messages.length,1);assert.equal(page.messages[0].content,"Large evidence");
    assert.equal(page.messages[0].regulationCards.length,4);assert.equal(page.messages[0].regulationCards[3].text.length,45000);
    assert.equal(page.hasMore,true);
    const first=await client.conversationMessages({id:large.id,limit:50,before:page.nextBefore});
    assert.equal(first.messages[0].role,"user");assert.equal(first.hasMore,false);
    f.setHuge(true);
    await assert.rejects(client.conversationMessages({id:large.id,limit:50}),{code:"response_too_large"});
    f.setInvalidPage(p=>({...p,next_before_id:99999}));
    await assert.rejects(client.conversationMessages({id:a.id,limit:50}),{code:"invalid_service_response"});
    f.setInvalidPage(p=>({...p,conversation:{...p.conversation,id:202}}));
    await assert.rejects(client.conversationMessages({id:a.id,limit:50}),{code:"invalid_service_response"});
  }finally{client.dispose()}
});
test("late page from removed conversation or old account cannot resurrect handles",async()=>{
  const f=harness();const {client}=f;await f.login();
  try{
    const [a,b]=await client.conversationList({});
    const waiting=f.holdNext();const pending=client.conversationMessages({id:a.id,limit:50});await waiting.entered;
    const separate=await client.conversationMessages({id:b.id,limit:50});
    assert.equal(separate.messages[0].content,"other question");
    const rejected=assert.rejects(pending,{code:"cancelled"});
    assert.deepEqual(await client.conversationDelete({id:a.id}),{ok:true,cleanupComplete:false});
    waiting.release();await rejected;
    const second=f.holdNext(),old=client.conversationMessages({id:b.id,limit:50});await second.entered;
    const closed=assert.rejects(old,{code:"cancelled"});await client.signOut();second.release();await closed;
  }finally{client.dispose()}
});
test("disjoint oversized tail can be bridged via two earlier pages; duplicate pages don't duplicate rows",()=>{
  const pg=(ids,more=true)=>({messages:ids.map(id=>({id})),hasMore:more,nextBefore:more?ids[0]:null});
  let previous=pg(["q1","a1","q2","a2"],false);
  let fresh=pg(["a3"]);assert.equal(overlapsHistory(previous,fresh),false);
  fresh=prependHistory(fresh,pg(["q3"]));assert.equal(overlapsHistory(previous,fresh),false);
  fresh=prependHistory(fresh,pg(["a2"]));assert.equal(overlapsHistory(previous,fresh),true);
  assert.deepEqual(mergeLatestHistory(previous,fresh).messages.map(m=>m.id),["q1","a1","q2","a2","q3","a3"]);
  previous=prependHistory(pg(["q2","a2"]),pg(["q1","a1"],false));
  assert.equal(prependHistory(previous,pg(["q1","a1"],false)).messages.length,4);
});
