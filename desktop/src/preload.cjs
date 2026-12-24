'use strict';
const {contextBridge,ipcRenderer}=require('electron');

// Only a trusted composer click or Enter opens a one-dispatch window for this draft.
let pinnedDraft, retryHandle, mailApproval;
function pin(event){
  if(!event.isTrusted||navigator.userActivation?.isActive!==true)return;
  if(event.type==='click'&&event.button===0){const handle=event.target?.closest?.('[data-retry-id]')?.dataset.retryId;if(handle){retryHandle=handle;setTimeout(()=>{if(retryHandle===handle)retryHandle=undefined},0);return}}
  if(event.type==='click'&&event.button===0&&event.target?.closest?.('#campus-mail-confirm-send')){
    const stamp=mailApproval={};setTimeout(()=>{if(mailApproval===stamp)mailApproval=undefined},0);
  }
  const field=document.getElementById('campus-chat-question');
  const button=document.getElementById('campus-chat-send');
  if(!field||field.disabled||!button||button.disabled)return;
  if(event.type==='click'){
    if(event.button!==0||!button.contains(event.target))return;
  }else if(event.target!==field||event.key!=='Enter'||event.repeat||event.isComposing||
           event.shiftKey||event.altKey||event.ctrlKey||event.metaKey)return;
  const pin={text:field.value.trim()};
  pinnedDraft=pin;
  setTimeout(()=>{if(pinnedDraft===pin)pinnedDraft=undefined;},0);
}
globalThis.addEventListener('click',pin,true);
globalThis.addEventListener('keydown',pin,true);

contextBridge.exposeInMainWorld('guetCampus',{
  onChatEvent(listener){
    if(typeof listener!=='function')throw new TypeError('Missing chat listener');
    const handler=(_event,payload)=>listener(payload);
    ipcRenderer.on('guet:campus:chat-event',handler);
    return ()=>ipcRenderer.removeListener('guet:campus:chat-event',handler);
  },
  request:(operation,args={})=>{
    if(operation==='sendReviewedEmail'){const approved=mailApproval;mailApproval=undefined;if(!approved||!navigator.userActivation?.isActive)return Promise.resolve({ok:false,error:{code:'user_activation_required'}})}
    if(operation==='regenerateAnswer'){const id=retryHandle;retryHandle=undefined;if(!id||args?.retryId!==id||!navigator.userActivation?.isActive)return Promise.resolve({ok:false,error:{code:'user_activation_required'}})}
    if(operation==='chatIntentionalSend'||operation==='guestChat'||operation==='guestChatStream'){
      const pin=pinnedDraft;
      pinnedDraft=undefined;
      const draft=operation==='chatIntentionalSend'?args?.text:args?.message;
      if(!pin?.text||draft!==pin.text||navigator.userActivation?.isActive!==true)
        return Promise.resolve({ok:false,error:{code:'user_activation_required'}});
      return ipcRenderer.invoke('guet:campus:request',operation,args);
    }
    if((['copyReply','exportAnswer','downloadArtifact'].includes(operation)||operation==='openPortalItem'||operation==='chatTurn'||operation==='chatStream'||operation==='requestCode')&&globalThis.navigator?.userActivation?.isActive!==true)
      return Promise.resolve({ok:false,error:{code:'user_activation_required'}});
    return ipcRenderer.invoke('guet:campus:request',operation,args);
  },
});

contextBridge.exposeInMainWorld('guetWindowChrome',{
  getState:()=>ipcRenderer.invoke('guet:chrome:state'),
  minimize:()=>ipcRenderer.invoke('guet:chrome:minimize'),
  toggleMaximize:()=>ipcRenderer.invoke('guet:chrome:toggleMaximize'),
  close:()=>ipcRenderer.invoke('guet:chrome:close'),
  claimStartup:()=>ipcRenderer.invoke('guet:chrome:claimStartup'),
  onState(listener){
    if(typeof listener!=='function')throw new TypeError('Missing window state listener');
    const handler=(_event,state)=>listener(state);
    ipcRenderer.on('guet:chrome:state-changed',handler);
    return ()=>ipcRenderer.removeListener('guet:chrome:state-changed',handler);
  },
});
