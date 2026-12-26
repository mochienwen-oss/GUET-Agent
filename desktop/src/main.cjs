'use strict';

const {app,BrowserWindow,ipcMain,protocol,net,nativeTheme,screen,shell,dialog,clipboard}=require('electron');
const {existsSync,mkdirSync,mkdtempSync,readFileSync,writeFileSync,renameSync}=require('node:fs');
const path=require('node:path');
const {setTimeout:sleep}=require('node:timers/promises');
const {pathToFileURL}=require('node:url');

const entry='guet://app/desktop.html';
const root=path.resolve(__dirname,'..','..');
const renderer=app.isPackaged?path.join(process.resourcesPath,'renderer'):path.join(root,'frontend','dist-desktop');
// The genuine preview cannot share profiles or instance locks with fixture releases.
const syntheticQA=process.env.GUET_CAMPUS_EXPECT_MODE==='synthetic-school';
const backgroundQA=syntheticQA&&process.env.GUET_CAMPUS_QA_BACKGROUND==='1';
const productName=syntheticQA?'GUET-Campus-Gate-096-SyntheticQA':'GUET-Campus-Gate-096';
app.setName(productName);
const dataRoot=backgroundQA?mkdtempSync(path.join(app.getPath('temp'),'guet-campus-gate-096-qa-')):path.join(app.getPath('appData'),productName);
mkdirSync(dataRoot,{recursive:true});
app.setPath('userData',dataRoot);
app.setPath('sessionData',dataRoot);
if(process.platform==='win32')app.setAppUserModelId(syntheticQA?'com.mochienwen.guetagent.campusui.gate096.syntheticqa':'com.mochienwen.guetagent.campusui.gate096');

protocol.registerSchemesAsPrivileged([{scheme:'guet',privileges:{standard:true,secure:true,supportFetchAPI:true,codeCache:true}}]);
const csp="default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'";
const WINDOW_MIN=[720,520];
const WINDOW_DEFAULT={width:1120,height:760};
const saiNativeCheck=backgroundQA&&process.env.GUET_CAMPUS_SAI_NATIVE_CHECK==='1';
let win,client,shown=false,startupPending=!saiNativeCheck,initialBounds,previousChat,saveTimer,rendererEpoch=0;

