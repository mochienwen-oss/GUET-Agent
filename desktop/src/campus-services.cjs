"use strict";

const PORTAL_ORIGIN="https://courses.guet.edu.cn";
const PORTAL_HOME=PORTAL_ORIGIN+"/user/index#/";
const PORTAL_BULLETINS=PORTAL_ORIGIN+"/bulletin-list/#/?type=course";
const PORTAL_SOURCES=["todo","bulletin","notification"];
function trustedPortalLink(raw,source,kind) {
  if(typeof raw!=="string"||raw.length>130||!PORTAL_SOURCES.includes(source)) return null;
  if(source==="bulletin" || (source==="notification"&&kind==="bulletin"))
    return raw===PORTAL_BULLETINS?raw:null;
  if(raw===PORTAL_HOME) return raw;
  if(source==="notification"&&kind==="grade") return null;
  const exact=/^https:\/\/courses\.guet\.edu\.cn\/course\/[1-9]\d{0,15}\/(learning-activity|homework)$/.exec(raw);
  if(!exact||exact[0]!==raw) return null;
  const suffix=source==="notification"&&kind==="homework"?"homework":"learning-activity";
  return exact[1]===suffix?raw:null;
}

const MAIL="/api/profile/email-notifications";
const PORTAL="/api/portal";
const CAPABILITIES="/api/campus/capabilities";
const SOURCES=["notification","todo","exam"];
const MAIL_STATUS=["ok","failed","needs_login","not_synced"];
const FIXTURE_EMAIL="fixture@example.invalid";
const MAIL_ERRORS=new Set(["mail_not_configured","email_preview_required","email_verification_required","email_verification_expired",
  "email_verification_invalid","email_verification_throttled","email_capture_unavailable","email_preview_unavailable",
  "simulation_recipient_required"]);
const PORTAL_ERRORS=new Set(["portal_mfa_required","portal_school_login_required","portal_mfa_expired","portal_unavailable",
  "portal_mfa_challenge_active","portal_origin_unavailable","portal_mfa_method_unavailable","portal_read_unavailable"]);
const CHAT_ERRORS=new Set(["campus_model_unavailable","invalid_campus_tool_call","invalid_classroom_tool_arguments","campus_tool_unavailable"]);
const COURSE_ERRORS=new Set(["current_semester_unverified","invalid_school_schedule"]);

