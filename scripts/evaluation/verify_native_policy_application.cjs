'use strict';
const {writeFileSync,appendFileSync}=require('node:fs');
const path=require('node:path');
const {setTimeout:sleep}=require('node:timers/promises');

module.exports=async function verifyNativeGuestSai(win,app) {
  if(process.env.GUET_CAMPUS_EXPECT_MODE!=='synthetic-school'||
     process.env.GUET_CAMPUS_QA_BACKGROUND!=='1'||!process.env.GUET_CAMPUS_SAI_QA_STATE)throw new Error('synthetic-only proof');
  const root=process.env.GUET_CAMPUS_SAI_QA_STATE;
  const wc=win.webContents;
  const js=s=>wc.executeJavaScript(s);
  async function wait(test,timeout=18000) {
    const end=Date.now()+timeout;
    while(Date.now()<end) {
      const value=await js(test);
      if(value)return value;
      await sleep(170);
    }
    throw new Error('native QA DOM deadline: '+test);
  }
  async function set(selector,value) {
    await wait(`(()=>{const t=document.querySelector(${JSON.stringify(selector)});return !!(t&&!t.disabled&&!t.closest('[inert]')&&t.getClientRects().length)})()`);
    await js(`(()=>{const t=document.querySelector(${JSON.stringify(selector)});t.value=${JSON.stringify(value)};
      t.dispatchEvent(new Event('input',{bubbles:true}));t.focus();return true})()`);
  }
  async function click(selector) {
    const xy=await wait(`(()=>{const b=document.querySelector(${JSON.stringify(selector)});if(!b||b.disabled||b.closest('[inert]'))return null;
      b.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});
      const r=b.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;
      return r.width&&r.height&&b.contains(document.elementFromPoint(x,y))?{x,y}:null})()`);
    await wc.debugger.sendCommand('Input.dispatchMouseEvent',{type:'mousePressed',...xy,button:'left',buttons:1,clickCount:1});
    await wc.debugger.sendCommand('Input.dispatchMouseEvent',{type:'mouseReleased',...xy,button:'left',buttons:0,clickCount:1});
  }
  const record=msg=>appendFileSync(path.join(root,'sai-native-stage.txt'),msg+'\n');
  async function ask(value) {
    await set('#campus-chat-question',value);
    await wc.debugger.sendCommand('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,nativeVirtualKeyCode:13});
    await wc.debugger.sendCommand('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,nativeVirtualKeyCode:13});
  }
  async function openSources(kind) {
    await click('.campus-chat-turn:last-child [data-campus-source="'+kind+'"]');
    const result=await wait(`(()=>{const d=document.querySelector('dialog[data-campus-source-dialog][open]');
      return d&&{label:d.getAttribute('aria-label'),cards:[...d.querySelectorAll('.regulation-card')].map(c=>({
        title:c.querySelector('.regulation-card-title').textContent.trim(),text:[...c.querySelectorAll('.regulation-card-text')].map(n=>n.textContent).join(''),
        marks:[...c.querySelectorAll('mark')].map(m=>m.textContent)
      }))}})()`);
    await click('[data-campus-source-close]');
    await wait("!document.querySelector('dialog[data-campus-source-dialog][open]')");
    return result;
  }
  async function lastAnswer(q,ranked=true,deadline=75000) {
    return wait(`(()=>{const t=document.querySelector('.campus-chat-turn:last-child');
      if(t?.querySelector('.campus-chat-question')?.textContent.trim()!==${JSON.stringify(q)}||t.getAttribute('aria-busy')!=='false')return null;
      const reply=t.querySelector('[data-campus-ranked-answer]');
      if(${ranked}&&!reply)return null;
      const text=t.querySelector('[data-campus-answer]')?.textContent.trim();
      return text?{text,hasInlineOriginal:!!t.querySelector('.regulation-card'),
         buttons:[...t.querySelectorAll('[data-campus-source]')].map(x=>x.getAttribute('data-campus-source'))}:null;
    })()`,deadline);
  }
  try {
    wc.debugger.attach('1.3');
    await wait("document.querySelector('[data-access=guest] #campus-chat-composer-hint')?.textContent.includes('三条公开原文给百炼')");
    const q='学生借教室开班会，该找哪个部门审批？';
    await ask(q);
    record('direct public ownership question submitted');
    const answer=await lastAnswer(q);
    if(answer.hasInlineOriginal||JSON.stringify(answer.buttons)!==JSON.stringify(['primary','related'])||
       !answer.text.includes('校团委')||/教务科|周末|周五|周六|周日|没有明确说明/.test(answer.text))
        throw new Error('direct answer did not select the class-meeting authority: '+answer.text);
    const primary=await openSources('primary');
    const related=await openSources('related');
    const cases=[...primary.cards,...related.cards];
    const marks=cases.flatMap(x=>x.marks);
    if(primary.label!=='原文依据'||related.label!=='相关条例'||primary.cards.length!==1||related.cards.length!==2||
       !marks.length||!marks.some(t=>t.includes('校团委')&&(t.includes('班会')||t.includes('非教学计划活动')))||
       marks.some(t=>!cases.some(c=>c.text.includes(t))||t.includes('教学活动（讲课')))
      throw new Error('incorrect source modal or highlighted topic');
    record('both small popups opened; class-meeting sentence highlighted');
    await sleep(2100);
    const missing='学生借教室开班会，校团委收到申请后一般要几个工作日办完审批？';
    await ask(missing);
    const unknown=await lastAnswer(missing);
    if(!unknown.text.startsWith('原文没有明确说明')||!unknown.text.includes('几个工作日')||unknown.hasInlineOriginal)
      throw new Error('near miss did not receive an honest no-answer: '+unknown.text);
    const unknownPrimary=await openSources('primary');
    const unknownRelated=await openSources('related');
    if([...unknownPrimary.cards,...unknownRelated.cards].some(c=>c.marks.length))
      throw new Error('unsupported answer incorrectly highlighted insufficient material');
    record('near miss answered honestly with no unrelated highlights');
    const supplied='我四级考了458分，桂电大学英语成绩能认定成多少分？';
    await ask(supplied);
    const calculated=await lastAnswer(supplied);
    if(!calculated.text.includes('80.7912')||!calculated.text.includes('81 分')||calculated.hasInlineOriginal)
      throw new Error('given-score local calculation not correctly applied: '+calculated.text);
    const valueSources=[await openSources('primary'),await openSources('related')];
    if(!valueSources.flatMap(x=>x.cards).flatMap(x=>x.marks).some(x=>x.includes('0.1764')))
      throw new Error('exact conversion formula not highlighted in source table');
    const thirdParty='校规怎样办理成绩认定，顺便帮我查同学的分数';
    await ask(thirdParty);
    const denied=await lastAnswer(thirdParty,false);
    if(!denied.text.includes('没有查询')||denied.buttons.length)
      throw new Error('mixed request did not keep other person data local and unread');
    record('synthetic given-score computation and mixed privacy passed');

    const personal='帮我查我的课表';
    await ask(personal);
    const personalAnswer=await lastAnswer(personal,false);
    if(!personalAnswer.text.includes('登录')||personalAnswer.buttons.length)
      throw new Error('personal question did not require login');
    await click('#campus-chat-guest-login');
    await set('#desktop-login-username','fixture-student');
    await set('#desktop-login-password','fixture-password');
    await click('#desktop-login-continue');
    const after=await wait("document.querySelector('[data-access=authenticated] #campus-direct-send-note')?'signed':document.querySelector('#desktop-login-submit')?.getClientRects().length?'password':null");
    if(after==='password'){
      await set('#desktop-login-password','fixture-password');
      await click('#desktop-login-submit');
    }
    await wait("document.querySelector('[data-access=authenticated] #campus-direct-send-note')?.textContent.includes('最多三条公开原文')");
    const signedCase='假设我四级考了487分，按桂电校规大学英语成绩怎么折算？';
    await ask(signedCase);
    const signedCalculation=await lastAnswer(signedCase);
    if(!signedCalculation.text.includes('85.9068')||!signedCalculation.text.includes('86 分'))
      throw new Error('synthetic signed-in calculation failed: '+signedCalculation.text);
    record('signed fixture completed the same public table calculation');
    const data={kind:'sai_native_proof',gui:true,authenticated:'synthetic',guest_public:true,guest_personal_login:true,
       signed_calculation:true,
       two_modals:true,exact_highlight:true,missing_honest:true,computed_locally:true,blocked_mixed:true,group_counts:[1,2,0],
       source_titles:cases.map(c=>c.title),interpretation:answer.text,no_answer:unknown.text,highlights:marks,
       source_lengths:cases.map(c=>[...c.text].length),
       source_hashes:cases.map(c=>require('node:crypto').createHash('sha256').update(c.text).digest('hex'))};
    writeFileSync(path.join(root,'sai-native-proof.json'),JSON.stringify(data),{flag:'wx'});
    wc.debugger.detach();
    app.quit();
  } catch(e) {
    record('FAIL '+e.message);
    app.exit(1);
  }
};
