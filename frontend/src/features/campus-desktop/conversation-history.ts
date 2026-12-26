export type PagedHistory<T extends {id:string}> = {
  messages:T[]; hasMore:boolean; nextBefore:string|null
}

export function overlapsHistory<T extends {id:string}>(old:PagedHistory<T>,fresh:PagedHistory<T>) {
  const ids=new Set(old.messages.map(m=>m.id))
  return fresh.messages.some(m=>ids.has(m.id))
}

// The preceding page must be earlier than the current cursor. Keep exact
// rows and dedupe opaque message IDs; never pair answers by text similarity.
export function prependHistory<T extends {id:string}>(current:PagedHistory<T>,older:PagedHistory<T>):PagedHistory<T> {
  const ids=new Set(current.messages.map(m=>m.id))
  return {messages:[...older.messages.filter(m=>!ids.has(m.id)),...current.messages],
    hasMore:older.hasMore,nextBefore:older.nextBefore}
}

// A refreshed tail replaces (including regeneration of) its overlapping rows
// without discarding already loaded preceding pages. Disjoint data is never
// presented as a continuous transcript: the real cursor may recover its gap.
export function mergeLatestHistory<T extends {id:string}>(current:PagedHistory<T>|undefined,fresh:PagedHistory<T>):PagedHistory<T> {
  if(!current?.messages.length||!fresh.messages.length)return fresh
  const oldIndex=new Map(current.messages.map((m,i)=>[m.id,i]))
  const overlap=fresh.messages.findIndex(m=>oldIndex.has(m.id))
  if(overlap<0)return fresh
  const start=oldIndex.get(fresh.messages[overlap].id)!
  if(start===0&&overlap>0)return fresh
  const newIds=new Set(fresh.messages.map(m=>m.id))
  return {messages:[...current.messages.slice(0,start).filter(m=>!newIds.has(m.id)),...fresh.messages],
    hasMore:current.hasMore,nextBefore:current.nextBefore}
}
