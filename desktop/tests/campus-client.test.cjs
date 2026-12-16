"use strict";
const test=require("node:test");
const assert=require("node:assert/strict");
const {createCampusClient}=require("../src/campus-client.cjs");

const ORIGIN="https://127.0.0.1:18443";
const TOKEN="1".repeat(64), CSRF="a".repeat(64);
const USER="fixture-account", PASSWORD="synthetic-password";
const HEALTH={status:"ok",service:"guet-campus-mfa-086-preview",mode:"real-school",rag:false,school_auth:true,schedule:true};
const ACTIVITY={courseName:"Synthetic course",weekday:2,startTime:"08:30",endTime:"10:00",startUnit:1,endUnit:2,
  room:"Synthetic room",weeksStr:"1-8",weekIndexes:[1,2],isExam:false};
const TABLE={semester:"Synthetic semester",syncedAt:"2028-07-01T00:00:00Z",activities:[ACTIVITY],
  warnings:["Fixture warning"],unplaced:[{name:"Synthetic unplaced"}]};
const RAW={...TABLE,studentId:"private-user-id",activities:[{...ACTIVITY,lessonId:111,teachers:["raw@synthetic.test"]}],
  unplaced:[{...TABLE.unplaced[0],lessonId:222,teachers:["Raw name"]}]};
function json(value,status=200,headers={}){
  return Response.json(value,{status,headers});
}
function loggedIn(cookie="sai_session="+TOKEN+"; Secure; HttpOnly; Path=/; Max-Age=259200"){
  return json({user:{role:"user",name:"Synthetic",username:USER},csrf_token:CSRF},200,{"set-cookie":cookie});
}
function fixture({expectedMode="real-school",serviceOrigin=ORIGIN,override,now=Date.now}={}){
  const calls=[];
  const fetchImpl=async(url,init)=>{
    const path=new URL(url).pathname;
    assert.equal(new URL(url).origin,ORIGIN);
    assert.equal(init.redirect,"manual");
    assert.equal(init.credentials,"omit");
    const body=init.body===undefined?undefined:JSON.parse(init.body);
    calls.push({path,method:init.method,body,headers:init.headers});
    if(path==="/api/health"){
      assert.equal(init.method,"GET");
      assert.equal(body,undefined);
      assert.equal(init.headers.cookie,undefined);
      assert.equal(init.headers["x-csrf-token"],undefined);
    }
    const response=override?.(path,init,body);
    if(response!==undefined)return response;
    if(path==="/api/health")return json(HEALTH);
    if(path==="/api/auth/school/challenge")return json({challenge_id:"start",captcha_required:false,expires_in:300});
    if(path==="/api/auth/school/login")return loggedIn();
    if(path==="/api/auth/me")return json({role:"user",name:"Synthetic",csrf_token:CSRF});
    if(path==="/api/auth/logout")return json({ok:true});
    if(path==="/api/campus/course-table")return json({table:null});
    if(path==="/api/campus/course-table/sync")return json({table:RAW});
    assert.fail("Unexpected native route");
  };
  const client=createCampusClient({serviceOrigin,expectedMode,fetchImpl,now});
  return {client,calls};
}
async function login(client){
  const {challenge_id}=await client.challenge({username:USER});
  return client.signIn({username:USER,password:PASSWORD,challenge_id});
}

test("fails closed without the exact HTTPS loopback origin and deployment mode",async ()=>{
  for(const serviceOrigin of ["","http://127.0.0.1:18443","https://localhost:18443","https://127.0.0.1:443","https://127.0.0.1:18443/api","https://campus.test:18443"]){
    const {client,calls}=fixture({serviceOrigin});
    assert.equal((await client.status()).configured,false);
    await assert.rejects(client.challenge({username:USER}),{code:"auth_unavailable"});
    assert.deepEqual(calls,[]);
  }
  const {client,calls}=fixture({expectedMode:"other"});
  assert.equal((await client.status()).authAvailable,false);
  assert.deepEqual(calls,[]);
});

test("old fixture, mode mismatch, RAG true and extra health metadata never permit a credential request",async ()=>{
  for(const payload of [
    {status:"ok",service:"guet-campus-local-preview",rag:true},
    {...HEALTH,mode:"synthetic-school"},
    {...HEALTH,rag:true},
    {...HEALTH,thirdParty:true},
  ]){
    const {client,calls}=fixture({override:path=>path==="/api/health"?json(payload):undefined});
    const status=await client.status();
    assert.equal(status.authAvailable,false);
    assert.equal(Object.hasOwn(status,"serviceMode"),false);
    await assert.rejects(client.challenge({username:USER}),{code:"service_mode_mismatch"});
    assert.deepEqual(calls.map(c=>c.path),["/api/health","/api/health"]);
    assert.ok(!JSON.stringify(calls).includes(USER));
  }
});

test("explicit synthetic mode can verify only a synthetic health marker",async ()=>{
  const {client,calls}=fixture({expectedMode:"synthetic-school",override:path=>path==="/api/health"?
    json({...HEALTH,mode:"synthetic-school"}):undefined});
  const status=await client.status();
  assert.equal(status.serviceMode,"synthetic-school");
  assert.equal(status.authAvailable,true);
  assert.equal(status.authOrigin,ORIGIN);
  assert.deepEqual(calls.map(c=>c.path),["/api/health"]);
});

