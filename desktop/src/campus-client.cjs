"use strict";
const {createHmac,createHash,randomBytes}=require("node:crypto");
const {createServices,trustedPortalLink,PORTAL_SOURCES,PORTAL_ERRORS,COURSE_ERRORS,CHAT_ERRORS,MAIL_ERRORS,FIXTURE_EMAIL,PORTAL,MAIL}=require("./campus-services.cjs");

// Deliberately transient: this private client never delegates its cookies to
// Chromium, the renderer or disk. Each app launch begins signed out.
const PATHS = Object.freeze({
  challenge: "/api/auth/school/challenge", signIn: "/api/auth/school/login",
  requestCode: "/api/auth/school/reauth-code", verifyCode: "/api/auth/school/continue",
  cancelChallenge: "/api/auth/school/cancel", me: "/api/auth/me",
  signOut: "/api/auth/logout", health: "/api/health",
  guestChat: "/api/campus/guest-chat",
  guestChatStream: "/api/campus/guest-chat/stream",
  courseTable: "/api/campus/course-table", syncCourseTable: "/api/campus/course-table/sync"
});
const COOKIE = "sai_session";
const MAX_SESSION_SECONDS = 259200;
const MAX_BODY = 450_000;
const MAX_GUEST_ANSWER = 16000;
const HEX64 = /^[a-f0-9]{64}$/i;
const MODES = new Set(["real-school", "synthetic-school"]);
const HEALTH_KEYS = "mode,rag,schedule,school_auth,service,status";

class CampusClientError extends Error {
  constructor(code) {
    super(code);
    this.name = "CampusClientError";
    this.code = code;
  }
}
function fail(code) { throw new CampusClientError(code); }
function object(value) { return value !== null && typeof value === "object" && !Array.isArray(value); }

// This integration build is deliberately local-only. Use one explicit TLS port
// and a literal address rather than DNS, path rewriting, or a transport bypass.
function parseOrigin(raw) {
  if (typeof raw !== "string" || !/^https:\/\/127\.0\.0\.1:[1-9]\d{0,4}\/?$/.test(raw)) return null;
  try {
    const url = new URL(raw);
    return url.hostname === "127.0.0.1" && Number(url.port) >= 1024 ? url.origin : null;
  } catch { return null; }
}

