"use strict";
const test=require("node:test"),assert=require("node:assert/strict");
const {createServices}=require("../src/campus-services.cjs");
const mode="real-school",p={enabled:true,mode:"scheduled",send_time:"20:00",template:"compact",
  scheduled_sources:{notification:true,todo:true,exam:false},verified_email:"a@example.invalid",pending_email:null,
  availability:"ready",mail_ready:true,reason:null,school_login_required:false};
const factory=()=>createServices(code=>{throw Object.assign(new Error(code),{code});});
test("configured mail projection accepts real verified mailbox; synthetic cannot masquerade as live",()=>{
  const s=factory();
  assert.equal(s.emailSettings.project(p,mode).verified_email,p.verified_email);
  assert.throws(()=>s.emailSettings.project(p,"synthetic-school"));
  assert.deepEqual(s.requestEmailVerification.parse({email:p.verified_email},mode),{email:p.verified_email});
  assert.throws(()=>s.requestEmailVerification.parse({email:"A\nB@example.invalid"},mode));
  assert.throws(()=>s.sendReviewedEmail.parse({sources:["todo"],previewId:"7".repeat(32),recipient:p.verified_email},mode));
  assert.throws(()=>s.sendReviewedEmail.parse({sources:["todo"],previewId:"7".repeat(32)},"synthetic-school"));
  const v={simulation:false,status:"unknown",phase:"unknown",id:"a".repeat(32),sources:["todo"]};
  assert.equal(s.sendReviewedEmail.project(v,mode).status,"unknown");
  assert.throws(()=>s.sendReviewedEmail.project({...v,phase:"sent"},mode));
});
test("exam projection preserves source scope, not raw IDs; portal status omits identity",()=>{
  const s=factory();const row={title:"物理",detail:"待确认",course:null,when:null,due:null,raw:"no"};
  const e=s.upcomingExams.project({source:"term_timetable",scope:"upcoming_marked",items:[row],count:1});
  assert.equal(e.items[0].title,"物理");assert.ok(!("raw" in e.items[0]));
  assert.throws(()=>s.upcomingExams.project({...e,source:"all_exams"}));
  const status=s.portalStatus.project({session_ready:true,push:{state:"live",connected:true,subscribers:1},
      identity:"must_not_leave"},mode);
  assert.ok(!("identity" in status));
});
