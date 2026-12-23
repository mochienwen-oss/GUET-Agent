// Usage: node test-context-meter-browser.mjs <built-desktop-directory> <Chrome executable>
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { extname, join, resolve } from 'node:path'

const build=resolve(process.argv[2])
const profile=await mkdtemp(join(tmpdir(),'guet-meter-'))
const fixture=String.raw`
let listen,last,call=0
let saved=[]
window.guetCampus={
  onChatEvent(fn){listen=fn;return ()=>{}},
  async request(op,args){
    if(op==='status')return {ok:true,value:{name:'Fixture',state:'authenticated',configured:true,authenticated:true,
      authAvailable:true,fullBackend:true,chatAvailable:true,serviceMode:'synthetic-school'}}
    if(op==='conversationList')return {ok:true,value:[]}
    if(op==='conversationMessages')return {ok:true,value:saved}
    if(op==='chatStream'){
      const streamId=args.streamId, kind='context_usage'
      listen({streamId,kind:'conversation',conversation:{id:'fixture',title:'Fixture'}})
      if(last)listen({streamId:last,kind,usage:{mode:'local',used_tokens:0,max_tokens:258000}})
      if(++call===1)listen({streamId,kind,usage:{used_tokens:129000,max_tokens:258000,mode:'local',scope:'local_history',
        compressed:true,compression_status:'committed',compression_round:2,
        public_compression_status:'committed',public_compression_round:1,
        breakdown:{system:14,tools:0,recent:84220,summary:96,retrieval:0,question:7,output_reserve:4096}}})
      last=streamId
      listen({streamId,kind:'delta',text:'fixture reply'})
      saved=[{id:'1',role:'user',content:args.text||'fixture input'},{id:'2',role:'assistant',content:'fixture reply'}]
      return {ok:true,value:{saved:true}}
    }
    return {ok:false,error:{code:'fixture_not_enabled'}}
  },
}
const el=s=>document.querySelector(s)
const delay=ms=>new Promise(r=>setTimeout(r,ms))
const check=(condition,message)=>{if(!condition)throw Error(message)}
async function wait(predicate){
  for(let i=0;i<160;i++){if(predicate())return;await delay(30)}
  throw Error('DOM deadline: '+predicate)
}
async function run(){
  const toggle='.context-meter-toggle', detail='#campus-context-detail', field='#campus-chat-question'
  await wait(()=>el(toggle)&&el(field)&&!el(field).disabled&&!el(field).closest('[inert]'))
  const meter=el(toggle)
  check(meter.textContent.trim()==='—','legacy must not claim zero')
  meter.closest('.context-meter').dispatchEvent(new PointerEvent('pointerenter',{pointerType:'mouse'}))
  await wait(()=>meter.getAttribute('aria-expanded')==='true')
  check(el(detail).textContent.includes('暂无用量数据'),'hover must show honest legacy status')
  meter.closest('.context-meter').dispatchEvent(new PointerEvent('pointerleave',{pointerType:'mouse'}))
  await wait(()=>meter.getAttribute('aria-expanded')==='false')
  meter.focus()
  await wait(()=>meter.getAttribute('aria-expanded')==='true')
  meter.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))
  await wait(()=>meter.getAttribute('aria-expanded')==='false')
  meter.click()
  await wait(()=>meter.getAttribute('aria-expanded')==='true')
  const input=el(field)
  input.focus()
  input.value='fixture input'
  input.dispatchEvent(new Event('input',{bubbles:true}))
  await wait(()=>!el('#campus-chat-send').disabled)
  el('#campus-chat-send').click()
  await wait(()=>meter.textContent.includes('50%')&&el('form.campus-chat-composer').getAttribute('aria-busy')==='false')
  meter.focus()
  await wait(()=>meter.getAttribute('aria-expanded')==='true')
  check(el(detail).textContent.includes('129,000 / 258,000 tokens')&&el(detail).querySelectorAll('dt').length===7,
    'usage ratio and seven categories must render')
  check(el(detail).textContent.includes('不是云模型实际收到的内容'),'local estimate must be clear')
  check(el(detail).textContent.includes('65.3%'),'recent history share of attributed tokens')
  check(el(detail).textContent.includes('已更新公开校规云端摘要（第 1 轮）'),'public summary path is distinguished')
  const retry=document.querySelector('.campus-chat-turn button')
  check(retry&&!retry.disabled,'retry exists')
  retry.click()
  await wait(()=>meter.textContent.trim()==='—'&&el('form.campus-chat-composer').getAttribute('aria-busy')==='false')
  check(call===2,'retry attempted rather than skipped')
  document.documentElement.dataset.contextMeterQa='passed'
}
run().catch(e=>document.documentElement.dataset.contextMeterQa=e.message)
`
const src=(await readFile(join(build,'desktop.html'),'utf8')).replace('</head>','<script src="/fixture.js"></script></head>')
const mime={'.css':'text/css','.js':'text/javascript','.json':'application/json','.svg':'image/svg+xml','.png':'image/png'}
const server=createServer(async(req,res)=>{
  const url=new URL(req.url,'http://127.0.0.1')
  try {
    if(url.pathname==='/')return res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'}).end(src)
    if(url.pathname==='/fixture.js')return res.writeHead(200,{'Content-Type':'text/javascript; charset=utf-8'}).end(fixture)
    if(!/^\/[a-z0-9_./-]+$/i.test(url.pathname)||url.pathname.includes('..'))throw Error('invalid path')
    const file=join(build,url.pathname)
    res.writeHead(200,{'Content-Type':mime[extname(file)]??'application/octet-stream'}).end(await readFile(file))
  } catch {if(!res.headersSent)res.writeHead(404);res.end()}
})
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve))
try {
  const target='http://127.0.0.1:'+server.address().port+'/'
  const chrome=spawn(process.argv[3],['--headless','--disable-gpu','--no-first-run','--disable-background-networking',
    '--force-prefers-reduced-motion','--dump-dom','--virtual-time-budget=9000','--user-data-dir='+profile,target],
    {stdio:['ignore','pipe','ignore'],windowsHide:true,timeout:40000})
  let html=''
  chrome.stdout.setEncoding('utf8').on('data',chunk=>{html+=chunk})
  await new Promise((resolve,reject)=>{chrome.on('error',reject);chrome.on('close',resolve)})
  const marker=html.match(/data-context-meter-qa="([^"]+)"/)?.[1]
  assert.equal(marker,'passed')
  console.log('Desktop renderer context meter browser smoke passed.')
} finally {
  server.closeAllConnections()
  server.close()
  await rm(profile,{recursive:true,force:true,maxRetries:4,retryDelay:250})
}
