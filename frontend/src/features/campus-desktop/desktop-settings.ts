import { ref, watch } from 'vue'

function desktopPreference(name:string){
  const key='guet:desktop:'+name
  let initial=false
  try{initial=localStorage.getItem(key)==='1'}catch{/* Unavailable in this window. */}
  const setting=ref(initial)
  watch(setting,value=>{
    try{localStorage.setItem(key,value?'1':'0')}catch{/* Still active for this window. */}
  },{flush:'sync'})
  return setting
}
export const notificationAutoRefresh=desktopPreference('notification-auto-refresh')
export const reduceInteractionMotion=desktopPreference('reduce-interaction-motion')
