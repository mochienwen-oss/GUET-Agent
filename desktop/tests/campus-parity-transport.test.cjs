"use strict";
const test=require("node:test");
const {createHash}=require("node:crypto");
const assert=require("node:assert/strict");
const {createCampusClient}=require("../src/campus-client.cjs");

const origin="https://127.0.0.1:18443";
const cookie="1".repeat(64),csrf="a".repeat(64);
const user="synthetic-user";
const credentials={username:user,password:"synthetic-password",challenge_id:"fixture"};
const empty={};
const table={date:"2026-12-16",query:{end_date:"2026-12-16",weekdays:[]},units:["1"],source:"synthetic",
  summary:{total:1,buildings:[{name:"Synthetic building",rooms:[{code:"101",name:"Fixture",type:"Lecture",seats:50,remark:"",rawId:"must not leave"}]}]}};
const item={id:"opaque-school-id",kind:"homework",title:"Fixture",course_name:"Course",at:null,due:null,source:"todo",unread:false,
  link:"https://courses.guet.edu.cn/course/456/learning-activity",url:"https://unexpected.test",author:"private"};
const overview={identity:{user_id:"private",name:"private"},todos:[item],bulletins:[],notifications:[],
  counts:{todos:1,bulletins:0,unread_notifications:0},fetched_at:"2026-12-16T10:00:00Z"};
const sources=["todo","exam"];
const previewId="9".repeat(32),fixtureMail="fixture@example.invalid";
const subject="Fixture digest",previewBody="Fixture body\nShort second line";
const capture_sha256=createHash("sha256").update(subject+"\n"+previewBody).digest("hex");
const capture={phase:"captured",stages:["queued","captured"],capture_sha256};
const preferences={enabled:false,mode:"scheduled",send_time:"20:00",template:"compact",
  scheduled_sources:{notification:true,todo:true,exam:false}};
