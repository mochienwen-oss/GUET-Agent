"use strict";
const test=require("node:test");
const assert=require("node:assert/strict");
const {createCampusClient}=require("../src/campus-client.cjs");

const USER="synthetic-account", PASSWORD="synthetic-password", TOKEN="1".repeat(64), CSRF="a".repeat(64);
const png="data:image/png;base64,iVBORw0KGgo=";
function response(body,status=200,headers={}){return Response.json(body,{status,headers});}
function session(){
  return response({user:{role:"user",name:"Synthetic"},csrf_token:CSRF},200,{
    "set-cookie":"sai_session="+TOKEN+"; Secure; HttpOnly; Path=/; Max-Age=259200",
  });
}
function harness({firstSignIn,continueReply}={}){
  let seq=0,t=0;
  const pending=new Map(), requests=[];
  function create(passwordChecked){const id="fixture-"+ ++seq;pending.set(id,{passwordChecked,sent:false});return id;}
  const client=createCampusClient({
    serviceOrigin:"https://127.0.0.1:18443",now:()=>t,
    fetchImpl:async (url,init)=>{
      const path=new URL(url).pathname;
      assert.equal(new URL(url).origin,"https://127.0.0.1:18443");
      if(path==="/api/health")return response({status:"ok",service:"guet-campus-mfa-086-preview",
        mode:"real-school",rag:false,school_auth:true,schedule:true});
      if(path==="/api/auth/logout")return response({ok:true});
      const body=JSON.parse(init.body);
      assert.equal(body.username,USER);
      assert.equal(init.headers.cookie,undefined);
      const action=path.split("/").at(-1);
      requests.push({action,keys:Object.keys(body).sort(),id:body.challenge_id});
      if(action==="challenge"){
        assert.deepEqual(body,{username:USER});
        return response({challenge_id:create(false),captcha_required:true,captcha_image:png,expires_in:300});
      }
      const attempt=pending.get(body.challenge_id);
      if(action==="cancel"){pending.delete(body.challenge_id);return response({ok:true});}
      assert.ok(attempt,"spent attempts must never reach the service again");
      if(action==="reauth-code"){
        assert.deepEqual(Object.keys(body).sort(),["challenge_id","username"]);
        assert.equal(attempt.passwordChecked,true);attempt.sent=true;return response({ok:true});
      }
      if(action==="continue"){
        assert.deepEqual(Object.keys(body).sort(),["challenge_id","code","username"]);
        assert.equal(attempt.passwordChecked,true);
        if(continueReply)return continueReply();
        if(body.code!=="123456"||!attempt.sent)return response({error:"invalid_code"},422);
        pending.delete(body.challenge_id);return session();
      }
      assert.equal(action,"login");assert.deepEqual(Object.keys(body).sort(),["captcha","challenge_id","password","username"]);
      assert.equal(attempt.passwordChecked,false);pending.delete(body.challenge_id);
      if(requests.filter(x=>x.action==="login").length===1&&firstSignIn)return firstSignIn(body);
      if(body.password!==PASSWORD||body.captcha!=="image-correct")return response({error:"synthetic rejection"},401);
      return response({reauth_required:true,challenge_id:create(true),can_send_code:true,expires_in:300});
    },
  });
  return {client,requests,advance:(ms)=>{t+=ms;}};
}
const credentials=(challenge_id,overrides={})=>({username:USER,password:PASSWORD,challenge_id,captcha:"image-correct",...overrides});
const attempt=(challenge_id)=>({username:USER,challenge_id});
const second=(challenge_id,code="123456")=>({...attempt(challenge_id),code});
async function begin(client){return (await client.challenge({username:USER})).challenge_id;}
async function enterMfa(client){return (await client.signIn(credentials(await begin(client)))).challenge_id;}

test("missing CAPTCHA stays local; rejected password or CAPTCHA spends only that password challenge",async ()=>{
  const {client,requests}=harness();
  const first=await begin(client);
  await assert.rejects(client.signIn(credentials(first,{captcha:""})),{code:"challenge_input_required"});
  assert.deepEqual(requests.map(x=>x.action),["challenge"]);
  await assert.rejects(client.signIn(credentials(first,{password:"wrong"})),{code:"authentication_failed"});
  await assert.rejects(client.signIn(credentials(first)),{code:"challenge_required"});
  const next=await begin(client);
  await assert.rejects(client.signIn(credentials(next,{captcha:"wrong"})),{code:"authentication_failed"});
  await assert.rejects(client.signIn(credentials(next)),{code:"challenge_required"});
  assert.deepEqual(requests.map(x=>x.action),["challenge","login","challenge","login"]);
});

