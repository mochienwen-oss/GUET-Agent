"use strict";
const {randomBytes}=require("node:crypto");

async function readChatStream(response,controller,onFrame,fail){
  if(response.headers.get("content-type")?.split(";")[0].trim().toLowerCase()!=="text/event-stream"||!response.body) fail("invalid_service_response");
  const reader=response.body.getReader(), decoder=new TextDecoder("utf-8",{fatal:true});
  let total=0, buffer="", data=[], size=0, done=false, ended=false;
  function line(value){
    if(value.endsWith("\r"))value=value.slice(0,-1);
    if(value.length>786432) fail("response_too_large");
    if(value===""){
      if(!data.length)return;
      const text=data.join("\n"); data=[]; size=0;
      if(done) fail("invalid_service_response");
      if(text==="[DONE]"){done=true;return;}
      let item;
      try{item=JSON.parse(text);}catch{fail("invalid_service_response");}
      if(!item||typeof item!=="object"||Array.isArray(item))fail("invalid_service_response");
      onFrame(item);
    }else if(value==="data"||value.startsWith("data:")){
      const item=value.slice(5).replace(/^ /,"");
      size+=item.length+1;
      if(size>786432)fail("response_too_large");
      data.push(item);
    }
  }
  try{
    for(;;){
      const part=await reader.read();
      if(controller.signal.aborted)fail("cancelled");
      if(part.done){buffer+=decoder.decode();ended=true;}
      else{
        total+=part.value.byteLength;
        if(total>2*1024*1024)fail("response_too_large");
        try{buffer+=decoder.decode(part.value,{stream:true});}catch{fail("invalid_service_response");}
      }
      let pos;
      while((pos=buffer.indexOf("\n"))!==-1){
        line(buffer.slice(0,pos));
        buffer=buffer.slice(pos+1);
      }
      if(buffer.length>786432)fail("response_too_large");
      if(ended)break;
    }
    if(!done||buffer||data.length)fail("invalid_service_response");
  }finally{
    if(!ended)void reader.cancel().catch(()=>{});
    reader.releaseLock();
  }
}

// Telemetry is optional. Export only bounded numeric metadata and known labels to the renderer.
function projectContextUsage(frame){
  const validCount=value=>Number.isSafeInteger(value)&&value>=0&&value<=10_000_000;
  if(!validCount(frame.used_tokens)||!validCount(frame.max_tokens)||frame.max_tokens===0)return;
  const result={used_tokens:frame.used_tokens,max_tokens:frame.max_tokens};
  for(const key of ["compression_threshold_tokens","target_tokens","compression_round","public_compression_round"])
    if(validCount(frame[key]))result[key]=frame[key];
  if(typeof frame.compressed==="boolean")result.compressed=frame.compressed;
  if(["estimated","provider","local"].includes(frame.mode))result.mode=frame.mode;
  if(frame.scope==="local_history")result.scope=frame.scope;
  if(frame.scope==="local_history" && ["model_tokenizer_estimate","utf8_conservative_estimate"].includes(frame.count_source)){
    result.count_source=frame.count_source;
    result.count_exact=false;
    result.tokenizer_verified=frame.count_source==="model_tokenizer_estimate" && frame.tokenizer_verified===true;
    if(typeof frame.count_model==="string" && /^[a-z0-9_.-]{1,70}$/.test(frame.count_model))result.count_model=frame.count_model;
  }
  if(["none","committed","fallback"].includes(frame.compression_status))result.compression_status=frame.compression_status;
  if(["none","committed","fallback"].includes(frame.public_compression_status))result.public_compression_status=frame.public_compression_status;
  if(frame.breakdown&&typeof frame.breakdown==="object"&&!Array.isArray(frame.breakdown)){
    const breakdown={};
    for(const key of ["system","tools","tool_results","preferences","recent","summary","retrieval","question","output_reserve","overhead","pending"])
      if(validCount(frame.breakdown[key]))breakdown[key]=frame.breakdown[key];
    if(Object.keys(breakdown).length)result.breakdown=breakdown;
  }
  return result;
}

// Drop untrusted, overlapping or non-exact spans rather than modifying answer text.
function safeAnswerHighlights(text, spans){
  if(typeof text!=="string"||!Array.isArray(spans)||spans.length>12)return [];
  const offsets=[0];
  for(const char of text)offsets.push(offsets[offsets.length-1]+char.length);
  const result=[];
  let cursor=0;
  for(const span of spans){
    if(!span||typeof span!=="object"||Array.isArray(span)||
       !Number.isSafeInteger(span.start)||!Number.isSafeInteger(span.end)||
       span.start<cursor||span.end<=span.start||span.end>=offsets.length||
       typeof span.text!=="string"||text.slice(offsets[span.start],offsets[span.end])!==span.text)
      return [];
    result.push({start:span.start,end:span.end,text:span.text});
    cursor=span.end;
  }
  return result;
}