function reply(data,status=200,headers={}){
  return Response.json(data,{status,headers});
}
function fake(mode="real-school",override,now=Date.now){
  const observations=[]; let verified=false,pending=false;
  const adapter=createCampusClient({serviceOrigin:origin,expectedMode:mode,now,fetchImpl:async(url,init)=>{
    assert.equal(new URL(url).origin,origin);
    assert.equal(init.redirect,"manual");
    assert.equal(init.credentials,"omit");
    const path=new URL(url).pathname;
    const body=init.body===undefined?undefined:JSON.parse(init.body);
    observations.push({path,method:init.method,body,headers:init.headers});
    assert.equal(new URL(url).search,"");
    if(path==="/api/health"){
      assert.equal(init.method,"GET");
      assert.equal(init.headers.cookie,undefined);
      assert.equal(init.headers["x-csrf-token"],undefined);
      return reply({status:"ok",service:"guet-campus-mfa-086-preview",mode,rag:false,school_auth:true,schedule:true});
    }
    if(path==="/api/auth/school/challenge")return reply({challenge_id:"fixture",expires_in:300});
    const altered=override?.(path,init,body);
    if(altered!==undefined)return altered;
    if(path==="/api/auth/school/login")return reply({user:{role:"user",name:user},csrf_token:csrf},200,
      {"set-cookie":"sai_session="+cookie+"; Secure; HttpOnly; Path=/; Max-Age=259200"});
    assert.equal(init.headers.cookie,"sai_session="+cookie);
    assert.equal(init.headers["x-csrf-token"],init.method==="GET"?undefined:csrf);
    if(path==="/api/auth/logout")return reply({ok:true});
    const synthetic=mode==="synthetic-school";
    if(path==="/api/campus/capabilities")return reply({portal:true,classrooms:synthetic,timetable:true,grades:false,
      emailDelivery:synthetic?"simulation":"unavailable",extraPrivateField:"raw"});
    if(path==="/api/portal/overview")return reply(overview);
    if(path==="/api/portal/mfa/start")return reply({required:true,kind:"3",channel:"fixture only",account:user});
    if(path==="/api/portal/mfa/verify")return reply({ok:true,account:user});
    if(path==="/api/campus/chat"){
      assert.equal(synthetic,true,"production must not send a chat request");
      assert.deepEqual(Object.keys(body),["text"]);
      if(body.text==="hello")return reply({kind:"message",text:"fixture",simulation:true});
      if(body.text==="bad query")return reply({error:"invalid_classroom_tool_arguments",private:"not exposed"},422);
      return reply({kind:"tool",tool:"empty_classroom",text:"fixture",simulation:true,result:table});
    }
    if(path==="/api/campus/profile")return reply({displayName:body?.displayName??"Fixture Student",
      maskedAccount:"ab****yz",sessionRemainingSeconds:null,rawUsername:user});
    const base="/api/profile/email-notifications";
    const status=()=>({...preferences,mail_ready:false,availability:synthetic?"simulation":"unavailable",
      reason:synthetic?null:"mail_not_configured",verified_email:verified?fixtureMail:null,
      pending_email:pending?fixtureMail:null,school_login_required:false});
    if(path===base)return reply(status());
    if(path===base+"/verification"){
      assert.equal(synthetic,true);
      assert.deepEqual(body,{email:fixtureMail});
      pending=true;
      return reply({pending_email:fixtureMail,expires_in:300,simulation:true});
    }
    if(path===base+"/verify"){
      assert.equal(synthetic,true);
      if(body.code!=="135790")return reply({error:"email_verification_invalid"},400);
      assert.equal(pending,true);
      verified=true;pending=false;
      return reply(status());
    }
    if(path===base+"/deliveries")return reply(synthetic?[{...capture,id:"fixture",trigger:"manual",status:"simulated",
      sources,updated_at:"2026-12-16T10:00:00Z",recipient:"private"}]:[]);
    if(path===base+"/preview")return reply({previewId,sources:body.sources,template:"compact",subject,body:previewBody,
      source_status:Object.fromEntries(body.sources.map(key=>[key,"ok"])),recipient:verified?fixtureMail:null,
      simulation:synthetic,delivery_available:synthetic&&verified,reason:synthetic?(verified?null:"email_verification_required"):"mail_not_configured"});
    if(path===base+"/send"){
      assert.equal(synthetic,true,"no real send may reach the transport");
      assert.equal(verified,true);assert.equal(body.previewId,previewId);
      return reply({...capture,id:"fixture",sources:Object.fromEntries(body.sources.map(x=>[x,"ok"])),status:"simulated"},202);
    }
    assert.fail("unapproved route");
  }});
  return {adapter,observations};
}
async function login(adapter){
  await adapter.challenge({username:user});
  const response=await adapter.signIn(credentials);
  assert.equal(response.authenticated,true);
  assert.equal(response.name,undefined);
}
test("approved parity routes require student auth and reject arbitrary methods/arguments",async()=>{
  const {adapter,observations}=fake();
  for(const op of ["capabilities","portalOverview","chatTurn","emailSettings"]){
    await assert.rejects(adapter.request(op,empty),{code:"sign_in_required"});
  }
  assert.deepEqual(observations,[]);
  await login(adapter);
  for(const op of ["get","requestUrl","ask","classrooms","sendEmail","verifyEmailCode","abandonRenderer"]){
    assert.throws(()=>adapter.request(op,empty),{code:"invalid_operation"});
  }
  await assert.rejects(adapter.chatTurn({text:"no configured provider"}),{code:"campus_model_unavailable"});
  assert.deepEqual(await adapter.capabilities(empty),{portal:true,classrooms:false,timetable:true,grades:false,emailDelivery:"unavailable"});
  assert.ok(!observations.some(row=>row.path==="/api/campus/chat"||row.path==="/api/campus/free-classroom"));
  const portal=await adapter.portalOverview(empty);
  assert.deepEqual(portal.identity,{});
  assert.ok(!JSON.stringify(portal).includes("private"));
  assert.ok(!JSON.stringify(portal).includes("unexpected.test"));
  assert.notEqual(portal.todos[0].id,item.id);
});
test("synthetic chat is scoped to text and returns only the registered classroom card",async()=>{
  const {adapter,observations}=fake("synthetic-school");
  await login(adapter);
  await assert.rejects(adapter.chatTurn({text:"spoof",tool:"classrooms"}),{code:"invalid_input"});
  await assert.rejects(adapter.chatTurn({text:"spoof",history:[{role:"assistant"}]}),{code:"invalid_input"});
  const hello=await adapter.chatTurn({text:"hello"});
  assert.deepEqual(hello,{kind:"message",text:"fixture",simulation:true});
  const result=await adapter.chatTurn({text:"query"});
  assert.equal(result.kind,"tool");assert.equal(result.tool,"empty_classroom");
  assert.equal(result.result.summary.buildings[0].rooms[0].name,"Fixture");
  assert.ok(!JSON.stringify(result).includes("rawId"));
  await assert.rejects(adapter.chatTurn({text:"bad query"}),{code:"invalid_classroom_tool_arguments"});
  assert.deepEqual(observations.filter(row=>row.path==="/api/campus/chat").map(row=>row.body),
    [{text:"hello"},{text:"query"},{text:"bad query"}]);
  assert.ok(!observations.some(row=>row.path==="/api/campus/free-classroom"));
});
test("unknown response tool or real-mode data cannot masquerade as a synthetic result",async()=>{
  const {adapter}=fake("synthetic-school",path=>path==="/api/campus/chat"?
    reply({kind:"tool",tool:"not_registered",text:"unexpected",simulation:true,result:table}):undefined);
  await login(adapter);
  await assert.rejects(adapter.chatTurn({text:"query"}),{code:"invalid_service_response"});
});
test("portal-only MFA/expiry does not invalidate school, but a globally expired school ticket does",async()=>{
  let reason="portal_mfa_required";
  const {adapter,observations}=fake("real-school",(path)=>{
    if(path==="/api/portal/overview")return reason?reply({error:reason,detail:"private"},428):reply(overview);
  });
  await login(adapter);
  await assert.rejects(adapter.portalOverview(empty),{code:"portal_mfa_required",message:"portal_mfa_required"});
  await assert.rejects(adapter.portalMfaVerify({code:"111111"}),{code:"portal_mfa_expired"});
  const auth=await adapter.portalMfaStart(empty);
  assert.deepEqual(auth,{required:true,kind:"3",channel:"fixture only"});
  await assert.rejects(adapter.portalMfaVerify({code:"1ab345"}),{code:"invalid_input"});
  assert.deepEqual(await adapter.portalMfaVerify({code:"111111"}),{ok:true});
  await assert.rejects(adapter.portalMfaVerify({code:"111111"}),{code:"portal_mfa_expired"});
  reason="portal_school_login_required";
  await assert.rejects(adapter.portalOverview(empty),{code:"portal_school_login_required"});
  assert.equal((await adapter.status()).authenticated,true);
  reason="school_session_expired";
  await assert.rejects(adapter.portalOverview(empty),{code:"session_expired"});
  assert.equal((await adapter.status()).authenticated,false);
  assert.equal(observations.filter(o=>o.path.endsWith("/mfa/verify")).length,1);
});
test("real mode offers draft and harmless preview, never sends any mail or enables delivery",async()=>{
  const {adapter,observations}=fake();
  await login(adapter);
  const s=await adapter.emailSettings(empty);
  assert.equal(s.availability,"unavailable");
  assert.deepEqual(await adapter.saveEmailSettings(preferences),s);
  const preview=await adapter.previewEmail({sources});
  assert.deepEqual(preview,{previewId,sources,template:"compact",subject,body:previewBody,recipient:null,
    source_status:{todo:"ok",exam:"ok"},simulation:false,delivery_available:false,reason:"mail_not_configured"});
  await assert.rejects(adapter.requestEmailVerification({}),{code:"mail_not_configured"});
  await assert.rejects(adapter.verifyEmail({code:"135790"}),{code:"mail_not_configured"});
  assert.deepEqual(await adapter.emailDeliveries(empty),[]);
  await assert.rejects(adapter.simulateEmail({sources,previewId}),{code:"mail_not_configured"});
  await assert.rejects(adapter.saveEmailSettings({...preferences,enabled:true}),{code:"mail_not_configured"});
  await assert.rejects(adapter.saveEmailSettings({...preferences,email:"private@invalid.test"}),{code:"invalid_input"});
  assert.ok(!observations.some(o=>o.path.endsWith("/send")));
});
test("synthetic fixture mailbox verification, exact preview binding, capture digest and one-use commit",async()=>{
  const {adapter,observations}=fake("synthetic-school");
  await login(adapter);
  await assert.rejects(adapter.requestEmailVerification({email:"real@example.com"}),{code:"invalid_input"});
  await assert.rejects(adapter.verifyEmail({code:"135790"}),{code:"email_verification_required"});
  assert.equal((await adapter.previewEmail({sources})).delivery_available,false);
  await assert.rejects(adapter.simulateEmail({sources,previewId}),{code:"email_preview_required"});
  assert.equal((await adapter.requestEmailVerification({})).pending_email,fixtureMail);
  await assert.rejects(adapter.verifyEmail({code:"000000"}),{code:"email_verification_invalid"});
  assert.equal((await adapter.verifyEmail({code:"135790"})).verified_email,fixtureMail);
  await adapter.previewEmail({sources});
  await assert.rejects(adapter.simulateEmail({sources,previewId:"1".repeat(32)}),{code:"email_preview_required"});
  await assert.rejects(adapter.simulateEmail({sources,previewId}),{code:"email_preview_required"});
  await adapter.previewEmail({sources});
  await assert.rejects(adapter.simulateEmail({sources:[...sources].reverse(),previewId}),{code:"email_preview_required"});
  await adapter.previewEmail({sources});
  assert.deepEqual(await adapter.simulateEmail({sources,previewId}),{...capture,id:"fixture",sources:{todo:"ok",exam:"ok"},status:"simulated"});
  await assert.rejects(adapter.simulateEmail({sources,previewId}),{code:"email_preview_required"});
  const deliveries=await adapter.emailDeliveries(empty);
  assert.equal(deliveries[0].capture_sha256,capture_sha256);
  assert.equal("recipient" in deliveries[0],false);
  assert.equal(observations.filter(o=>o.path.endsWith("/send")).length,1);
});
test("portal links require a current scoped opaque capability; synthetic never returns an external target",async()=>{
  for(const mode of ["real-school","synthetic-school"]){
    const {adapter}=fake(mode);
    await login(adapter);
    const [row]=(await adapter.portalOverview({})).todos;
    assert.equal(row.canOpen,true);
    assert.ok(!JSON.stringify(row).includes("courses.guet.edu.cn"));
    assert.throws(()=>adapter.request("preparePortalOpen",{}),{code:"invalid_operation"});
    await assert.rejects(adapter.preparePortalOpen({id:row.id,source:"bulletin"}),{code:"portal_item_unavailable"});
    await assert.rejects(adapter.preparePortalOpen({id:row.id,source:"todo",url:"https://outside.test"}),{code:"invalid_input"});
    assert.deepEqual(await adapter.preparePortalOpen({id:row.id,source:"todo"}), mode==="real-school"?
      {target:item.link,simulated:false}:{simulated:true});
    adapter.abandonRenderer();
    await assert.rejects(adapter.preparePortalOpen({id:row.id,source:"todo"}),{code:"portal_item_unavailable"});
    const [refreshed]=(await adapter.portalOverview({})).todos;
    assert.notEqual(refreshed.id,row.id);
    await adapter.signOut({});
    await assert.rejects(adapter.preparePortalOpen({id:refreshed.id,source:"todo"}),{code:"sign_in_required"});
  }
});
test("malformed, noncanonical and grade links never acquire browser permission",async()=>{
  let row=item;
  const {adapter}=fake("synthetic-school",path=>path==="/api/portal/overview"?reply({...overview,todos:[row]}):undefined);
  await login(adapter);
  for(const link of ["https://courses.guet.edu.cn:443/course/1/learning-activity","https://fake@courses.guet.edu.cn/course/1/learning-activity",
    "https://courses.guet.edu.cn.evil.test/course/1/learning-activity","https://courses.guet.edu.cn/course/%31/learning-activity",
    "https://courses.guet.edu.cn/course/1/learning-activity?anything","https://courses.guet.edu.cn/course/1/homework",
    "https://courses.guet.edu.cn/course/1/learning-activity\n"]){
    row={...item,link};
    const [projected]=(await adapter.portalOverview({})).todos;
    assert.equal(projected.canOpen,false);
    await assert.rejects(adapter.preparePortalOpen({id:projected.id,source:"todo"}),{code:"portal_item_unavailable"});
  }
});
test("profile returns verified masked display fields, refuses extra inputs and never implements avatar upload",async()=>{
  const {adapter,observations}=fake();
  await assert.rejects(adapter.profileIdentity({}),{code:"sign_in_required"});
  await login(adapter);
  assert.deepEqual(await adapter.profileIdentity({}),{displayName:"Fixture Student",maskedAccount:"ab****yz",sessionRemainingSeconds:null});
  assert.deepEqual(await adapter.updateProfileName({displayName:"  Fixture new  "}),{displayName:"Fixture new",
    maskedAccount:"ab****yz",sessionRemainingSeconds:null});
  assert.equal(observations.at(-1).method,"PATCH");
  assert.deepEqual(observations.at(-1).body,{displayName:"Fixture new"});
  await assert.rejects(adapter.updateProfileName({displayName:"",avatar:"bad"}),{code:"invalid_input"});
  assert.throws(()=>adapter.request("uploadAvatar",{}),{code:"invalid_operation"});
  assert.equal((await adapter.updateProfileName({displayName:user})).displayName,"校园账号");
});
test("renderer replacement aborts pending native sign-in and discards challenge; never resurrects a late cookie",async()=>{
  let entered,release;
  const ready=new Promise(resolve=>{entered=resolve;});
  const {adapter}=fake("real-school",(path,init)=>{
    if(path==="/api/auth/school/login")return new Promise(resolve=>{
      entered(init.signal);
      release=()=>resolve(reply({user:{role:"user"},csrf_token:csrf},200,
        {"set-cookie":"sai_session="+cookie+"; Secure; HttpOnly; Path=/; Max-Age=259200"}));
    });
  });
  await adapter.challenge({username:user});
  const login=adapter.signIn(credentials);
  const signal=await ready;
  adapter.abandonRenderer();
  const rejected=assert.rejects(login,{code:"cancelled"});
  assert.equal(signal.aborted,true);
  release();
  await rejected;
  await assert.rejects(adapter.signIn(credentials),{code:"challenge_required"});
  assert.equal((await adapter.status()).authenticated,false);
});

