type ScopedConversation = {id:number; serverId?:string}

// UI ownership only: do not create a second server conversation for the same
// local draft, and never apply an asynchronous read to a replaced session.
export function createConversationRequests<T extends ScopedConversation>(find:(id:number,epoch:number)=>T|undefined) {
  const creating=new Map<number,Promise<string>>()
  const reads=new Map<number,symbol>()
  async function ensure(id:number,epoch:number,create:(session:T)=>Promise<{id:string}>) {
    const session=find(id,epoch)
    if(!session)throw Error('cancelled')
    if(session.serverId)return session.serverId
    const pending=creating.get(id)
    if(pending)return pending
    const request=(async()=>{
      const saved=await create(session)
      if(find(id,epoch)!==session)throw Error('cancelled')
      session.serverId=saved.id
      return saved.id
    })()
    creating.set(id,request)
    try{return await request}
    finally{if(creating.get(id)===request)creating.delete(id)}
  }
  function read(id:number,epoch:number,serverId:string) {
    const token=Symbol()
    reads.set(id,token)
    return ()=>reads.get(id)===token&&find(id,epoch)?.serverId===serverId
  }
  function reset(){creating.clear();reads.clear()}
  return {ensure,read,reset,isCreating:(id:number)=>creating.has(id)}
}