const sourceIdKeys=["doc_id","version_id","section_id"];
function projectSourceCards(rows,{guest=false,fail}){
  const invalid=()=>fail("invalid_service_response");
  if(!Array.isArray(rows)||rows.length>32)invalid();
  const allowed=new Set(["title","text","heading_path","highlights","rank_group",...sourceIdKeys]);
  const seen=new Set();
  let bytes=0;
  function text(x,max){
    if(typeof x!=="string"||!x.trim()||x.length>max||!x.isWellFormed()||
       /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/.test(x))invalid();
    bytes+=Buffer.byteLength(x);
    return x;
  }
  return rows.map(row=>{
    if(!row||typeof row!=="object"||Array.isArray(row)||(guest&&Object.keys(row).some(k=>!allowed.has(k))))invalid();
    const title=text(row.title,guest?400:2048),body=text(row.text,guest?8000:60000);
    const path=guest?row.heading_path:row.section_path??row.heading_path;
    if(!Array.isArray(path)||path.length>(guest?8:32))invalid();
    const heading_path=path.map(h=>text(h,guest?400:2048)),identity={};
    const present=sourceIdKeys.filter(k=>Object.hasOwn(row,k));
    // Older signed messages had section_path and only a legacy document ID.
    // Keep their original text readable without exporting partial identity.
    // Current/guest source cards still require the complete identity contract.
    if(present.length&&!(present.length<sourceIdKeys.length&&!guest&&Array.isArray(row.section_path))){
      for(const k of sourceIdKeys){
        const v=text(row[k],512);
        if(v.trim()!==v||Array.from(v).length>256||/\s/.test(v))invalid();
        identity[k]=v;
      }
    }
    // Repeated identities are malformed, but equal text in different editions is valid.
    const key=Object.keys(identity).length ? JSON.stringify(["id",...sourceIdKeys.map(k=>identity[k])]) : JSON.stringify(["legacy",title,heading_path,body]);
    if(seen.has(key))invalid();
    seen.add(key);
    const offsets=[0],highlights=[];
    let end=0;
    if(Array.isArray(row.highlights)&&row.highlights.length<=12){
      for(const char of body)offsets.push(offsets.at(-1)+char.length);
      for(const s of row.highlights){
        if(!s||!Number.isSafeInteger(s.start)||!Number.isSafeInteger(s.end)||s.start<end||
           s.end<=s.start||s.end>=offsets.length||s.text!==body.slice(offsets[s.start],offsets[s.end])){
          highlights.length=0;break;
        }
        highlights.push({start:s.start,end:s.end,text:s.text});end=s.end;
        bytes+=Buffer.byteLength(s.text);
      }
    }
    if(bytes>640*1024)fail("response_too_large");
    const group=["primary","related"].includes(row.rank_group)?{rank_group:row.rank_group}:{};
    return {title,text:body,heading_path,highlights,...group,...identity};
  });
}

