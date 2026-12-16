'use strict';
const {contextBridge,ipcRenderer}=require('electron');

contextBridge.exposeInMainWorld('guetCampus',{
  onChatEvent(listener){
    if(typeof listener!=='function')throw new TypeError('Missing chat listener');
    const handler=(_event,payload)=>listener(payload);
    ipcRenderer.on('guet:campus:chat-event',handler);
    return ()=>ipcRenderer.removeListener('guet:campus:chat-event',handler);
  },
  request:(operation,args={})=>{
    if((operation==='openPortalItem'||operation==='chatTurn'||operation==='chatStream'||operation==='requestCode')&&globalThis.navigator?.userActivation?.isActive!==true)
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
