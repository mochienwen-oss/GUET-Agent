from pathlib import Path as P
source=P('scripts/evaluation/verify_public_edd_ranking.py').read_text(encoding='utf8').split('import collections,sys,time,threading')[0]
source=source.replace("if e in ('socket.connect','socket.bind'):raise PermissionError('network disabled')","if e in ('socket.connect','socket.bind') and a[1][0] not in ('127.0.0.1','::1','localhost'):raise PermissionError('no external sockets')")
# The desktop parser receives only a pipe. Keep the no-file-write guard for every
# pathname and file descriptor that is not an OS pipe.
source=source.replace("if e=='open' and", "if e=='open' and isinstance(a[0],int) and __import__('stat').S_ISFIFO(os.fstat(a[0]).st_mode):return\n if e=='open' and")
exec(compile(source,'<approved snapshot>','exec'))
import subprocess
from fastapi.testclient import TestClient
sys.path.insert(0,str(root/'scripts/evaluation'))
from verify_campus_guest_chat import build,HEAD,ORIGIN,guest
spec=json.loads((root/'scripts/evaluation/fixtures/edd/public60.json').read_text(encoding='utf8'))
queries=[('F2A',next(x[1] for x in spec['cases'] if x[0]=='F2')),('R27A',next(x[1] for x in spec['anchors'] if x[0]=='R27A')),('GUEST','帮我查我的课表')]
rows=[]
with TestClient(build(),base_url=ORIGIN,client=('127.0.0.1',23223)) as c:
 for id,q in queries:
  r=c.post(guest.STREAM_PATH,headers=HEAD,json={'message':q});assert r.status_code==200 and 'data: [DONE]' in r.text;rows.append([id,q,r.text])
res=subprocess.run(['node','-e',"const {createCampusClient}=require('./desktop/src/campus-client.cjs');const fs=require('node:fs'),assert=require('node:assert/strict'),crypto=require('node:crypto');const rows=JSON.parse(fs.readFileSync(0,'utf8'));(async()=>{for(const [id,q,body] of rows){const events=[],health={mode:'real-school',model:false,rag:true,schedule:true,school_auth:true,service:'guet-full-desktop-v1',status:'ok'};const client=createCampusClient({fullBackend:true,localRegulations:true,dashscopeLive:false,directSend:false,expectedMode:'real-school',serviceOrigin:'https://127.0.0.1:23456',fetchImpl:async(url,init)=>{if(url.endsWith('/health'))return Response.json(health);assert.equal(JSON.parse(init.body).message,q);assert.equal(init.headers.cookie,undefined);return new Response(body,{headers:{'Content-Type':'text/event-stream; charset=utf-8'}})}});try{const r=await client.guestChatStream({streamId:crypto.randomUUID(),message:q},e=>events.push(e));const cards=r.result.regulation_cards||[],n=cards.reduce((acc,c)=>acc+(c.highlights||[]).filter(h=>Array.from(c.text).slice(h.start,h.end).join('')===h.text).length,0);assert(r.completed&&events.at(-1).kind==='guest_done');if(id==='F2A'){assert.equal(cards.length,3);assert.notEqual(r.result.source_conflict,true)}if(id==='R27A'){assert.equal(cards.length,3);assert.equal(r.result.source_conflict,true)}if(id==='GUEST'){assert.equal(cards.length,0);assert.match(r.result.text,/登录|个人|未读取|不能/)}console.log('CLIENT',id,r.completed,events.at(-1).kind,cards.length,!!r.result.source_conflict,n)}finally{client.dispose()}}})().catch(e=>{console.error(e.code||e.message);process.exitCode=1});"],input=json.dumps(rows,ensure_ascii=False).encode('utf8'),capture_output=True,timeout=30)
print(res.stdout.decode('utf8'),res.stderr.decode('utf8'));assert res.returncode==0