function createServices(fail){
  let mailAvailability=null; // Server-advertised availability is not a send authorization.
  const object=(v,code="invalid_service_response")=>{
    if(!v||typeof v!=="object"||Array.isArray(v)) fail(code);
    return v;
  };
  function keys(value,required,allowed=required){
    object(value,"invalid_input");
    if(Object.keys(value).some(k=>!allowed.includes(k))||required.some(k=>!Object.hasOwn(value,k))) fail("invalid_input");
    return value;
  }
  function string(value,max,min=0){
    if(typeof value!=="string"||value.length<min||value.length>max||
      /[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]/.test(value)) fail("invalid_service_response");
    return value.trim();
  }
  const nullable=(value,max)=>value==null?null:string(value,max);
  function integer(value,max){
    if(!Number.isSafeInteger(value)||value<0||value>max) fail("invalid_service_response");
    return value;
  }
  function bool(value,code="invalid_service_response"){
    if(typeof value!=="boolean") fail(code);
    return value;
  }
  function enumValue(value,allowed,code="invalid_service_response"){
    if(!allowed.includes(value)) fail(code);
    return value;
  }
  function list(value,max,code="invalid_service_response"){
    if(!Array.isArray(value)||value.length>max) fail(code);
    return value;
  }
  function sourceList(value,code){
    const result=list(value,SOURCES.length,code).map(x=>enumValue(x,SOURCES,code));
    if(new Set(result).size!==result.length) fail(code);
    return result;
  }
  function sourceChoices(value,code){
    object(value,code);
    if(Object.keys(value).length!==3) fail(code);
    return Object.fromEntries(SOURCES.map(k=>[k,bool(value[k],code)]));
  }
  const noArgs=input=>keys(input,[]);
  function prefs(value,code){
    object(value,code);
    if(typeof value.send_time!=="string"||!/^([01]\d|2[0-3]):[0-5]\d$/.test(value.send_time)) fail(code);
    return {enabled:bool(value.enabled,code),mode:enumValue(value.mode,["scheduled","model"],code),send_time:value.send_time,
      template:enumValue(value.template,["compact","grouped","deadline"],code),scheduled_sources:sourceChoices(value.scheduled_sources,code)};
  }
  function address(value,mode,code="invalid_service_response"){
    if(value===null)return null;
    if(mode==="synthetic-school")return fixtureAddress(value,mode);
    if(mode!=="real-school"||typeof value!=="string"||value.length>254||
      !/^[A-Za-z0-9.!#$%&'*+/=?^_{}|~-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/.test(value))fail(code);
    return value;
  }
  function settings(value,mode){
    const data=prefs(value,"invalid_service_response");
    const availability=enumValue(value.availability,mode==="synthetic-school"?["simulation"]:["ready","unavailable"]);
    const ready=availability==="ready";
    if(value.mail_ready!==ready||value.reason!==(availability==="unavailable"?"mail_not_configured":null))
      fail("invalid_service_response");
    const verified_email=address(value.verified_email,mode),pending_email=address(value.pending_email,mode);
    if(data.enabled && (mode==="synthetic-school"||!verified_email))fail("invalid_service_response");
    mailAvailability=availability;
    return {...data,availability,mail_ready:ready,verified_email,pending_email,
      school_login_required:bool(value.school_login_required),reason:value.reason};
  }
  function fixtureAddress(value,mode){
    if(value===null) return null;
    if(mode!=="synthetic-school"||value!==FIXTURE_EMAIL) fail("invalid_service_response");
    return FIXTURE_EMAIL;
  }
  function hex(value,size,code="invalid_service_response"){
    if(typeof value!=="string"||value.length!==size||!/^[a-f0-9]+$/.test(value)) fail(code);
    return value;
  }
  function sourceStatus(value){
    const entries=Object.entries(object(value));
    if(!entries.length||entries.length>SOURCES.length||entries.some(([key,v])=>!SOURCES.includes(key)||!MAIL_STATUS.includes(v)))
      fail("invalid_service_response");
    return Object.fromEntries(entries);
  }
  function plainPreview(value,max){
    // Preserve approved text byte-for-byte for capture proof. Do not trim or
    // rewrite newlines; reject invisible controls and malformed UTF-16 instead.
    if(typeof value!=="string"||value.length>max*2||!value.length||Array.from(value).length>max||
        /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/.test(value)||
        !value.isWellFormed()) fail("invalid_service_response");
    return value;
  }
  function captureMeta(value){
    if(value.phase!=="captured"||!Array.isArray(value.stages)||
      value.stages.length!==2||value.stages[0]!=="queued"||value.stages[1]!=="captured") fail("invalid_service_response");
    return {phase:"captured",stages:["queued","captured"],capture_sha256:hex(value.capture_sha256,64)};
  }
  function mailBody(input){
    keys(input,["sources"]);
    const sources=sourceList(input.sources,"invalid_input");
    if(!sources.length) fail("invalid_input");
    return {sources};
  }
  function mockOnly(mode){if(mode!=="synthetic-school") fail("mail_not_configured");}
  function portalItems(value,source,bind){
    return list(value,20).map(raw=>{
      const row=object(raw), id=string(row.id,180,1);
      if(row.source!==source||!id) fail("invalid_service_response");
      const kind=enumValue(row.kind,["homework","bulletin","activity","grade","other"]);
      const link=trustedPortalLink(row.link,source,kind);
      return {...bind(source,id,kind,link),kind,title:string(row.title,320,1),
        course_name:nullable(row.course_name,200),at:nullable(row.at,60),due:nullable(row.due,60),
        unread:row.unread==null?false:bool(row.unread),source};
    });
  }
  function assertDate(value,code){
    if(typeof value!=="string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) fail(code);
    const ts=Date.parse(value+"T00:00:00Z");
    if(!Number.isFinite(ts) || new Date(ts).toISOString().slice(0,10)!==value) fail(code);
    return value;
  }
  function classroomResult(value, supplied=false){
    const summary=object(value.summary);
    const source="synthetic";
    if(!supplied&&value.source!==source) fail("invalid_service_response");
    const buildings=list(summary.buildings,80).map(x=>{
      const b=object(x);
      return {name:string(b.name,120,1),rooms:list(b.rooms,1200).map(x=>{
        const r=object(x);
        return {code:string(r.code,100),name:string(r.name,120),type:string(r.type,120),seats:integer(r.seats,10000),remark:string(r.remark,250)};
      })};
    });
    const total=integer(summary.total,10000);
    if(buildings.reduce((n,b)=>n+b.rooms.length,0)>total) fail("invalid_service_response");
    const date=assertDate(value.date,"invalid_service_response"), q=object(value.query);
    const end_date=assertDate(q.end_date??(supplied?date:undefined),"invalid_service_response");
    if(end_date<date||Date.parse(end_date)-Date.parse(date)>6*86400000) fail("invalid_service_response");
    const weekdays=list(q.weekdays??(supplied?[]:undefined),7).map(x=>{
      if(supplied&&Number.isInteger(x)&&x>=1&&x<=7)return String(x);
      if(typeof x!=="string"||! /^[1-7]$/.test(x)) fail("invalid_service_response");
      return x;
    });
    const units=list(value.units,12).map(x=>{
      if(typeof x!=="string"||! /^(?:[1-9]|1[0-2])$/.test(x)) fail("invalid_service_response");
      return x;
    });
    if(!units.length||new Set(units).size!==units.length||new Set(weekdays).size!==weekdays.length) fail("invalid_service_response");
    const filters={};
    for(const key of ["building","room","room_type"]) if(q[key]!=null) filters[key]=string(q[key],80,1);
    if(q.seats!=null) filters.seats=integer(q.seats,1000);
    if(filters.room&&!filters.building) fail("invalid_service_response");
    return {date,units,query:{end_date,weekdays,...filters},summary:{buildings,total},source};
  }
  function profileName(value,code) {
    if(typeof value!=="string" || !value.trim()||value.length>48||
      /[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]/.test(value)||!value.isWellFormed()) fail(code);
    return value.trim();
  }
  function profile(value) {
    if(typeof value.maskedAccount!=="string"||!/^(?:\*{4}|[A-Za-z0-9]{2}\*{4}[A-Za-z0-9]{2})$/.test(value.maskedAccount))
      fail("invalid_service_response");
    return {displayName:profileName(value.displayName,"invalid_service_response"),maskedAccount:value.maskedAccount,
      sessionRemainingSeconds:value.sessionRemainingSeconds===null?null:integer(value.sessionRemainingSeconds,259200)};
  }
  const services={
    profileIdentity:{method:"GET",path:"/api/campus/profile",parse:noArgs,project:profile},
    updateProfileName:{method:"PATCH",path:"/api/campus/profile",parse:input=>{
      keys(input,["displayName"]);return {displayName:profileName(input.displayName,"invalid_input")};
    },project:profile},
    capabilities:{method:"GET",path:CAPABILITIES,parse:noArgs,project:(v,mode)=>{
      const emailDelivery=enumValue(v.emailDelivery,mode==="synthetic-school"?["simulation"]:["ready","unavailable"]);
      if(v.portal!==true||v.timetable!==true||v.grades!==false||(mode==="synthetic-school"&&v.classrooms!==true))
        fail("invalid_service_response");
      mailAvailability=emailDelivery;
      return {portal:true,classrooms:bool(v.classrooms),timetable:true,grades:false,emailDelivery};
    }},
    portalOverview:{method:"GET",path:PORTAL+"/overview",scopes:PORTAL_SOURCES,parse:noArgs,project:(value,_mode,bind)=>{
      const counts=object(value.counts);
      const sourceStates=value.sources===undefined?null:object(value.sources);
      const sources=sourceStates&&Object.fromEntries(PORTAL_SOURCES.map(name=>
        [name,enumValue(sourceStates[name],["ok","needs_login","failed"])]));
      return {identity:{},todos:portalItems(value.todos,"todo",bind),bulletins:portalItems(value.bulletins,"bulletin",bind),
        ...(sources?{sources}:{}),
        notifications:portalItems(value.notifications,"notification",bind),
        counts:{todos:integer(counts.todos,10000),bulletins:integer(counts.bulletins,10000),
          unread_notifications:integer(counts.unread_notifications,10000)},fetched_at:string(value.fetched_at,80,1)};
    }},
    portalTodos:{method:"GET",path:PORTAL+"/todos",scopes:["todo"],parse:noArgs,project:(v,_mode,bind)=>({todos:portalItems(v.todos,"todo",bind)})},
    portalNotifications:{method:"GET",path:PORTAL+"/notifications",scopes:["notification"],parse:noArgs,project:(v,_mode,bind)=>({notifications:portalItems(v.notifications,"notification",bind)})},
    portalBulletins:{method:"GET",path:PORTAL+"/bulletins",scopes:["bulletin"],parse:noArgs,project:(v,_mode,bind)=>({bulletins:portalItems(v.bulletins,"bulletin",bind)})},
    portalMfaStart:{method:"POST",path:PORTAL+"/mfa/start",parse:noArgs,project:v=>({
      required:bool(v.required),...(v.channel==null?{}:{channel:string(v.channel,80)}),...(v.kind==null?{}:{kind:string(v.kind,20)})
    })},
    portalMfaVerify:{method:"POST",path:PORTAL+"/mfa/verify",parse:input=>{
      keys(input,["code"]);
      if(typeof input.code!=="string"||!/^\d{4,8}$/.test(input.code)) fail("invalid_input");
      return {code:input.code};
    },project:v=>{if(v.ok!==true) fail("invalid_service_response");return {ok:true};}},
    chatTurn:{method:"POST",path:"/api/campus/chat",parse:(input,mode)=>{
      keys(input,["text"]);
      if(mode!=="synthetic-school") fail("campus_model_unavailable");
      const text=input.text;
      if(typeof text!=="string"||!text.trim()||text.length>400||!text.isWellFormed()||
        /[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]/.test(text)) fail("invalid_input");
      return {text:text.trim()};
    },project:(v,mode)=>{
      if(mode!=="synthetic-school"||v.simulation!==true) fail("invalid_service_response");
      const text=string(v.text,600,1);
      if(v.kind==="message"&&v.tool===undefined&&v.result===undefined)
        return {kind:"message",text,simulation:true};
      if(v.kind==="tool"&&v.tool==="empty_classroom")
        return {kind:"tool",tool:"empty_classroom",text,simulation:true,result:classroomResult(object(v.result))};
      fail("invalid_service_response");
    }},
    emailSettings:{method:"GET",path:MAIL,parse:noArgs,project:settings},
    saveEmailSettings:{method:"PUT",path:MAIL,parse:(input,mode)=>{
      keys(input,["enabled","mode","send_time","template","scheduled_sources"]);
      const data=prefs(input,"invalid_input");
      if(data.enabled && (mode==="synthetic-school"||mailAvailability==="unavailable")) fail("mail_not_configured");
      return data;
    },project:settings},
    emailDeliveries:{method:"GET",path:MAIL+"/deliveries",array:true,parse:noArgs,project:(value,mode)=>{
      const rows=list(value,50);
      return rows.map(raw=>{
        const r=object(raw);
        if(mode==="real-school")return {id:string(r.id,80,1),trigger:enumValue(r.trigger,["manual","scheduled","model"]),
          status:enumValue(r.status,["sent","pending","sending","retry","unknown","failed","cancelled"]),sources:sourceList(r.sources,"invalid_service_response"),updated_at:string(r.updated_at,80,1)};
        if(r.status!=="simulated"||r.trigger!=="manual") fail("invalid_service_response");
        return {...captureMeta(r),id:string(r.id,80,1),trigger:"manual",status:"simulated",sources:sourceList(r.sources,"invalid_service_response"),
          updated_at:string(r.updated_at,80,1)};
      });
    }},
    requestEmailVerification:{method:"POST",path:MAIL+"/verification",parse:(input,mode)=>{
      if(mode==="synthetic-school"){noArgs(input);return {email:FIXTURE_EMAIL};}
      if(mailAvailability==="unavailable")fail("mail_not_configured");
      keys(input,["email"]);return {email:address(input.email,mode,"invalid_input")};
    },project:(v,mode)=>{
      const simulation=mode==="synthetic-school",pending_email=address(v.pending_email,mode);
      if(!pending_email||simulation!==Boolean(v.simulation))fail("invalid_service_response");
      const expires_in=integer(v.expires_in,1800);
      if(!expires_in) fail("invalid_service_response");
      return {pending_email,expires_in,simulation};
    }},
    verifyEmail:{method:"POST",path:MAIL+"/verify",parse:(input,mode)=>{
      keys(input,["code"]);
      if(mode==="real-school"&&mailAvailability==="unavailable")fail("mail_not_configured");
      if(typeof input.code!=="string"||!/^\d{6}$/.test(input.code)) fail("invalid_input");
      return {code:input.code};
    },project:(value,mode)=>{
      const result=settings(value,mode);
      if(!result.verified_email||result.pending_email!==null) fail("invalid_service_response");
      return result;
    }},
    previewEmail:{method:"POST",path:MAIL+"/preview",parse:mailBody,project:(v,mode)=>{
      const synthetic=mode==="synthetic-school",recipient=address(v.recipient,mode);
      const sources=sourceList(v.sources,"invalid_service_response"),source_status=sourceStatus(v.source_status);
      if(Object.keys(source_status).length!==sources.length||!sources.every(k=>Object.hasOwn(source_status,k)))
        fail("invalid_service_response");
      const hasOkSource=Object.values(source_status).includes("ok");
      if(typeof v.delivery_available!=="boolean"||v.simulation!==synthetic||
         (v.delivery_available&&(!recipient||!hasOkSource)))
        fail("invalid_service_response");
      const delivery_available=v.delivery_available;
      const reason=!synthetic&&v.reason==="mail_not_configured"&&!delivery_available?"mail_not_configured":!recipient?"email_verification_required":
        delivery_available?null:hasOkSource?"email_no_content":"email_sources_unavailable";
      if(v.reason!==reason) fail("invalid_service_response");
      const previewId=hex(v.previewId,32);
      const subject=plainPreview(v.subject,160);
      if(/[\r\n\t]/.test(subject)) fail("invalid_service_response");
      return {previewId,sources,source_status,template:enumValue(v.template,["compact","grouped","deadline"]),
        subject,body:plainPreview(v.body,24000),recipient,simulation:synthetic,delivery_available,reason};
    }},
    simulateEmail:{method:"POST",path:MAIL+"/send",parse:(input,mode)=>{
      keys(input,["sources","previewId"]);mockOnly(mode);
      const sources=sourceList(input.sources,"invalid_input");
      if(!sources.length) fail("invalid_input");
      return {sources,previewId:hex(input.previewId,32,"invalid_input")};
    },project:(v,mode)=>{
      mockOnly(mode);
      if(v.status!=="simulated") fail("invalid_service_response");
      return {...captureMeta(v),id:string(v.id,80,1),sources:sourceStatus(v.sources),status:"simulated"};
    }},
  };
  services.portalRefresh={...services.portalOverview,method:"POST",path:PORTAL+"/overview/refresh"};
  services.portalStatus={method:"GET",path:PORTAL+"/status",parse:noArgs,project:(v,mode)=>{
    const p=object(v.push);return {session_ready:bool(v.session_ready),push:{
      connected:bool(p.connected),subscribers:integer(p.subscribers,2048),state:enumValue(p.state,
        mode==="synthetic-school"?["simulation"]:["live","idle","connecting","retry","expired"])}};}};
  services.upcomingExams={method:"GET",path:"/api/campus/exams",parse:noArgs,project:v=>{
    if(v.source!=="term_timetable"||v.scope!=="upcoming_marked")fail("invalid_service_response");
    const rows=list(v.items,1000);if(integer(v.count,1000)!==rows.length)fail("invalid_service_response");
    return {source:v.source,scope:v.scope,count:v.count,items:rows.map(r=>({title:string(r.title,180,1),
      detail:nullable(r.detail,180),course:nullable(r.course,180),when:nullable(r.when,80),due:nullable(r.due,80)}))};}};
  services.sendReviewedEmail={method:"POST",path:MAIL+"/send",parse:(input,mode)=>{
    if(mode!=="real-school")fail("invalid_input");
    keys(input,["sources","previewId"]);return {...mailBody({sources:input.sources}),previewId:hex(input.previewId,32,"invalid_input")};
    },project:(v,mode)=>{
      if(mode!=="real-school"||v.simulation!==false||v.phase!==v.status)fail("invalid_service_response");
      return {id:hex(v.id,32),status:enumValue(v.status,["sent","unknown","failed"]),phase:v.phase,sources:sourceList(v.sources,"invalid_service_response")};}};
  Object.defineProperty(services,"projectFullClassroom",{value:v=>classroomResult(v,true)});
  return Object.freeze(services);
}
module.exports={createServices,trustedPortalLink,PORTAL_SOURCES,PORTAL_ERRORS,COURSE_ERRORS,CHAT_ERRORS,MAIL_ERRORS,FIXTURE_EMAIL,CAPABILITIES,MAIL,PORTAL};