test("mismatched synthetic MIME checksum fails closed and never retries the capture",async()=>{
  const {adapter,observations}=fake("synthetic-school",pathname=>pathname.endsWith("/send")?reply({
    ...capture,capture_sha256:"0".repeat(64),id:"fixture",status:"simulated",sources:{todo:"ok",exam:"ok"}
  },202):undefined);
  await login(adapter);
  await adapter.requestEmailVerification({});
  await adapter.verifyEmail({code:"135790"});
  await adapter.previewEmail({sources});
  await assert.rejects(adapter.simulateEmail({sources,previewId}),{code:"invalid_service_response"});
  await assert.rejects(adapter.simulateEmail({sources,previewId}),{code:"email_preview_required"});
  assert.equal(observations.filter(call=>call.path.endsWith("/send")).length,1);
});
test("grade notice cannot expose a course deep link while the fixed portal index remains allowed",async()=>{
  const notices=[
    {...item,id:"grade-deep",kind:"grade",source:"notification",link:"https://courses.guet.edu.cn/course/456/learning-activity"},
    {...item,id:"grade-home",kind:"grade",source:"notification",link:"https://courses.guet.edu.cn/user/index#/"},
  ];
  const {adapter}=fake("synthetic-school",p=>p==="/api/portal/overview"?reply({...overview,notifications:notices}):undefined);
  await login(adapter);
  const {notifications:[deep,home]}=await adapter.portalOverview({});
  assert.equal(deep.canOpen,false);
  assert.equal(home.canOpen,true);
  await assert.rejects(adapter.preparePortalOpen({id:deep.id,source:"notification"}),{code:"portal_item_unavailable"});
  assert.deepEqual(await adapter.preparePortalOpen({id:home.id,source:"notification"}),{simulated:true});
});