function safeId(value) {
  if(typeof value!=='string'||!/^[A-Za-z0-9_-]{1,128}$/.test(value))throw new Error('invalid_arguments');
  return value;
}
function text(value,max) {
  if(typeof value!=='string'||!value.trim()||value.length>max||value.includes('\0'))throw new Error('invalid_arguments');
  return value;
}
function checkKeys(args,keys) {
  if(Object.keys(args).some(key=>!keys.includes(key)))throw new Error('invalid_arguments');
}
function verifyFlag(a) {
  checkKeys(a,['verify']);
  if(a.verify!==undefined&&typeof a.verify!=='boolean')throw new Error('invalid_arguments');
  return a.verify===undefined?{}:{verify:a.verify};
}
function noArgs(args) {
  if(Object.keys(args).length) throw new Error('invalid_arguments');
  return {};
}
const campusOps=Object.freeze({
  status:verifyFlag,
  challenge:a=>{
    checkKeys(a,['username']);
    return {username:text(a.username,64)};
  },
  signIn:a=>{
    checkKeys(a,['username','password','challenge_id','captcha']);
    return {username:text(a.username,64),password:text(a.password,256),challenge_id:safeId(a.challenge_id),
      ...(a.captcha===undefined||a.captcha===''?{}:{captcha:text(a.captcha,40)})};
  },
  verifyCode:a=>{
    checkKeys(a,['username','challenge_id','code']);
    return {username:text(a.username,64),challenge_id:safeId(a.challenge_id),code:text(a.code,40)};
  },
  cancelChallenge:a=>{
    checkKeys(a,['username','challenge_id']);
    return {username:text(a.username,64),challenge_id:safeId(a.challenge_id)};
  },
  requestCode:a=>{
    checkKeys(a,['username','challenge_id']);
    return {username:text(a.username,64),challenge_id:safeId(a.challenge_id)};
  },
  signOut:noArgs,
  courseTable:noArgs,
  syncCourseTable:a=>{
    checkKeys(a,['semesterId']);
    if(!Object.hasOwn(a,'semesterId'))return {};
    if(!Number.isSafeInteger(a.semesterId)||a.semesterId<=0)throw new Error('invalid_arguments');
    return {semesterId:a.semesterId};
  },
  capabilities:noArgs,
  copyReply:a=>{checkKeys(a,["text"]);return a;},
  attachTable:a=>{checkKeys(a,["id","name","bytes"]);return a;},
  describeTable:a=>{checkKeys(a,["id","handle","sheet"]);return a;},
  computeTable:a=>{checkKeys(a,["id","handle","sheet","operation","group_by","values","weights","id_column"]);return a;},
  exportAnswer:a=>{checkKeys(a,["id","handle","format"]);return a;},
  downloadArtifact:a=>{checkKeys(a,["id","handle"]);return a;},
  avatarGet:noArgs,
  avatarPut:a=>{checkKeys(a,["bytes","mime"]);return a;},
  avatarDelete:noArgs,
  loginHistory:noArgs,
  memoryList:noArgs,
  memorySet:a=>{checkKeys(a,["key","value"]);return a;},
  memoryForget:a=>{checkKeys(a,["key"]);return a;},
  profileIdentity:noArgs,
  updateProfileName:a=>{checkKeys(a,['displayName']);return {displayName:a.displayName};},
  portalOverview:noArgs, portalRefresh:noArgs, upcomingExams:noArgs, portalStatus:noArgs, portalWait:noArgs, cancelPortalWait:noArgs,
  portalTodos:noArgs,
  portalNotifications:noArgs,
  portalBulletins:noArgs,
  openPortalItem:a=>{checkKeys(a,['id','source']);return {id:a.id,source:a.source};},
  portalMfaStart:noArgs,
  portalMfaVerify:a=>{checkKeys(a,['code']);return {code:a.code};},
  conversationList:noArgs,
  conversationCreate:a=>{checkKeys(a,['title','draftId']);return a;},
  conversationMessages:a=>{checkKeys(a,['id','limit','before']);return a;},
  conversationRename:a=>{checkKeys(a,['id','title']);return a;},
  conversationDelete:a=>{checkKeys(a,['id']);return a;},
  guestChat:a=>{checkKeys(a,['message','sessionId']);return a;},
  guestChatStream:a=>{checkKeys(a,['streamId','message','sessionId']);return a;},
  cancelGuestChatStream:a=>{checkKeys(a,['streamId']);return a;},
  regenerateAnswer:a=>{checkKeys(a,['id','streamId','retryId']);return a;},
  chatIntentionalSend:a=>{checkKeys(a,['id','streamId','text','title','fileHandles','draftId']);return a;},
  chatStream:a=>{checkKeys(a,['id','streamId','text','retryId','title','outboundConsent','fileHandles','draftId']);return a;},
  cancelChatStream:a=>{checkKeys(a,['streamId']);return a;},
  chatTurn:a=>{checkKeys(a,["text"]);return {text:a.text};},
  emailSettings:noArgs,
  saveEmailSettings:a=>a,
  emailDeliveries:noArgs,
  requestEmailVerification:a=>{checkKeys(a,['email']);return a;},
  verifyEmail:a=>{checkKeys(a,['code']);return {code:a.code};},
  previewEmail:a=>a,
  simulateEmail:a=>a, sendReviewedEmail:a=>{checkKeys(a,['sources','previewId']);return a;},
});
function isEntry(url){return typeof url==='string'&&url.split('#',1)[0]===entry;}
function trusted(event) {
  return !!win&&!win.isDestroyed()&&event.sender===win.webContents&&
    event.senderFrame===win.webContents.mainFrame&&isEntry(event.senderFrame?.url);
}
const campusErrorCodes=new Set([
  'invalid_arguments','auth_unavailable','sign_in_required','session_expired',
  'authentication_failed','challenge_required','challenge_input_required','auth_busy','already_authenticated',
  'challenge_expired','invalid_code','school_code_not_sent',
  'invalid_input','unsafe_redirect','invalid_service_response','response_too_large','offline','timeout',
  'rate_limited','request_rejected','access_denied','service_unavailable','service_mode_mismatch','current_semester_unverified','invalid_school_schedule','invalid_school_semester','cancelled',
  'portal_mfa_required','portal_school_login_required','portal_mfa_expired','portal_unavailable',
  'portal_mfa_challenge_active','portal_origin_unavailable','portal_mfa_method_unavailable','portal_read_unavailable',
  'campus_model_unavailable','invalid_campus_tool_call','invalid_classroom_tool_arguments','campus_tool_unavailable','email_preview_required',
  'mail_not_configured','email_verification_required','email_verification_expired','email_verification_failed',
  'email_verification_invalid','email_verification_throttled','email_capture_unavailable','email_preview_unavailable',
  'simulation_recipient_required','invalid_display_name','portal_item_unavailable','portal_open_failed','user_activation_required',
]);
function publicCampusError(error){
  const code=campusErrorCodes.has(error?.code)?error.code:campusErrorCodes.has(error?.message)?error.message:'service_unavailable';
  return {ok:false,error:{code}};
}
ipcMain.handle('guet:campus:request',async(event,operation,args)=>{
  if(!trusted(event))throw new Error('untrusted_campus_request');
  try {
    if(typeof operation!=='string'||!Object.hasOwn(campusOps,operation)||args===null||typeof args!=='object'||Array.isArray(args))throw new Error('invalid_arguments');
    const data=campusOps[operation](args);
    const epoch=rendererEpoch;
    if(operation==='copyReply'){
      const content=text(data.text,65000);clipboard.writeText(content);return {ok:true,value:{copied:true}};
    }
    if(operation==='exportAnswer'||operation==='downloadArtifact'){
      const out=await client.request(operation,data);
      if(!trusted(event)||epoch!==rendererEpoch)throw Error('cancelled');
      const ext=path.extname(out.name).slice(1).toLowerCase();
      if(!['md','docx','xlsx','csv'].includes(ext))throw Error('access_denied');
      const dest=await dialog.showSaveDialog(win,{title:'保存文件',defaultPath:'校园资料.'+ext,filters:[{name:ext.toUpperCase(),extensions:[ext]}]});
      if(dest.canceled||!dest.filePath)return {ok:true,value:{saved:false}};
      if(!trusted(event)||epoch!==rendererEpoch||path.extname(dest.filePath).toLowerCase()!=='.'+ext)throw Error('cancelled');
      const checked=await client.request(operation,data);if(epoch!==rendererEpoch||!trusted(event))throw Error('cancelled');
      await require('node:fs/promises').writeFile(dest.filePath,checked.bytes);
      return {ok:true,value:{saved:true}};
    }
    if(operation==='openPortalItem'){
      const intent=await client.preparePortalOpen(data);
      if(epoch!==rendererEpoch||!trusted(event))throw new Error('cancelled');
      if(intent.simulated)return {ok:true,value:{opened:false,simulated:true}};
      try {await shell.openExternal(intent.target);} catch {throw new Error('portal_open_failed');}
      return {ok:true,value:{opened:true,simulated:false}};
    }
    const value=await client.request(operation,data,(operation==='chatStream'||operation==='regenerateAnswer'||operation==='chatIntentionalSend'||operation==='guestChatStream')?payload=>{
      if(epoch===rendererEpoch&&trusted(event))event.senderFrame.send('guet:campus:chat-event',payload);
    }:undefined);
    if(epoch!==rendererEpoch)throw new Error('cancelled');
    return {ok:true,value};
  }catch(error){return publicCampusError(error);}
});