function createFullChat({enabled,dashscopeProbe=false,dashscopeLive=false,directSend=false,fail,services,withSession}){
  const conversations=new Map(), byServer=new Map(), streams=new Map(), drafts=new Map();
  let probeDispatched=false;
  const opaque=()=>randomBytes(20).toString("hex");
  const validId=n=>Number.isSafeInteger(n)&&n>0;
  const check=(value,keys)=>{
    if(!value||typeof value!=="object"||Array.isArray(value)||Object.keys(value).some(k=>!keys.includes(k)))fail("invalid_input");
  };
  function safeText(value,max,code="invalid_service_response"){
    if(typeof value!=="string"||value.length>max||!value.isWellFormed()||/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/.test(value))fail(code);
    return value;
  }
  function requireFull(){if(!enabled)fail("service_unavailable");}
  function known(id){const item=conversations.get(id);if(!item)fail("access_denied");return item;}
  function conversation(row){
    if(!row||!validId(row.id))fail("invalid_service_response");
    const title=safeText(row.title,200);
    const updatedAt=safeText(row.updated_at??"",80);
    let id=byServer.get(row.id);
    if(!id){
      if(conversations.size>=2000)fail("response_too_large");
      id=opaque();
      byServer.set(row.id,id);
      conversations.set(id,{id,server:row.id,messages:new Map()});
    }
    return {id,title,updatedAt};
  }
  // A renderer's opaque draft ID coordinates only creation within this account.
  // Both an upload and the user-activated first chat may arrive before either
  // receives a server handle. Do not await another IPC in the trusted click.
  async function createDraft(draftId,body){
    if(typeof draftId!=="string"||!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(draftId))fail("invalid_input");
    const previous=drafts.get(draftId);
    if(previous)return withSession(async(_send,live)=>{
      const handle=await previous.promise;live();
      if(drafts.get(draftId)!==previous||!conversations.has(handle.id))fail("cancelled");
      return handle;
    });
    if(drafts.size>=2000)fail("response_too_large");
    const entry={};
    entry.promise=withSession(async(send,live)=>{
      const row=await send("/api/conversations",{body});live();
      if(drafts.get(draftId)!==entry)fail("cancelled");
      const handle=conversation(row);entry.id=handle.id;return handle;
    });
    drafts.set(draftId,entry);
    try{return await entry.promise}
    catch(error){if(drafts.get(draftId)===entry)drafts.delete(draftId);throw error;}
  }
  function projection(source){
    if(!source)return undefined;
    return services.projectFullClassroom(source);
  }
  // Only public card fields cross into the renderer. Keep the original section
  // exactly as received, and interpret backend offsets as Unicode code points.
  function regulations(source){
    if(!Object.hasOwn(source,"regulation_cards")&&!Object.hasOwn(source,"regulations_status"))return undefined;
    const statuses=["ok","partial","clarify","not_found","out_of_scope","unavailable"];
    const state=source.regulations_status, rows=source.regulation_cards;
    if(!statuses.includes(state)||!Array.isArray(rows)||rows.length>32)fail("invalid_service_response");
    const regulationsStatus=state==="ok"&&source.reason==="partial_source_subsections"?"partial":state;
    if((regulationsStatus==="ok"||regulationsStatus==="partial")!==Boolean(rows.length))fail("invalid_service_response");
    const regulationCards=projectSourceCards(rows,{fail});
    return {regulationsStatus,regulationCards};
  }
  const {rememberHistoryFiles}=require("./desk-workbench.cjs");
  function messages(rows,item,{paged=false}={}){
    if(!Array.isArray(rows)||rows.length>2000)fail("response_too_large");
    const old=new Map([...item.messages].map(([k,v])=>[v,k]));
    const next=paged?new Map(item.messages):new Map(),seen=new Set();
    const projected=rows.map(row=>{
      if(!row||!validId(row.id)||!["user","assistant"].includes(row.role))fail("invalid_service_response");
      const id=old.get(row.id)||opaque();
      if(seen.has(row.id))fail("invalid_service_response");
      seen.add(row.id);next.set(id,row.id);
      const campusResult=projection(row.role==="assistant"?row.campus_result:null);
      const evidence=row.role==="assistant"?regulations(row):undefined;
      if(campusResult&&evidence)fail("invalid_service_response");
      const content=safeText(row.content,65000);
      const answerHighlights=evidence?safeAnswerHighlights(content,row.answer_highlights):[];
      const files=rememberHistoryFiles(item,row,fail);
      return {id,role:row.role,content,...(campusResult?{campusResult}:{}),...evidence,
        ...(answerHighlights.length?{answerHighlights}:{}),...(files.length?{files}:{})};
    });
    item.assistants=new Set([...(paged?(item.assistants||[]):[]),...projected.filter(r=>r.role==="assistant").map(r=>r.id)]);
    item.messages=next;
    return projected;
  }
  const route=item=>"/api/conversations/"+item.server;
  async function sendStream(args, emit, intentional, retry=false){
      requireFull();check(args,["id","text","retryId","streamId","title","outboundConsent","fileHandles","draftId"]);
      if(!/^[a-zA-Z0-9_-]{16,80}$/.test(typeof args.streamId==="string"?args.streamId:"")
        || streams.has(args.streamId)||streams.size>=1||typeof emit!=="function"
        || (Object.hasOwn(args,"text")===Object.hasOwn(args,"retryId")))fail("invalid_input");
      if((Object.hasOwn(args,"retryId")&&!retry&&dashscopeLive)||intentional!==directSend||intentional&&(!dashscopeLive||Object.hasOwn(args,"outboundConsent")))fail("request_rejected");
      if(retry&&(!Object.hasOwn(args,"retryId")||dashscopeProbe))fail("request_rejected");
      if(dashscopeLive&&!intentional){
        if(!retry&&args.outboundConsent!==true)fail("request_rejected");
      }else if(Object.hasOwn(args,"outboundConsent"))fail("invalid_input");
      if(dashscopeProbe&&(probeDispatched||args.text!=="请只回答：连接成功"||Object.hasOwn(args,"retryId")))fail("request_rejected");
      const controller=new AbortController(), entry={id:args.id,controller};
      streams.set(args.streamId,entry);
      try{
        return await withSession(async(send,live,available)=>{
          if(!available)fail("campus_model_unavailable");
          const draft=!Object.hasOwn(args,"id");
          if((draft&&Object.hasOwn(args,"retryId"))||(!draft&&(Object.hasOwn(args,"title")||Object.hasOwn(args,"draftId"))))fail("invalid_input");
          const text=Object.hasOwn(args,"text")?safeText(args.text,400,"invalid_input").trim():null;
          if(text==="")fail("invalid_input");
          const publish=(kind,data)=>emit({streamId:args.streamId,kind,...data});
          if(draft){
            const title=Object.hasOwn(args,"title")?safeText(args.title,80,"invalid_input"):dashscopeLive?"新建会话":text.slice(0,30);
            let handle;
            if(Object.hasOwn(args,"draftId"))handle=await createDraft(args.draftId,{title});
            else {const created=await send("/api/conversations",{body:{title}});live();handle=conversation(created);}
            live();
            entry.id=handle.id;
            publish("conversation",{conversation:handle});
          }
          const item=known(entry.id),body={conversation_id:item.server};
          if(Object.hasOwn(args,"retryId")){
            body.retry_message_id=item.messages.get(args.retryId);
            if(!validId(body.retry_message_id))fail("access_denied");
            body.message="";
          }else{
            body.message=text;
          }
          if(args.fileHandles!==undefined){if(!Array.isArray(args.fileHandles)||args.fileHandles.length!==1||Object.hasOwn(args,"retryId"))fail("invalid_input");const f=item.assets?.get(args.fileHandles[0]);if(f?.role!=="table")fail("access_denied");body.attachments=[f.id];}
          let saved=false,failed=false,courseFrame=false,evidenceFrame=false,total=0,answerText="";
          if(intentional)body.intentional_desktop_send=true;
          else if(dashscopeLive)body.outbound_consent=true;
          if(dashscopeProbe)probeDispatched=true;
          await send("/api/chat",{body,stream:frame=>{
            live();
            if(known(entry.id)!==item||streams.get(args.streamId)!==entry)fail("cancelled");
            if(Object.hasOwn(frame,"error")||Object.hasOwn(frame,"ppt_error")){
              failed=true;
              publish("error",{text:"本轮回复未完成。"});
              return;
            }
            if(failed)return;
            if(frame.type==="context_usage"){
              const usage=projectContextUsage(frame);
              if(usage)publish("context_usage",{usage});
              return;
            }
            if(Object.hasOwn(frame,"regulation_cards")||Object.hasOwn(frame,"regulations_status")){
              if(saved||evidenceFrame||courseFrame||["message_id","content","replace","campus_result"].some(k=>Object.hasOwn(frame,k)))
                fail("invalid_service_response");
              evidenceFrame=true;
              const evidence=regulations(frame);
              if(Object.hasOwn(frame,"answer_highlights")){
                const spans=safeAnswerHighlights(answerText,frame.answer_highlights);
                if(spans.length)evidence.answerHighlights=spans;
              }
              publish("regulation_cards",evidence);
              return;
            }
            if(Object.hasOwn(frame,"message_id")){
              if(saved||!validId(frame.message_id))fail("invalid_service_response");
              saved=true;
              if(Object.hasOwn(frame,"conversation")){
                if(frame.conversation?.id!==item.server)fail("invalid_service_response");
                publish("conversation",{conversation:conversation(frame.conversation)});
              }
            } else if(Object.hasOwn(frame,"conversation"))fail("invalid_service_response");
            for(const [key,kind] of [["content","delta"],["replace","replace"]])if(Object.hasOwn(frame,key)){
              const text=safeText(frame[key],65000);
              total=kind==="replace"?text.length:total+text.length;
              if(total>65000)fail("response_too_large");
              answerText=kind==="replace"?text:answerText+text;
              publish(kind,{text});
            }
            if(Object.hasOwn(frame,"campus_result")){
              if(evidenceFrame)fail("invalid_service_response");
              courseFrame=true;
              publish("campus_result",{campusResult:projection(frame.campus_result)});
            }
          }});
          if(failed)fail("request_rejected");
          if(!saved)fail("invalid_service_response");
          return {saved:true};
        },controller);
      }finally{if(streams.get(args.streamId)===entry)streams.delete(args.streamId);}
  }

  const methods={
    ...require("./desk-workbench.cjs").createWorkbench({known,withSession,fail}),
    conversationList(args){
      requireFull();check(args,[]);
      return withSession(async(send,live)=>{
        const rows=await send("/api/conversations",{method:"GET",array:true});live();
        if(rows.length>2000||new Set(rows.map(r=>r?.id)).size!==rows.length)fail("invalid_service_response");
        return rows.map(conversation);
      });
    },
    conversationCreate(args){
      requireFull();check(args,["title","draftId"]);
      const body=args.title===undefined?{}:{title:safeText(args.title,80,"invalid_input")};
      if(Object.hasOwn(args,"draftId"))return createDraft(args.draftId,body);
      return withSession(async(send,live)=>{const row=await send("/api/conversations",{body});live();return conversation(row);});
    },
    conversationMessages(args){
      requireFull();check(args,["id","limit","before"]);
      const paged=Object.hasOwn(args,"limit");
      if((paged&&(!Number.isSafeInteger(args.limit)||args.limit<1||args.limit>100))||
          (!paged&&Object.hasOwn(args,"before")))fail("invalid_input");
      return withSession(async(send,live)=>{
        const item=known(args.id);
        if(!paged){
          const rows=await send(route(item)+"/messages",{method:"GET",array:true});live();
          if(conversations.get(args.id)!==item)fail("cancelled");
          return messages(rows,item);
        }
        // The cursor is a renderer's existing, scoped opaque message handle.
        // Only the main process may recover the actual server-side row number.
        let before=null;
        if(Object.hasOwn(args,"before")){
          before=item.messages.get(args.before);
          if(!validId(before))fail("access_denied");
        }
        const query="?limit="+args.limit+(before?"&before_id="+before:"");
        const page=await send(route(item)+"/messages"+query,{method:"GET",maxBody:768*1024});live();
        if(conversations.get(args.id)!==item)fail("cancelled");
        const rows=page?.messages;
        if(!Array.isArray(rows)||rows.length>args.limit||typeof page.has_more!=="boolean"||
            page.conversation?.id!==item.server||rows.some((r,i)=>!validId(r?.id)||(before&&r.id>=before)||(i>0&&r.id<=rows[i-1].id))||
            (page.has_more?(!rows.length||page.next_before_id!==rows[0].id):page.next_before_id!==null))
          fail("invalid_service_response");
        const header=conversation(page.conversation);
        const projected=messages(rows,item,{paged:true});
        return {messages:projected,hasMore:page.has_more,nextBefore:page.has_more?projected[0].id:null,conversation:header};
      });
    },
    conversationRename(args){
      requireFull();check(args,["id","title"]);
      const title=safeText(args.title,80,"invalid_input").trim();
      if(!title)fail("invalid_input");
      return withSession(async(send,live)=>{
        const item=known(args.id),row=await send(route(item),{method:"PATCH",body:{title}});live();
        if(row.id!==item.server||known(args.id)!==item)fail("invalid_service_response");
        return conversation(row);
      });
    },
    conversationDelete(args){
      requireFull();check(args,["id"]);
      return withSession(async(send,live)=>{
        const item=known(args.id),value=await send(route(item),{method:"DELETE"});live();
        if(value.ok!==true||(Object.hasOwn(value,"cleanup_complete")&&typeof value.cleanup_complete!=="boolean"))fail("invalid_service_response");
        for(const stream of streams.values())if(stream.id===args.id)stream.controller.abort();
        conversations.delete(args.id);byServer.delete(item.server);
        for(const [key,entry] of drafts)if(entry.id===args.id)drafts.delete(key);
        return {ok:true,...(value.cleanup_complete===false?{cleanupComplete:false}:value.cleanup_complete===true?{cleanupComplete:true}:{})};
      });
    },
    chatStream:(args,emit)=>sendStream(args,emit,false),
    chatIntentionalSend:(args,emit)=>sendStream(args,emit,true),
    regenerateAnswer:(args,emit)=>sendStream(args,emit,directSend,true),
    cancelChatStream(args){
      requireFull();check(args,["streamId"]);
      const entry=streams.get(args.streamId);
      if(entry)entry.controller.abort();
      return {cancelled:!!entry};
    }
  };
  return {methods,reset(){
    for(const entry of streams.values())entry.controller.abort();
    streams.clear();conversations.clear();byServer.clear();drafts.clear();
  }};
}

module.exports={createFullChat,readChatStream,safeAnswerHighlights,projectSourceCards};