test("new backend identity between the challenge and login prevents password transmission",async ()=>{
  let mode="real-school";
  const {client,calls}=fixture({override:path=>path==="/api/health"?json({...HEALTH,mode}):undefined});
  const {challenge_id}=await client.challenge({username:USER});
  mode="synthetic-school";
  await assert.rejects(client.signIn({username:USER,password:PASSWORD,challenge_id}),{code:"service_mode_mismatch"});
  assert.deepEqual(calls.map(c=>c.path),["/api/health","/api/auth/school/challenge","/api/health"]);
  assert.ok(!JSON.stringify(calls).includes(PASSWORD));
});

test("redirect, non-TLS errors, and excess health bodies stay unauthenticated",async ()=>{
  for(const [override,code] of [
    [()=>new Response(null,{status:302,headers:{Location:"https://example.test"}}),"unsafe_redirect"],
    [()=>{throw new Error("synthetic TLS rejection");},"offline"],
    [()=>json(HEALTH,200,{"content-length":"450001"}),"response_too_large"],
  ]){
    const {client,calls}=fixture({override});
    await assert.rejects(client.challenge({username:USER}),{code});
    assert.deepEqual(calls.map(c=>c.path),["/api/health"]);
  }
});

test("native schedule uses only fixed authenticated routes and projects no raw school identifiers",async ()=>{
  const {client,calls}=fixture();
  await assert.rejects(client.courseTable({}),{code:"sign_in_required"});
  assert.deepEqual(calls,[]);
  const auth=await login(client);
  assert.equal(auth.authenticated,true);
  assert.equal(auth.serviceMode,"real-school");
  assert.ok(!JSON.stringify(auth).includes(TOKEN));
  assert.ok(!JSON.stringify(auth).includes(CSRF));
  assert.ok(!JSON.stringify(auth).includes(USER));
  assert.deepEqual(await client.courseTable({}),{table:null});
  assert.deepEqual(await client.syncCourseTable({}),{table:{...TABLE,activities:[{...ACTIVITY,teachers:[]}]}});
  const schedule=calls.filter(c=>c.path.startsWith("/api/campus/"));
  assert.deepEqual(schedule.map(c=>[c.path,c.method,c.body]),[
    ["/api/campus/course-table","GET",undefined],
    ["/api/campus/course-table/sync","POST",{}]
  ]);
  assert.ok(schedule.every(c=>c.headers.cookie==="sai_session="+TOKEN));
  assert.equal(schedule[0].headers["x-csrf-token"],undefined);
  assert.equal(schedule[1].headers["x-csrf-token"],CSRF);
  assert.throws(()=>client.request("ask",{}),{code:"invalid_operation"});
  assert.throws(()=>client.request("cancel",{}),{code:"invalid_operation"});
  await assert.rejects(client.syncCourseTable({url:"/api/elsewhere"}),{code:"invalid_input"});
});

test("401 and 428 both expire credentials and never retry the denied request",async ()=>{
  for(const code of [401,428]){
    const {client,calls}=fixture({override:p=>p==="/api/campus/course-table/sync"?json({},code):undefined});
    await login(client);
    await assert.rejects(client.syncCourseTable({}),{code:"session_expired"});
    const status=await client.status();
    assert.equal(status.state,"expired");
    assert.equal(status.authenticated,false);
    assert.equal(status.serviceMode,"real-school");
    await assert.rejects(client.syncCourseTable({}),{code:"session_expired"});
    assert.equal(calls.filter(c=>c.path==="/api/campus/course-table/sync").length,1);
  }
});

test("refuses malformed schedule data without echoing its labels",async ()=>{
  const {client}=fixture({override:path=>path==="/api/campus/course-table"?json({table:{...RAW,activities:[{...RAW.activities[0],weekday:8}]}}):undefined});
  await login(client);
  await assert.rejects(client.courseTable({}),{code:"invalid_service_response",message:"invalid_service_response"});
});

test("rejects non-Secure and Domain cookies; native sign-out cancels any delayed schedule page",async ()=>{
  for(const attributes of ["HttpOnly; Path=/; Max-Age=99","Secure; HttpOnly; Domain=127.0.0.1; Path=/; Max-Age=99"]){
    const {client}=fixture({override:p=>p==="/api/auth/school/login"?loggedIn("sai_session="+TOKEN+"; "+attributes):undefined});
    await assert.rejects(login(client),{code:"invalid_service_response"});
  }
  let entered,release;
  const ready=new Promise(resolve=>{entered=resolve;});
  const {client}=fixture({override:(p,init)=>p==="/api/campus/course-table"?new Promise(resolve=>{
    entered(init.signal);release=()=>resolve(json({table:RAW}));
  }):undefined});
  await login(client);
  const pending=client.courseTable({});
  const signal=await ready;
  const out=await client.signOut({});
  assert.equal(out.authenticated,false);
  assert.equal(out.serverSignedOut,true);
  assert.equal(signal.aborted,true);
  release();
  await assert.rejects(pending,{code:"cancelled"});
  assert.equal((await client.status()).authenticated,false);
});