function clamp(n,min,max){return Math.max(min,Math.min(max,n));}
function validRect(r) {
  return r&&['x','y','width','height'].every(k=>Number.isSafeInteger(r[k])&&Math.abs(r[k])<1000000)&&r.width>0&&r.height>0;
}
function centered(width,height,area){
  return {x:Math.round(area.x+(area.width-width)/2),y:Math.round(area.y+(area.height-height)/2),width,height};
}
function targetArea(bounds) {
  return (validRect(bounds)?screen.getDisplayMatching(bounds):screen.getDisplayNearestPoint(screen.getCursorScreenPoint())).workArea;
}
function fitChat(bounds,area){
  const minimum=[Math.min(WINDOW_MIN[0],area.width),Math.min(WINDOW_MIN[1],area.height)];
  const width=clamp(bounds?.width??WINDOW_DEFAULT.width,minimum[0],area.width);
  const height=clamp(bounds?.height??WINDOW_DEFAULT.height,minimum[1],area.height);
  const middle=centered(width,height,area);
  return {minimum,bounds:{
    width,height,x:clamp(bounds?.x??middle.x,area.x,area.x+area.width-width),
    y:clamp(bounds?.y??middle.y,area.y,area.y+area.height-height),
  }};
}
function placementFile(){return path.join(app.getPath('userData'),'campus-window-state.json');}
function readChat(){
  try {
    const filename=placementFile();
    if(!existsSync(filename))return;
    const saved=JSON.parse(readFileSync(filename,'utf8'));
    if(validRect(saved?.bounds))return {bounds:saved.bounds,maximized:saved.maximized===true};
  } catch {}
}
function snapshotChat(){
  if(!win||win.isDestroyed()||!shown||win.isMinimized()||win.isFullScreen())return;
  const bounds=win.getNormalBounds();
  if(validRect(bounds))previousChat={bounds,maximized:win.isMaximized()};
}
function persistChat(){
  if(saveTimer){clearTimeout(saveTimer);saveTimer=undefined;}
  if(!previousChat)return;
  try {
    const filename=placementFile(), tmp=filename+'.tmp';
    writeFileSync(tmp,JSON.stringify(previousChat),{encoding:'utf8',mode:0o600});
    renameSync(tmp,filename);
  } catch {}
}
function watchPlacement(){
  if(!shown)return;
  snapshotChat();
  if(saveTimer)clearTimeout(saveTimer);
  saveTimer=setTimeout(persistChat,250);
}
function state(){
  return {visible:win.isVisible()&&!win.isMinimized(),startupPending,
    maximized:win.isMaximized(),canMaximize:win.isMaximizable()&&!win.isFullScreen()};
}
function publish(){
  if(win&&!win.isDestroyed()&&!win.webContents.isDestroyed()&&isEntry(win.webContents.mainFrame?.url))
    win.webContents.send('guet:chrome:state-changed',state());
}
function claimStartup(){
  if(!startupPending||!shown||!state().visible)return false;
  startupPending=false;
  publish();
  return true;
}
async function waitForShell(){
  const deadline=Date.now()+15000;
  while(!win.isDestroyed()&&Date.now()<deadline){
    if(isEntry(win.webContents.mainFrame?.url)&&await win.webContents.executeJavaScript("Boolean(document.querySelector('#app')?.firstElementChild)"))return;
    await sleep(75);
  }
  throw new Error('Campus renderer did not mount its shell');
}
const chromeOps=Object.freeze({
  state:()=>state(),
  minimize:()=>{if(win.isMinimizable())win.minimize();},
  toggleMaximize:()=>{
    if(!win.isMaximizable()||win.isFullScreen())return;
    if(win.isMaximized())win.unmaximize();else win.maximize();
  },
  close:()=>win.close(),
  claimStartup,
});
for(const operation of Object.keys(chromeOps)){
  ipcMain.handle('guet:chrome:'+operation,event=>{
    if(!trusted(event))throw new Error('untrusted_window_request');
    return chromeOps[operation]();
  });
}