function plain(value, min, max, code = "invalid_input") {
  if (typeof value !== "string" || value.length < min || value.length > max
      || /[\x00-\x1f\x7f-\x9f\u2028\u2029]/.test(value)) fail(code);
  return value;
}
function accountName(value) {
  if (typeof value !== "string") return undefined;
  const safe = value.replace(/[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/g,"").trim().slice(0,80);
  return safe || undefined;
}
function accountDigest(value){
  return typeof value==="string"?createHash("sha256").update(value.normalize("NFKC").trim().toLowerCase()).digest("hex"):null;
}
function displayName(value,digest){
  const safe=accountName(value);
  return safe&&accountDigest(safe)!==digest?safe:undefined;
}
function loginId(value) { return plain(value, 1, 64).trim() || fail("invalid_input"); }
function challengeId(value, code = "invalid_input") {
  if (typeof value!=="string" || !/^[A-Za-z0-9_-]{1,100}$/.test(value)) fail(code);
  return value;
}
function exactKeys(input, keys, required = keys) {
  if (!object(input) || Object.keys(input).some(k => !keys.includes(k))
      || required.some(k => !Object.hasOwn(input,k))) fail("invalid_input");
}
function cookieFrom(headers, now) {
  const rows = typeof headers.getSetCookie === "function" ? headers.getSetCookie() :
    (headers.get("set-cookie") ? [headers.get("set-cookie")] : []);
  const candidates = rows.filter(row => /^sai_session=/i.test(row));
  if (candidates.length !== 1) fail("invalid_service_response");
  const parts = candidates[0].split(";").map(x=>x.trim());
  const token = parts.shift().slice(COOKIE.length + 1);
  const attrs = new Map();
  for (const piece of parts) {
    const at=piece.indexOf("=");
    const key=(at<0 ? piece : piece.slice(0,at)).toLowerCase();
    if (!key || attrs.has(key)) fail("invalid_service_response");
    attrs.set(key,at<0 ? "" : piece.slice(at+1));
  }
  const ttl = attrs.get("max-age");
  if (!HEX64.test(token) || attrs.get("secure") !== "" || attrs.get("httponly") !== "" ||
      attrs.get("path") !== "/" || attrs.has("domain") ||
      !/^\d{1,8}$/.test(ttl || "") || Number(ttl) <= 0)
    fail("invalid_service_response");
  return { token, expires: now() + Math.min(Number(ttl),MAX_SESSION_SECONDS)*1000 };
}

function label(value, max) {
  if(typeof value!=="string" || value.length>max || /[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]/.test(value))
    fail("invalid_service_response");
  return value.trim();
}
function list(value,max) {
  if(!Array.isArray(value) || value.length>max) fail("invalid_service_response");
  return value;
}
function guestText(value, max, code="invalid_service_response", allowWhitespace=false) {
  if(typeof value!=="string"||!value.length||(!allowWhitespace&&!value.trim())||value.length>max||
      (typeof value.isWellFormed==="function"&&!value.isWellFormed())||
      /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/.test(value))fail(code);
  return value;
}
function guestProjection(raw) {
  if(!object(raw)||Object.keys(raw).some(key=>!["text","regulation_cards","regulations_status","answer_highlights","source_conflict"].includes(key)))
    fail("invalid_service_response");
  const result={text:guestText(raw.text,MAX_GUEST_ANSWER)};
  if(Object.hasOwn(raw,"source_conflict")){
    if(typeof raw.source_conflict!=="boolean")fail("invalid_service_response");
    result.source_conflict=raw.source_conflict;
  }
  if(Object.hasOwn(raw,"answer_highlights")){
    const highlights=safeAnswerHighlights(result.text,raw.answer_highlights);
    if(highlights.length)result.answer_highlights=highlights;
  }
  if(Object.hasOwn(raw,"regulations_status")){
    if(!["ok","partial","clarify","not_found","out_of_scope","unavailable"].includes(raw.regulations_status))
      fail("invalid_service_response");
    result.regulations_status=raw.regulations_status;
  }
  if(Object.hasOwn(raw,"regulation_cards")){
    result.regulation_cards=projectSourceCards(raw.regulation_cards,{guest:true,fail});
  }
  return result;
}
function count(value,min,max) {
  if(!Number.isInteger(value) || value<min || value>max) fail("invalid_service_response");
  return value;
}
function termDates(table) {
  const {termStartDate,termEndDate}=table;
  const day=value=>{
    if(typeof value!=="string"||!/^\d{4}-\d{2}-\d{2}$/.test(value)||
        Number(value.slice(0,4))<1990||Number(value.slice(0,4))>2100) return NaN;
    const instant=Date.parse(value+"T00:00:00Z");
    return Number.isFinite(instant)&&new Date(instant).toISOString().slice(0,10)===value?instant:NaN;
  };
  const span=(day(termEndDate)-day(termStartDate))/86400000;
  return span>0&&span<=366?{termStartDate,termEndDate}:{};
}
function semesterId(value) {
  return Number.isSafeInteger(value)&&value>0?value:null;
}
function semesterOptions(table) {
  if(!Object.hasOwn(table,"semesters")) return {};
  const seen=new Set();
  const semesters=list(table.semesters,60).flatMap(raw=>{
    if(!object(raw)) return [];
    const id=semesterId(raw.id), name=label(raw.name,100);
    if(!id||!name||seen.has(id)) return [];
    seen.add(id);
    const dates=termDates({termStartDate:raw.startDate,termEndDate:raw.endDate});
    return [{id,name,startDate:dates.termStartDate??null,endDate:dates.termEndDate??null}];
  });
  const id=semesterId(table.semesterId);
  return {semesterId:id&&seen.has(id)?id:null,semesters};
}
function courseDetails(activity) {
  const out={};
  for(const key of ["courseType","building","campus","roomDescribe"]){
    if(Object.hasOwn(activity,key)) out[key]=label(activity[key],160);
  }
  if(Object.hasOwn(activity,"teachers")){
    const names=list(activity.teachers,24).flatMap(value=>{
      if(typeof value!=="string"||value.length>80) return [];
      const name=value.trim();
      return /^(?=.*\p{L})[\p{L}\p{M} .·・'’-]+$/u.test(name)?[name]:[];
    });
    out.teachers=[...new Set(names)];
  }
  if(Object.hasOwn(activity,"credits")){
    const value=activity.credits;
    out.credits=typeof value==="number"&&Number.isFinite(value)&&value>=0&&value<=100?value:null;
  }
  return out;
}
function tableUnits(table) {
  if(!Object.hasOwn(table,"units")) return {};
  const used=new Set();
  const time=value=>typeof value==="string"&&/^([01]\d|2[0-3]):[0-5]\d$/.test(value)?value:"";
  const units=list(table.units,30).flatMap(raw=>{
    if(!object(raw)||!Number.isInteger(raw.indexNo)||raw.indexNo<1||raw.indexNo>30||used.has(raw.indexNo)) return [];
    const name=label(raw.nameZh,80);
    if(!name) return [];
    used.add(raw.indexNo);
    return [{indexNo:raw.indexNo,nameZh:name,startTime:time(raw.startTime),endTime:time(raw.endTime)}];
  });
  return {units};
}
function tableFrom(value) {
  if(!Object.hasOwn(value,"table")) fail("invalid_service_response");
  if(value.table===null) return {table:null};
  const t=value.table;
  if(!object(t)) fail("invalid_service_response");
  const activities=list(t.activities,1000).map(a=>{
    if(!object(a)||typeof a.isExam!=="boolean") fail("invalid_service_response");
    const courseName=label(a.courseName,200);
    const startUnit=a.startUnit===null?null:count(a.startUnit,1,30);
    const endUnit=a.endUnit===null?null:count(a.endUnit,1,30);
    if(!courseName || (startUnit!==null && endUnit!==null && startUnit>endUnit)) fail("invalid_service_response");
    return {courseName,weekday:count(a.weekday,1,7),startTime:label(a.startTime,20),endTime:label(a.endTime,20),
      startUnit,endUnit,room:label(a.room,160),weeksStr:label(a.weeksStr,160),
      weekIndexes:[...new Set(list(a.weekIndexes,60).map(w=>count(w,1,60)))],isExam:a.isExam,...courseDetails(a)};
  });
  return {table:{semester:t.semester===null?null:label(t.semester,100),syncedAt:t.syncedAt===null?null:label(t.syncedAt,40),
    ...termDates(t),...semesterOptions(t),...tableUnits(t),
    ...(Object.hasOwn(t,"courseRemarks")?{courseRemarks:list(t.courseRemarks,120).map(row=>{
      if(!object(row))fail("invalid_service_response");
      return {courseName:label(row.courseName,200),remark:label(row.remark,500)};
    })}:{}),
    activities,warnings:list(t.warnings,20).map(w=>label(w,300)),unplaced:list(t.unplaced,300).map(item=>{
      if(!object(item)) fail("invalid_service_response");
      return {name:label(item.name,200)};
    })}};
}

function captchaImage(raw) {
  if (!raw) return null;
  if (typeof raw !== "string" || raw.length>320000) fail("invalid_service_response");
  const match=/^data:image\/(png|jpeg|gif);base64,([A-Za-z0-9+/]+={0,2})$/i.exec(raw);
  if (!match) fail("invalid_service_response");
  const bytes=Buffer.from(match[2],"base64");
  const ok=match[1].toLowerCase()==="png" ? bytes.subarray(0,8).equals(Buffer.from("89504e470d0a1a0a","hex")) :
    match[1].toLowerCase()==="jpeg" ? bytes.subarray(0,3).equals(Buffer.from("ffd8ff","hex")) :
    /^GIF8[79]a$/.test(bytes.subarray(0,6).toString("ascii"));
  if (!ok) fail("invalid_service_response");
  return raw;
}

const {createFullChat,readChatStream,safeAnswerHighlights,projectSourceCards}=require("./full-chat.cjs");

function createCampusClient({
  fullBackend=process.env.GUET_CAMPUS_FULL_BACKEND==="1",
  localRegulations=process.env.GUET_CAMPUS_LOCAL_REGULATIONS==="1",
  dashscopeProbe=process.env.GUET_CAMPUS_DASHSCOPE_PROBE==="1",
  dashscopeLive=process.env.GUET_CAMPUS_DASHSCOPE_LIVE==="1",
  directSend=process.env.GUET_CAMPUS_DASHSCOPE_DIRECT_SEND==="1",
  guestCloudToken=process.env.GUET_CAMPUS_GUEST_CLOUD_TOKEN,
  serviceOrigin = process.env.GUET_CAMPUS_SERVICE_ORIGIN,
  expectedMode = process.env.GUET_CAMPUS_EXPECT_MODE ?? "real-school",
  fetchImpl = globalThis.fetch, timeoutMs = 15000, now = Date.now,
} = {}) {
  const origin=MODES.has(expectedMode)&&(!dashscopeProbe||(fullBackend&&expectedMode==="synthetic-school"&&!dashscopeLive))&&(!localRegulations||fullBackend)&&(!dashscopeLive||fullBackend)&&(!directSend||dashscopeLive)?parseOrigin(serviceOrigin):null;
  const guestCloud=!!(origin&&dashscopeLive&&/^[a-f0-9]{64}$/.test(guestCloudToken??""));
  const privateOps=new Set(),services=createServices(fail);
  const network=new Set();
  let login=null, pending=null, authGeneration=0, authOp=null, dead=false, offline=false, expired=false;
  let portalKey=randomBytes(32); const portalLinks=new Map();
  let serviceMode,healthProbe,portalMfaUntil=0,portalMfaBusy=false,mailPreview=null,mailVerification=null,verifiedMailbox=null,emailVerificationBusy=false,currentTermScope=null;

  let chatAvailable=false;
  const full=createFullChat({enabled:fullBackend,dashscopeProbe,dashscopeLive,directSend,fail,services,withSession});
  async function withSession(fn, controller=new AbortController()){
    ensureLive();expireIfNeeded();
    const bound=login, generation=authGeneration;
    if(!bound) fail(expired?"session_expired":"sign_in_required");
    const live=()=>{
      expireIfNeeded();
      if(controller.signal.aborted||login?.token!==bound.token||generation!==authGeneration) fail(expired?"session_expired":"cancelled");
    };
    privateOps.add(controller);
    try {
      await verifyService();live();
      const result=await fn(async(path,options)=>{
        live();
        return (await send(origin+path,{...options,auth:bound,controller,wait:options.stream?120000:timeoutMs})).payload;
      },live,chatAvailable);
      live();
      return result;
    } finally { privateOps.delete(controller); }
  }
  function statusValue() {
    expireIfNeeded();
    return {configured:!!origin,authAvailable:!!serviceMode,
      ...(origin?{authOrigin:origin}:{}),...(serviceMode?{serviceMode}:{}),
      ...(fullBackend?{fullBackend:true,chatAvailable:!!serviceMode&&chatAvailable,...(serviceMode&&!dashscopeProbe?{guestChatAvailable:true,...(guestCloud?{guestCloudInterpretation:true}:{})}:{}),...(dashscopeProbe&&serviceMode?{dashscopeProbe:true}:{}),...(dashscopeLive&&serviceMode?{dashscopeLive:true,...(directSend?{dashscopeDirectSend:true}:{})}:{})}:{}),
      authenticated:!!login&&!!serviceMode,state:!origin?"unconfigured":!serviceMode||offline?"offline":login?"authenticated":expired?"expired":"guest",
      ...(login?.name?{name:login.name}:{})};
  }
  function ensureLive() { if(dead) fail("cancelled"); }
  function resetPortalLinks() {
    portalLinks.clear();
    portalKey=randomBytes(32);
  }
  function expiryReset(isExpired) {
    guestSessions.clear();
    full.reset();
    resetPortalLinks();
    login=null;pending=null;portalMfaUntil=0;verifiedMailbox=null;mailPreview=null;mailVerification=null;currentTermScope=null;expired=isExpired;
    for(const controller of privateOps) controller.abort();
  }
  function expireIfNeeded() {
    if(login && login.expires<=now()) expiryReset(true);
    if(pending && pending.expires<=now()) pending=null;
  }
  function authAction() {
    ensureLive();expireIfNeeded();
    if (!origin) fail("auth_unavailable");
    if (authOp) fail("auth_busy");
    const entry={version:authGeneration,controller:new AbortController()};
    authOp=entry;
    return entry;
  }
  function finishAuth(entry) { if(authOp===entry) authOp=null; }
  function checkAction(entry) {
    if(dead || entry.controller.signal.aborted || authGeneration!==entry.version) fail("cancelled");
  }

  async function readBody(response, controller,array=false,maxBody=MAX_BODY) {
    const type=response.headers.get("content-type")?.split(";")[0].trim().toLowerCase();
    if (type!=="application/json") fail("invalid_service_response");
    const declared=response.headers.get("content-length");
    if (declared!==null && (!/^\d+$/.test(declared)||Number(declared)>maxBody)) fail("response_too_large");
    if (!response.body || typeof response.body.getReader!=="function") fail("invalid_service_response");
    const chunks=[];
    const reader=response.body.getReader();
    let bytes=0, done=false;
    try {
      for (;;) {
        const chunk=await reader.read();
        if(controller.signal.aborted) fail("cancelled");
        if(chunk.done){done=true;break;}
        if (!(chunk.value instanceof Uint8Array)) fail("invalid_service_response");
        bytes+=chunk.value.byteLength;
        if(bytes>maxBody) fail("response_too_large");
        chunks.push(chunk.value);
      }
    } finally {
      if(!done) void reader.cancel().catch(()=>{});
      reader.releaseLock();
    }
    try {
      const payload=JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(Buffer.concat(chunks,bytes)));
      if(array?!Array.isArray(payload):!object(payload)) fail("invalid_service_response");
      return payload;
    } catch (error) {
      if(error instanceof CampusClientError) throw error;
      fail("invalid_service_response");
    }
  }

  async function send(endpoint,{method="POST",body={},auth=null,controller=new AbortController(),wait=timeoutMs,array=false,stream=null,guestComposer=false,guestSession=null,form=null,binary=null,portalEvents=false,maxBody=MAX_BODY}={}) {
    ensureLive();
    if(controller.signal.aborted) fail("cancelled");
    if(new URL(endpoint).origin!==origin) fail("auth_unavailable");
    const headers={accept:(portalEvents||stream)?"text/event-stream":"application/json"};
    if(method!=="GET" && method!=="DELETE"&&!form) headers["content-type"]="application/json";
    if(binary)headers.accept=binary.join(",");
    if(guestComposer) {
      if(auth||method!=="POST"||![origin+PATHS.guestChat,origin+PATHS.guestChatStream].includes(endpoint))fail("invalid_operation");
      headers["X-GUET-Guest-Composer"]="v1";
      if(guestCloud){
        headers["X-GUET-Guest-Cloud"]=guestCloudToken;
        if(guestSession)headers["X-GUET-Guest-Session"]=guestSession;
      }
    }
    if(auth) {
      headers.cookie=COOKIE+"="+auth.token;
      if(method!=="GET") headers["x-csrf-token"]=auth.csrf;
    }
    let timedOut=false;
    const timer=setTimeout(()=>{timedOut=true;controller.abort();},wait);
    network.add(controller);
    let resp;
    try {
      resp=await fetchImpl(endpoint,{method,headers,body:method==="GET"||method==="DELETE"?undefined:form??JSON.stringify(body),
        redirect:"manual",credentials:"omit",cache:"no-store",referrerPolicy:"no-referrer",signal:controller.signal});
      if(controller.signal.aborted) fail(timedOut?"timeout":"cancelled");
      if(!resp || !resp.headers || resp.redirected || (resp.url && resp.url!==endpoint)
          || (resp.status>=300 && resp.status<400)) fail("unsafe_redirect");
      offline=false;
      if(resp.status!==200 && !(resp.status===202 && auth && endpoint===origin+MAIL+"/send" && ["synthetic-school","real-school"].includes(expectedMode))){
        const route=new URL(endpoint).pathname;
        const portal=auth&&route.startsWith(PORTAL+"/");
        const email=auth&&(route===MAIL||route.startsWith(MAIL+"/"));
        if(!auth && ((route===PATHS.verifyCode && [410,422].includes(resp.status))
            || (route===PATHS.requestCode && [400,410,503].includes(resp.status)))) {
          const {error}=await readBody(resp,controller);
          if(resp.status===410&&error==="challenge_expired") fail(error);
          if(route===PATHS.verifyCode&&resp.status===422&&error==="invalid_code") fail(error);
          if(route===PATHS.requestCode&&[400,503].includes(resp.status)&&error==="school_code_not_sent") fail(error);
          fail("request_rejected");
        }
        if(portal&&[400,409,428,429,502,503].includes(resp.status)) {
          const error=await readBody(resp,controller);
          if(PORTAL_ERRORS.has(error.error)) {
            if(resp.status===428) resetPortalLinks();
            fail(error.error);
          }
          if(resp.status===428&&error.error==="school_session_expired") {
            if(login?.token===auth.token) expiryReset(true);
            fail("session_expired");
          }
          // An unrecognized portal-specific step is not authority to invalidate the whole school login.
          if(resp.status===428) fail("portal_unavailable");
          fail(resp.status>=500?"service_unavailable":"request_rejected");
        }
        if(email&&[400,403,409,410,422,429,502,503].includes(resp.status)) {
          const error=await readBody(resp,controller);
          if(MAIL_ERRORS.has(error.error)) fail(error.error);
          fail(resp.status===503?"service_unavailable":"request_rejected");
        }
        if(auth&&route==="/api/campus/profile"&&resp.status===422) {
          const error=await readBody(resp,controller);
          if(error.error==="invalid_display_name") fail("invalid_display_name");
          fail("request_rejected");
        }
        if(auth&&route==="/api/campus/chat"&&[422,502,503].includes(resp.status)) {
          const error=await readBody(resp,controller);
          if(CHAT_ERRORS.has(error.error)) fail(error.error);
          fail("request_rejected");
        }
        if(auth&&route===PATHS.syncCourseTable&&resp.status===400) {
          const error=await readBody(resp,controller);
          if(error.error==="invalid_school_semester") fail("invalid_school_semester");
          fail("request_rejected");
        }
        if(resp.status===401 || (auth && resp.status===428)) {
          if(auth) {
            if(login?.token===auth.token) expiryReset(true);
            fail("session_expired");
          }
          fail("authentication_failed");
        }
        if(resp.status===403) fail("access_denied");
        if(dashscopeLive&&route==="/api/chat"&&resp.status===422){
          const {error}=await readBody(resp,controller);
          if(error?.error==="dashscope_sensitive_input")fail("dashscope_sensitive_input");
        }
        if(fullBackend&&[400,409,422,503].includes(resp.status)&& /^\/api\/(chat|conversations(?:\/.*)?)$/.test(route)) fail(resp.status===503?"campus_model_unavailable":"request_rejected");
        if(resp.status===404) fail("service_unavailable");
        if(resp.status===429) fail("rate_limited");
        if(resp.status===502 && auth && (endpoint===origin+PATHS.courseTable || endpoint===origin+PATHS.syncCourseTable)) {
          // Fixed contract only. Never expose the upstream body or text to IPC.
          const error=await readBody(resp,controller);
          if(COURSE_ERRORS.has(error.error)) fail(error.error);
        }
        if(resp.status>=500) {offline=true;fail("offline");}
        fail("request_rejected");
      }
      if(portalEvents){
        if(endpoint!==origin+PORTAL+'/stream'||!auth||!resp.headers.get('content-type')?.startsWith('text/event-stream')||!resp.body)fail('invalid_service_response');
        const reader=resp.body.getReader(), decoder=new TextDecoder('utf-8',{fatal:true});let buf='';
        try{for(;;){const chunk=await reader.read();if(chunk.done)return {payload:{kind:'idle'}};
          buf+=decoder.decode(chunk.value,{stream:true});buf=buf.replace(/\r\n/g,'\n');if(buf.length>32768)fail('invalid_service_response');
          let end;while((end=buf.indexOf('\n\n'))>=0){const lines=buf.slice(0,end).split('\n');buf=buf.slice(end+2);
            if(!lines.includes('event: portal'))continue;const data=lines.find(l=>l.startsWith('data:'));if(!data)continue;
            const k=JSON.parse(data.slice(5)).kind;
            if(['portal','resync','expired'].includes(k))return {payload:{kind:k}};
          }
        }}finally{void reader.cancel().catch(()=>{});reader.releaseLock()}
      }
      if(binary){const mime=(resp.headers.get("content-type")||"").split(";")[0].trim();if(!binary.includes(mime)||!resp.body)fail("invalid_service_response");const parts=[];let total=0;for await(const chunk of resp.body){total+=chunk.length;if(total>16*1024*1024)fail("response_too_large");parts.push(chunk)}return {payload:Buffer.concat(parts),headers:resp.headers};}
      const payload=stream?await readChatStream(resp,controller,stream,fail):await readBody(resp,controller,array,guestComposer?768*1024:maxBody);
      return {payload,headers:resp.headers};
    } catch(error) {
      if(timedOut){offline=true;fail("timeout");}
      if(error instanceof CampusClientError) throw error;
      if(controller.signal.aborted) fail("cancelled");
      offline=true;fail("offline");
    } finally {
      clearTimeout(timer);
      network.delete(controller);
      if(resp?.body && !resp.body.locked) void resp.body.cancel().catch(()=>{});
    }
  }

  async function verifyService() {
    ensureLive();
    if(!origin) fail("auth_unavailable");
    if(!healthProbe) {
      healthProbe=(async()=>{
        try {
          const {payload}=await send(origin+(fullBackend?"/api/desktop/health":PATHS.health),{method:"GET",wait:Math.min(timeoutMs,5000)});
          ensureLive();
          if(Object.keys(payload).sort().join(",")!==(fullBackend?(dashscopeLive?(directSend?"dashscope_direct_send,dashscope_live,mode,model,model_live,model_provider,rag,schedule,school_auth,service,status":"dashscope_live,mode,model,model_live,model_provider,rag,schedule,school_auth,service,status"):dashscopeProbe?"dashscope_probe,mode,model,rag,schedule,school_auth,service,status":"mode,model,rag,schedule,school_auth,service,status"):HEALTH_KEYS) ||
              (fullBackend&&typeof payload.model!=="boolean") || (dashscopeProbe&&(payload.dashscope_probe!==true||payload.model!==true)) ||
              (dashscopeLive&&(payload.dashscope_live!==true||payload.model_live!==true||payload.model_provider!=="dashscope"||payload.model!==true||(directSend&&payload.dashscope_direct_send!==true))) || payload.status!=="ok"
              || payload.service!==(fullBackend?"guet-full-desktop-v1":"guet-campus-mfa-086-preview") || payload.mode!==expectedMode
              || payload.rag!==localRegulations || payload.school_auth!==true || payload.schedule!==true)
            fail("service_mode_mismatch");
          serviceMode=payload.mode;
          chatAvailable=fullBackend&&payload.model;
        } catch(error) {
          serviceMode=undefined;
          if(["service_mode_mismatch","unsafe_redirect","invalid_service_response","service_unavailable"].includes(error.code))
            expiryReset(!!login||expired);
          throw error;
        } finally { healthProbe=null; }
      })();
    }
    await healthProbe;
  }

  async function status(input={}) {
    exactKeys(input,["verify"],[]);
    if(input.verify!==undefined && typeof input.verify!=="boolean") fail("invalid_input");
    if(!origin) return statusValue();
    try { await verifyService(); }
    catch { return statusValue(); }
    if(!input.verify || !login) return statusValue();
    const entry=authAction(), current=login;
    try {
      const {payload}=await send(origin+PATHS.me,{method:"GET",auth:current,controller:entry.controller});
      checkAction(entry);
      if(payload.role!=="user" || !HEX64.test(payload.csrf_token||"")) fail("invalid_service_response");
      login={...current,csrf:payload.csrf_token,name:displayName(payload.name,current.accountDigest)};
      return statusValue();
    } finally {finishAuth(entry);}
  }

  function projection(payload,username,reauth){
    const id=challengeId(payload.challenge_id,"invalid_service_response");
    const expires_in=count(payload.expires_in,1,600);
    return {id,username,expires:now()+expires_in*1000,expires_in,reauth,
      captcha_required:!reauth&&payload.captcha_required===true,
      codeAllowed:reauth&&payload.can_send_code===true};
  }

  async function releaseChallenge(previous,controller) {
    const {payload}=await send(origin+PATHS.cancelChallenge,{body:{username:previous.username,challenge_id:previous.id},
      controller,wait:Math.min(timeoutMs,3500)});
    if(payload.ok!==true) fail("invalid_service_response");
    return {ok:true};
  }

  async function challenge(input) {
    exactKeys(input,["username"]);
    const username=loginId(input.username);
    expireIfNeeded();
    if(login) fail("already_authenticated");
    const entry=authAction(), previous=pending;
    pending=null;
    try {
      await verifyService();
      checkAction(entry);
      if(previous) await releaseChallenge(previous,entry.controller);
      checkAction(entry);
      const {payload}=await send(origin+PATHS.challenge,{body:{username},controller:entry.controller});
      checkAction(entry);
      const next=projection(payload,username,false);
      const captcha_image=captchaImage(payload.captcha_image);
      pending=next;
      return {challenge_id:next.id,captcha_required:next.captcha_required,captcha_image,expires_in:next.expires_in};
    } finally {finishAuth(entry);}
  }

  function validatePending(username, id) {
    expireIfNeeded();
    if(!pending || pending.id!==id || pending.username!==username) fail("challenge_required");
    return pending;
  }

  function acceptSchoolLogin(payload,headers,username){
    guestSessions.clear();
    if(!object(payload.user) || payload.user.role!=="user" || !HEX64.test(payload.csrf_token||"")) fail("invalid_service_response");
    const cookie=cookieFrom(headers,now);
    const digest=accountDigest(username);
    login={...cookie,csrf:payload.csrf_token,accountDigest:digest,name:displayName(payload.user.name,digest)};
    pending=null;expired=false;
    return statusValue();
  }

  async function signIn(input) {
    exactKeys(input,["username","password","challenge_id","captcha"],["username","password","challenge_id"]);
    const username=loginId(input.username), id=challengeId(input.challenge_id), password=plain(input.password,1,256);
    const captcha=plain(input.captcha??"",0,40);
    const previous=validatePending(username,id);
    if(previous.reauth) fail("challenge_required");
    if(previous.captcha_required&&!captcha) fail("challenge_input_required");
    const entry=authAction();
    // An initial password challenge is one-shot; a lost response does not revive it.
    pending=null;
    try {
      await verifyService();
      checkAction(entry);
      const {payload,headers}=await send(origin+PATHS.signIn,{body:{username,challenge_id:id,password,captcha},controller:entry.controller});
      checkAction(entry);
      if(payload.reauth_required===true){
        const next=projection(payload,username,true);
        if(next.id===id) fail("invalid_service_response");
        pending=next;
        return {authenticated:false,reauth_required:true,challenge_id:next.id,
          channel:accountName(payload.channel),can_send_code:next.codeAllowed,expires_in:next.expires_in};
      }
      return acceptSchoolLogin(payload,headers,username);
    } finally {finishAuth(entry);}
  }

  async function verifyCode(input) {
    exactKeys(input,["username","challenge_id","code"]);
    const username=loginId(input.username), id=challengeId(input.challenge_id), code=plain(input.code,1,40).trim();
    if(!code || /\s/u.test(code)) fail("invalid_input");
    const previous=validatePending(username,id);
    if(!previous.reauth) fail("challenge_required");
    const entry=authAction();
    pending=null;
    try {
      await verifyService();
      checkAction(entry);
      const {payload,headers}=await send(origin+PATHS.verifyCode,{body:{username,challenge_id:id,code},controller:entry.controller});
      checkAction(entry);
      return acceptSchoolLogin(payload,headers,username);
    } catch(error) {
      // A same-attempt explicit bad code alone can be retried, without extending its original TTL.
      if(error.code==="invalid_code" && entry.version===authGeneration && !entry.controller.signal.aborted){
        if(previous.expires<=now()) fail("challenge_expired");
        pending=previous;
      }else if(entry.version===authGeneration&&serviceMode&&!dead) {
        void releaseChallenge(previous).catch(()=>{});
      }
      throw error;
    } finally {finishAuth(entry);}
  }

  async function requestCode(input) {
    exactKeys(input,["username","challenge_id"]);
    const username=loginId(input.username), id=challengeId(input.challenge_id);
    const p=validatePending(username,id);
    if(!p.reauth||!p.codeAllowed) fail("challenge_required");
    if(p.nextCodeAt>now()) fail("rate_limited");
    const entry=authAction();
    try {
      await verifyService();
      checkAction(entry);
      validatePending(username,id);
      const {payload}=await send(origin+PATHS.requestCode,{body:{username,challenge_id:id},controller:entry.controller});
      checkAction(entry);
      if(payload.ok!==true) fail("invalid_service_response");
      p.nextCodeAt=now()+60_000;
      return {ok:true};
    } catch(error) {
      if(error.code==="challenge_expired" && pending===p) pending=null;
      throw error;
    } finally {finishAuth(entry);}
  }

  async function cancelChallenge(input) {
    exactKeys(input,["username","challenge_id"]);
    const username=loginId(input.username), id=challengeId(input.challenge_id);
    if(!pending || pending.id!==id || pending.username!==username) return {ok:true};
    ensureLive();
    if(authOp) fail("auth_busy");
    const previous=pending;
    pending=null;
    if(serviceMode) void releaseChallenge(previous).catch(()=>{});
    return {ok:true};
  }

  async function signOut(input={}) {
    exactKeys(input,[],[]);
    ensureLive();
    expireIfNeeded();
    const current=login, previous=pending;
    authGeneration++;
    if(authOp) authOp.controller.abort();
    authOp=null;
    expiryReset(false);
    if(previous&&serviceMode) void releaseChallenge(previous).catch(()=>{});
    if(!current) return statusValue();
    const entry=authAction();
    try {
      await verifyService();
      checkAction(entry);
      const {payload}=await send(origin+PATHS.signOut,{auth:current,controller:entry.controller});
      if(payload.ok!==true) fail("invalid_service_response");
    } catch(error) {
      // Always disconnect locally. Do not claim the service revoked the session.
      if(error.code!=="session_expired") return {...statusValue(),serverSignedOut:false};
    } finally {finishAuth(entry);}
    return {...statusValue(),serverSignedOut:true};
  }

  async function invokeService(service,input={},name="") {
    ensureLive();expireIfNeeded();
    const bound=login;
    if(!bound) fail(expired?"session_expired":"sign_in_required");
    const body=service.parse(input,expectedMode);
    const verifyingEmail=name==="requestEmailVerification"||name==="verifyEmail",gen=authGeneration;
    if(verifyingEmail&&emailVerificationBusy) fail("auth_busy");
    let previewForCapture,priorVerification;
    if(name==="simulateEmail"||name==="sendReviewedEmail") {
      previewForCapture=mailPreview;
      mailPreview=null;
      if(!previewForCapture||previewForCapture.token!==bound.token||previewForCapture.until<=now()||
          previewForCapture.sources!==JSON.stringify(body.sources)||previewForCapture.id!==body.previewId||previewForCapture.recipient!==verifiedMailbox||previewForCapture.mode!==expectedMode)
        fail("email_preview_required");
    } else if(name==="previewEmail"||name==="saveEmailSettings"||name==="requestEmailVerification"||name==="verifyEmail") {
      mailPreview=null;
    }
    if(name==="requestEmailVerification") mailVerification=null;
    if(name==="verifyEmail") {
      priorVerification=mailVerification;
      mailVerification=null;
      if(!priorVerification||priorVerification.token!==bound.token||priorVerification.until<=now()) fail("email_verification_required");
    }
    const mfa=name==="portalMfaStart"||name==="portalMfaVerify";
    if(mfa&&portalMfaBusy) fail("auth_busy");
    if(name==="portalMfaVerify"&&now()>=portalMfaUntil) fail("portal_mfa_expired");
    if(mfa) {
      portalMfaBusy=true;
      portalMfaUntil=0;
    }
    if(verifyingEmail) emailVerificationBusy=true;
    const controller=new AbortController();
    privateOps.add(controller);
    try {
      await verifyService();
      expireIfNeeded();
      if(controller.signal.aborted||login?.token!==bound.token) fail(expired?"session_expired":"cancelled");
      const {payload}=await send(origin+service.path,{method:service.method,body,auth:bound,controller,array:service.array,
        wait:service.path===PATHS.syncCourseTable?Math.max(60000,timeoutMs):Math.max(30000,timeoutMs)});
      expireIfNeeded();
      if(controller.signal.aborted||login?.token!==bound.token) fail(expired?"session_expired":"cancelled");
      const staged=new Map(),seen=new Set();
      const result=service.project(payload,expectedMode,(source,upstreamId,kind,link)=>{
        const key=createHmac("sha256",portalKey).update(source+"\u0000"+upstreamId).digest("hex").slice(0,32);
        if(seen.has(key)) fail("invalid_service_response");
        seen.add(key);
        if(link) staged.set(key,{link,source,kind,until:Math.min(bound.expires,now()+5*60*1000),token:bound.token});
        return {id:key,canOpen:!!link};
      });
      if(service.scopes) {
        for(const [id,row] of portalLinks) if(service.scopes.includes(row.source)) portalLinks.delete(id);
        for(const [id,row] of staged) portalLinks.set(id,row);
      }
      if((name==="profileIdentity"||name==="updateProfileName")&&accountDigest(result.displayName)===bound.accountDigest)
        result.displayName="校园账号";
      if(name==="portalMfaStart"&&result.required) portalMfaUntil=now()+3*60*1000;
      if(name==="emailSettings"||name==="verifyEmail"||name==="saveEmailSettings") verifiedMailbox=result.verified_email||null;
      if(name==="requestEmailVerification")
        mailVerification={token:bound.token,until:now()+result.expires_in*1000,mistakes:0};
      if(name==="previewEmail") {
        if(JSON.stringify(result.sources)!==JSON.stringify(body.sources)) fail("invalid_service_response");
        if(result.delivery_available&&result.previewId&&result.recipient&&result.recipient===verifiedMailbox&&
            (expectedMode!=="synthetic-school"||result.recipient===FIXTURE_EMAIL)) {
          const digest=createHash("sha256").update(result.subject+"\n"+result.body,"utf8").digest("hex");
          mailPreview={token:bound.token,until:now()+5*60*1000,sources:JSON.stringify(body.sources),id:result.previewId,recipient:result.recipient,mode:expectedMode,
            digest,status:result.source_status};
        }
      }
      if(name==="simulateEmail"&&(result.capture_sha256!==previewForCapture.digest||
          Object.keys(result.sources).length!==body.sources.length||
          !body.sources.every(source=>result.sources[source]===previewForCapture.status[source])))
        fail("invalid_service_response");
      if(name==="sendReviewedEmail"&&(!Array.isArray(result.sources)||JSON.stringify(result.sources)!==previewForCapture.sources)) fail("invalid_service_response");
      return result;
    } catch(error) {
      if(name==="verifyEmail"&&error.code==="email_verification_invalid"&&authGeneration===gen&&
          !controller.signal.aborted&&login?.token===bound.token&&priorVerification.until>now()&&priorVerification.mistakes<4)
        mailVerification={...priorVerification,mistakes:priorVerification.mistakes+1};
      throw error;
    } finally {
      privateOps.delete(controller);
      if(mfa) portalMfaBusy=false;
      if(verifyingEmail) emailVerificationBusy=false;
    }
  }
  const courseTable=input=>invokeService({path:PATHS.courseTable,method:"GET",
    parse:args=>{exactKeys(args,[]);return {};},project:tableFrom},input);
  async function syncCourseTable(input={}) {
    const selected=Object.hasOwn(input??{},"semesterId");
    return invokeService({path:PATHS.syncCourseTable,method:"POST",parse:args=>{
      exactKeys(args,["semesterId"],[]);
      if(!selected) {
        currentTermScope=null;
        return {};
      }
      const id=semesterId(args.semesterId);
      if(!id) fail("invalid_input");
      if(currentTermScope?.token!==login?.token||!currentTermScope?.ids.has(id)) fail("invalid_school_semester");
      return {semesterId:id};
    },project:raw=>{
      const result=tableFrom(raw);
      const t=result.table;
      if(selected && t?.semesterId!==input.semesterId) fail("invalid_service_response");
      if(!selected && t?.semesterId && login?.token)
        currentTermScope={token:login.token,ids:new Set(t.semesters.map(term=>term.id))};
      return result;
    }},input);
  }
  let guestRun=null,guestGeneration=-1;
  const guestSessions=new Map();
  const guestId=id=>{
    if(typeof id!=="string"||!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id))
      fail("invalid_input");
    return id;
  };
  async function runGuest(input,emit,streamed=false) {
    exactKeys(input,streamed?["message","streamId","sessionId"]:["message","sessionId"],
      streamed?["message","streamId"]:["message"]);
    const streamId=streamed?guestId(input.streamId):null;
    const sessionId=Object.hasOwn(input,"sessionId")?guestId(input.sessionId):null;
    if(streamed&&typeof emit!=="function")fail("invalid_input");
    const message=guestText(input.message,480,"invalid_input");
    if(message!==message.trim()||[...message].length>240)fail("invalid_input");
    const body={message};
    ensureLive();expireIfNeeded();
    if(!origin||!fullBackend||dashscopeProbe)fail("service_unavailable");
    if(login)fail("already_authenticated");
    if(authOp||guestRun)fail("rate_limited");
    const controller=new AbortController(),generation=authGeneration;
    const check=()=>{
      if(controller.signal.aborted||login||authOp||generation!==authGeneration)fail("cancelled");
    };
    if(guestGeneration!==generation){guestSessions.clear();guestGeneration=generation;}
    let guestSession=null;
    if(sessionId&&guestCloud){
      guestSession=guestSessions.get(sessionId)??randomBytes(32).toString("hex");
      guestSessions.delete(sessionId);guestSessions.set(sessionId,guestSession);
      while(guestSessions.size>50)guestSessions.delete(guestSessions.keys().next().value);
    }
    const entry={streamId,controller},wait=guestCloud?185000:60000;
    guestRun=entry;
    privateOps.add(controller);
    try {
      await verifyService();check();
      if(!streamed){
        const {payload}=await send(origin+PATHS.guestChat,{body,controller,guestComposer:true,guestSession,wait});
        check();
        return guestProjection(payload);
      }
      let result=null,answer="",statuses=0;
      const publish=(kind,value={})=>emit({streamId,kind,...value});
      await send(origin+PATHS.guestChatStream,{body,controller,guestComposer:true,guestSession,wait,stream:frame=>{
        check();
        if(result||Object.keys(frame).length!==1)fail("invalid_service_response");
        if(Object.hasOwn(frame,"status")){
          if(++statuses>16)fail("invalid_service_response");
          publish("guest_status",{text:guestText(frame.status,160)});
        }else if(Object.hasOwn(frame,"delta")){
          const text=guestText(frame.delta,MAX_GUEST_ANSWER,"invalid_service_response",true);
          answer+=text;
          if(answer.length>MAX_GUEST_ANSWER)fail("response_too_large");
          publish("delta",{text});
        }else if(Object.hasOwn(frame,"replace")){
          answer=frame.replace===""?"":guestText(frame.replace,MAX_GUEST_ANSWER,"invalid_service_response",true);
          publish("replace",{text:answer});
        }else if(Object.hasOwn(frame,"result")){
          result=guestProjection(frame.result);
          if(result.text!==answer)fail("invalid_service_response");
        }else fail("invalid_service_response");
      }});
      check();
      if(!result)fail("invalid_service_response");
      publish("guest_result",{result});
      publish("guest_done");
      return {completed:true,result};
    } finally {
      if(guestRun===entry)guestRun=null;
      privateOps.delete(controller);
    }
  }
  const guestChat=(input={})=>runGuest(input,null);
  const guestChatStream=(input={},emit)=>runGuest(input,emit,true);
  function cancelGuestChatStream(input={}){
    exactKeys(input,["streamId"]);
    const streamId=guestId(input.streamId),entry=guestRun;
    if(entry?.streamId!==streamId)return {cancelled:false};
    entry.controller.abort();
    return {cancelled:true};
  }
  const parityMethods=Object.fromEntries(Object.entries(services).map(([name,service])=>[name,input=>invokeService(service,input,name)]));
  // Main's user-activated IPC handler is the sole caller. Never expose the URL
  // through the normal client request table or renderer payloads.
  async function preparePortalOpen(input){
    exactKeys(input,["id","source"]);
    if(typeof input.id!=="string"||!/^[a-f0-9]{32}$/.test(input.id)||!PORTAL_SOURCES.includes(input.source)) fail("invalid_input");
    ensureLive();expireIfNeeded();
    const bound=login, key=portalKey;
    if(!bound) fail(expired?"session_expired":"sign_in_required");
    const entry=portalLinks.get(input.id);
    if(!entry||entry.source!==input.source||entry.token!==bound.token||entry.until<=now()) fail("portal_item_unavailable");
    await verifyService();
    expireIfNeeded();
    if(login?.token!==bound.token||key!==portalKey||portalLinks.get(input.id)!==entry||entry.until<=now())
      fail(expired?"session_expired":"portal_item_unavailable");
    const target=trustedPortalLink(entry.link,entry.source,entry.kind);
    if(!target) fail("portal_item_unavailable");
    return serviceMode==="real-school"?{target,simulated:false}:{simulated:true};
  }
  function abandonRenderer() {
    guestSessions.clear();
    full.reset();
    resetPortalLinks();
    authGeneration++;
    authOp?.controller.abort();
    authOp=null;
    const previous=pending;
    pending=null;
    if(previous&&serviceMode) void releaseChallenge(previous).catch(()=>{});
    portalMfaUntil=0;
    mailPreview=null;
    mailVerification=null;verifiedMailbox=null;
    currentTermScope=null;
    for(const controller of privateOps) controller.abort();
  }

  function dispose() {
    dead=true;authGeneration++;
    for(const controller of network) controller.abort();
    expiryReset(false);
    authOp=null;
  }
  let portalWatcher;
  async function portalWait(a={}){exactKeys(a,[]);ensureLive();expireIfNeeded();const bound=login;if(!bound)fail('sign_in_required');if(portalWatcher)fail('auth_busy');
    const controller=new AbortController();portalWatcher=controller;privateOps.add(controller);
    try{await verifyService();if(controller.signal.aborted||login!==bound)fail('cancelled');
      const {payload}=await send(origin+PORTAL+'/stream',{method:'GET',auth:bound,controller,wait:45000,portalEvents:true});
      expireIfNeeded();if(login?.token!==bound.token)fail('cancelled');return payload;
    }catch(err){if(err.code==='timeout'&&login?.token===bound.token){offline=false;return {kind:'idle'}}throw err}
    finally{privateOps.delete(controller);if(portalWatcher===controller)portalWatcher=undefined}
  }
  function cancelPortalWait(a={}){exactKeys(a,[]);portalWatcher?.abort();return {cancelled:!!portalWatcher}}
  const methods={portalWait,cancelPortalWait,status,challenge,signIn,verifyCode,requestCode,cancelChallenge,signOut,courseTable,syncCourseTable,guestChat,guestChatStream,cancelGuestChatStream,...parityMethods,...full.methods};
  function request(op,args,onEvent) {
    if(fullBackend&&op==="chatTurn") fail("invalid_operation");
    if(!Object.hasOwn(methods,op)) fail("invalid_operation");
    return methods[op](args,onEvent);
  }
  return Object.freeze({...methods,request,dispose,abandonRenderer,preparePortalOpen});
}

module.exports={createCampusClient,CampusClientError,GuetClientError:CampusClientError};