test("supports missing official period numbers; unverified semester returns only a fixed code",async ()=>{
  const {client}=fixture({override:path=>{
    if(path==="/api/campus/course-table")return json({table:{...TABLE,activities:[{...ACTIVITY,startUnit:null,endUnit:null}]}});
    if(path==="/api/campus/course-table/sync")return json({error:"current_semester_unverified",detail:"private"},502);
  }});
  await login(client);
  assert.equal((await client.courseTable({})).table.activities[0].startUnit,null);
  await assert.rejects(client.syncCourseTable({}),{code:"current_semester_unverified",message:"current_semester_unverified"});
});

test("term boundaries only use ordered plausible calendar dates without suppressing the timetable",async()=>{
  const dates={termStartDate:"2028-02-29",termEndDate:"2028-07-09"};
  let current=dates;
  const {client}=fixture({override:path=>path==="/api/campus/course-table"?json({table:{...TABLE,...current}}):undefined});
  await login(client);
  assert.deepEqual((await client.courseTable({})).table,{...TABLE,...dates});
  for(const invalid of [
    {termStartDate:"2027-02-29",termEndDate:"2027-07-09"},
    {termStartDate:"2028-07-09",termEndDate:"2028-02-29"},
    {termStartDate:"2028-02-29",termEndDate:"2030-07-09"},
    {termStartDate:"2028-02-29T00:00:00Z",termEndDate:"2028-07-09"},
    {termStartDate:"2028-02-29"}, {termEndDate:"2028-07-09"},
  ]){
    current=invalid;
    assert.deepEqual((await client.courseTable({})).table,TABLE);
  }
});

test("historical semester selection uses only a list learned from a default sync in the active session",async()=>{
  const current=155,past=140;
  const semesters=[
    {id:current,name:"Fixture current",startDate:"2026-08-23",endDate:"2027-01-20",rawPrivate:"hidden"},
    {id:past,name:"Fixture earlier",startDate:"2026-02-22",endDate:"2026-07-03"},
    {id:-2,name:"invalid",startDate:null,endDate:null},
  ];
  const table=id=>({table:{...RAW,semesterId:id,semesters,
    termStartDate:id===current?"2026-08-23":"2026-02-22",termEndDate:id===current?"2027-01-20":"2026-07-03"}});
  const {client,calls}=fixture({override:(path,_init,body)=>{
    if(path==="/api/campus/course-table")return json(table(current));
    if(path==="/api/campus/course-table/sync")return json(table(body.semesterId??current));
  }});
  await login(client);
  await client.courseTable({});
  await assert.rejects(client.syncCourseTable({semesterId:past}),{code:"invalid_school_semester"});
  const synced=await client.syncCourseTable({});
  assert.equal(synced.table.semesterId,current);
  assert.deepEqual(synced.table.semesters,semesters.slice(0,2).map(({rawPrivate,...value})=>value));
  await assert.rejects(client.syncCourseTable({semesterId:999}),{code:"invalid_school_semester"});
  await assert.rejects(client.syncCourseTable({semesterId:"140"}),{code:"invalid_input"});
  const selected=await client.syncCourseTable({semesterId:past});
  assert.equal(selected.table.semesterId,past);
  assert.equal(selected.table.termStartDate,"2026-02-22");
  await client.signOut({});
  await login(client);
  await assert.rejects(client.syncCourseTable({semesterId:past}),{code:"invalid_school_semester"});
  assert.deepEqual(calls.filter(c=>c.path==="/api/campus/course-table/sync").map(c=>c.body),[{},{semesterId:past}]);
});

test("only approved timetable details and legitimate display names pass native projection",async()=>{
  const activity={...ACTIVITY,courseType:"Lab",building:"Fixture building",campus:"Fixture campus",
    roomDescribe:"West entrance",credits:2.5,teachers:["王老师","Anna-María Lee","王老师","fixture@school.test","11111111"],
    teacherId:12345,teacherContact:"private",lessonId:54321,officialStudentId:7878};
  const units=[{indexNo:1,nameZh:"第一节",startTime:"08:30",endTime:"09:10",rawId:"private"},
    {indexNo:2,nameZh:"第二节",startTime:"bad time",endTime:""}, {indexNo:1,nameZh:"duplicate"}];
  const {client}=fixture({override:path=>path==="/api/campus/course-table"?json({table:{...RAW,activities:[activity],units}}):undefined});
  await login(client);
  const {table}=await client.courseTable({});
  assert.deepEqual(table.activities,[{...ACTIVITY,courseType:"Lab",building:"Fixture building",campus:"Fixture campus",
    roomDescribe:"West entrance",credits:2.5,teachers:["王老师","Anna-María Lee"]}]);
  assert.deepEqual(table.units,[{indexNo:1,nameZh:"第一节",startTime:"08:30",endTime:"09:10"},
    {indexNo:2,nameZh:"第二节",startTime:"",endTime:""}]);
});