function installProtocol(){
  protocol.handle('guet',async request=>{
    try {
      const url=new URL(request.url);
      if(url.host!=='app'||url.username||url.password||request.method!=='GET')return new Response(null,{status:403});
      const relative=decodeURIComponent(url.pathname).slice(1);
      if(!relative.split('/').every(s=>s&&s!=='.'&&s!=='..'&&!s.includes('\\')&&!s.includes(':')))return new Response(null,{status:403});
      const destination=path.resolve(renderer,relative);
      if(!destination.startsWith(renderer+path.sep))return new Response(null,{status:403});
      const response=await net.fetch(pathToFileURL(destination).href);
      const headers=new Headers(response.headers);
      headers.set('Content-Security-Policy',csp);
      headers.set('X-Content-Type-Options','nosniff');
      return new Response(response.body,{status:response.status,headers});
    } catch {return new Response(null,{status:404});}
  });
}

if(!app.requestSingleInstanceLock())app.quit();
else {
  app.on('second-instance',()=>{
    if(backgroundQA||!win||win.isDestroyed()||!shown)return;
    if(win.isMinimized())win.restore();
    win.focus();
  });
  app.on('web-contents-created',(_event,contents)=>{
    contents.on('will-navigate',event=>event.preventDefault());
    contents.on('will-attach-webview',event=>event.preventDefault());
    contents.setWindowOpenHandler(()=>({action:'deny'}));
  });
  app.on('window-all-closed',()=>app.quit());
  app.on('before-quit',()=>{
    snapshotChat();persistChat();
    client?.dispose?.();
  });
  void app.whenReady().then(async()=>{
    nativeTheme.themeSource='light';
    client=require('./campus-client.cjs').createCampusClient();
    previousChat=readChat();
    installProtocol();
    const fit=fitChat(previousChat?.bounds,targetArea(previousChat?.bounds));
    initialBounds=fit.bounds;
    win=new BrowserWindow({...initialBounds,minWidth:fit.minimum[0],minHeight:fit.minimum[1],
      show:false,skipTaskbar:backgroundQA,paintWhenInitiallyHidden:false,frame:false,thickFrame:true,resizable:true,maximizable:true,
      title:'GUET-Campus',icon:app.isPackaged?path.join(process.resourcesPath,'guet-agent.ico'):path.join(root,'desktop','resources','guet-agent.ico'),
      webPreferences:{preload:path.join(__dirname,'preload.cjs'),sandbox:true,contextIsolation:true,
        nodeIntegration:false,webSecurity:true,backgroundThrottling:!saiNativeCheck}});
    win.webContents.session.setPermissionRequestHandler((_contents,_permission,reply)=>reply(false));
    win.webContents.session.setPermissionCheckHandler(()=>false);
    win.webContents.session.on('will-download',event=>event.preventDefault());
    // Renderer never makes HTTP calls. Only native, allowlisted IPC uses HTTPS.
    win.webContents.session.webRequest.onBeforeRequest(
      {urls:['http://*/*','https://*/*']},(_request,reply)=>reply({cancel:true})
    );
    for(const event of ['show','hide','minimize','restore','maximize','unmaximize','enter-full-screen','leave-full-screen'])win.on(event,()=>{watchPlacement();publish();});
    win.on('move',watchPlacement);
    win.on('resize',watchPlacement);
    win.on('close',()=>{snapshotChat();persistChat();});
    const resetRenderer=()=>{
      rendererEpoch++;
      client.abandonRenderer();
    };
    win.webContents.on('did-start-navigation',event=>{
      if(event.isMainFrame&&!event.isSameDocument) resetRenderer();
    });
    win.webContents.on('render-process-gone',resetRenderer);
    win.webContents.on('did-finish-load',publish);
    await win.loadURL(entry);
    await waitForShell();
    shown=true;
    if(backgroundQA)win.showInactive();
    else { win.show(); if(previousChat?.maximized)win.maximize(); }
    publish();
    if(saiNativeCheck){
      const runner=path.resolve(process.resourcesPath,'..','..','runtime','service','scripts','evaluation','verify_native_policy_application.cjs');
      await require(runner)(win,app);
    }
  }).catch(()=>{
    console.error('Campus UI startup failed.');
    client?.dispose?.();
    app.exit(1);
  });
}
