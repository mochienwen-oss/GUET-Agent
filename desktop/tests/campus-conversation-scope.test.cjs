const {test}=require('node:test')
const assert=require('node:assert/strict')
const {createConversationRequests}=require('../../frontend/src/features/campus-desktop/conversation-request-scope.ts')
const defer=()=>{let resolve;const promise=new Promise(r=>{resolve=r});return {promise,resolve}}
test('concurrent upload and chat send share one server creation for one draft',async()=>{
 const session={id:1};let count=0;const pending=defer()
 const scope=createConversationRequests((id,epoch)=>id===1&&epoch===7?session:undefined)
 const create=()=>{count++;return pending.promise}
 const upload=scope.ensure(1,7,create),send=scope.ensure(1,7,create)
 assert.equal(count,1);pending.resolve({id:'A'})
 assert.deepEqual(await Promise.all([upload,send]),['A','A'])
 assert.equal(session.serverId,'A')
})
test('different conversations stay isolated when creations and message reads arrive out of order',async()=>{
 const sessions=new Map([[1,{id:1}],[2,{id:2}]])
 const scope=createConversationRequests((id,epoch)=>epoch===7?sessions.get(id):undefined)
 const a=defer(),b=defer()
 const first=scope.ensure(1,7,()=>a.promise),second=scope.ensure(2,7,()=>b.promise)
 b.resolve({id:'B'});a.resolve({id:'A'})
 assert.deepEqual(await Promise.all([first,second]),['A','B'])
 const old=scope.read(1,7,'A'),latest=scope.read(1,7,'A'),another=scope.read(2,7,'B')
 assert.equal(old(),false);assert.equal(latest(),true);assert.equal(another(),true)
})
test('switch account or logout invalidates pending create and read without deleting the original history',async()=>{
 let epoch=7;const old={id:1},next={id:2,serverId:'other'}
 const sessions=new Map([[old.id,old]])
 const scope=createConversationRequests((id,ticket)=>ticket===epoch?sessions.get(id):undefined)
 const pending=defer(),p=scope.ensure(1,7,()=>pending.promise),read=scope.read(1,7,'old')
 epoch++;scope.reset();sessions.set(next.id,next)
 pending.resolve({id:'old'})
 await assert.rejects(p,/cancelled/)
 assert.equal(read(),false);assert.equal(old.serverId,undefined);assert.equal(next.serverId,'other')
})