test("one password, explicit send/resend, wrong code retry on the same attempt, then code-only success",async ()=>{
  const fixture=harness(),{client,requests}=fixture;
  const mfa=await enterMfa(client);
  assert.deepEqual(requests.map(x=>x.action),["challenge","login"]);
  await assert.rejects(client.signIn(credentials(mfa)),{code:"challenge_required"});
  await assert.rejects(client.verifyCode({...second(mfa),password:PASSWORD}),{code:"invalid_input"});
  await client.requestCode(attempt(mfa));
  await assert.rejects(client.requestCode(attempt(mfa)),{code:"rate_limited"});
  await assert.rejects(client.verifyCode(second(mfa,"000000")),{code:"invalid_code"});
  fixture.advance(60000);
  await client.requestCode(attempt(mfa));
  const status=await client.verifyCode(second(mfa));
  assert.equal(status.authenticated,true);
  assert.ok(![PASSWORD,TOKEN,CSRF].some(x=>JSON.stringify(status).includes(x)));
  assert.deepEqual(requests.map(x=>x.action),["challenge","login","reauth-code","continue","reauth-code","continue"]);
  assert.ok(requests.slice(2).every(x=>x.id===mfa));
  await assert.rejects(client.verifyCode(second(mfa)),{code:"challenge_required"});
  assert.equal((await client.signOut({})).authenticated,false);
});

test("wrong identity and pre-password code cannot reach campus; cancel and expiry cannot revive an attempt",async ()=>{
  const {client,requests,advance}=harness();
  const primary=await begin(client);
  await assert.rejects(client.verifyCode(second(primary)),{code:"challenge_required"});
  const mfa=(await client.signIn(credentials(primary))).challenge_id;
  await assert.rejects(client.requestCode({...attempt(mfa),username:"another"}),{code:"challenge_required"});
  await assert.rejects(client.verifyCode({...second(mfa),username:"another"}),{code:"challenge_required"});
  assert.deepEqual(requests.map(x=>x.action),["challenge","login"]);
  await client.cancelChallenge(attempt(mfa));
  await assert.rejects(client.verifyCode(second(mfa)),{code:"challenge_required"});
  const fresh=await enterMfa(client);
  assert.notEqual(fresh,mfa);
  advance(300000);
  await assert.rejects(client.requestCode(attempt(fresh)),{code:"challenge_required"});
  await assert.rejects(client.verifyCode(second(fresh)),{code:"challenge_required"});
  assert.deepEqual(requests.map(x=>x.action),["challenge","login","cancel","challenge","login"]);
});

test("an explicit bad code is the only retry branch; malformed, server-expired and ambiguous failures consume locally",async (t)=>{
  for(const [name,reply,expected] of [
    ["unknown fields",()=>response({error:"foreign_service_error"},422),"request_rejected"],
    ["server expired",()=>response({error:"challenge_expired"},410),"challenge_expired"],
    ["lost network",()=>{throw Error("closed");},"offline"],
    ["malformed logged-in reply",()=>response({user:{role:"admin"}}),"invalid_service_response"],
  ])await t.test(name,async ()=>{
    const {client,requests}=harness({continueReply:reply});
    const challenge=await enterMfa(client);
    await assert.rejects(client.verifyCode(second(challenge)),{code:expected});
    await assert.rejects(client.verifyCode(second(challenge)),{code:"challenge_required"});
    assert.equal((await client.status()).authenticated,false);
    assert.equal(requests.filter(x=>x.action==="continue").length,1);
  });
});

test("lost response, malformed success, and same-ID MFA response all require a new primary challenge",async (t)=>{
  for(const [label,firstSignIn,error] of [
    ["lost response",()=>{throw Error("closed");},"offline"],
    ["malformed success",()=>response({user:{role:"admin"},csrf_token:CSRF}),"invalid_service_response"],
    ["same-ID MFA",body=>response({reauth_required:true,challenge_id:body.challenge_id,can_send_code:true,expires_in:300}),"invalid_service_response"],
  ])await t.test(label,async ()=>{
    const {client,requests}=harness({firstSignIn});
    const primary=await begin(client);
    await assert.rejects(client.signIn(credentials(primary)),{code:error});
    await assert.rejects(client.signIn(credentials(primary)),{code:"challenge_required"});
    assert.equal((await client.status()).authenticated,false);
    assert.notEqual(await enterMfa(client),primary);
    assert.deepEqual(requests.map(x=>x.action),["challenge","login","challenge","login"]);
  });
});
