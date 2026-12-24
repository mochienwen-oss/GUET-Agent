import { readonly, shallowRef } from 'vue'

import type { CampusResult } from '@/features/chat/types'
import type { RegulationCard, RegulationsStatus } from './regulation-evidence'

export type AnswerHighlight = RegulationCard['highlights'][number]
export type GuestReply = {text:string;regulation_cards?:RegulationCard[];regulations_status?:RegulationsStatus;answer_highlights?:AnswerHighlight[]}

export type ContextUsage = {
  used_tokens:number
  max_tokens:number
  compression_threshold_tokens?:number
  target_tokens?:number
  compressed?:boolean
  compression_round?:number
  public_compression_round?:number
  public_compression_status?:'none'|'committed'|'fallback'
  compression_status?:'none'|'committed'|'fallback'
  mode?:'estimated'|'provider'|'local'
  count_source?:'model_tokenizer_estimate'|'utf8_conservative_estimate'
  count_model?:string
  tokenizer_verified?:boolean
  count_exact?:boolean
  scope?:'local_history'
  breakdown?:Partial<Record<'system'|'tools'|'tool_results'|'preferences'|'recent'|'summary'|'retrieval'|'question'|'output_reserve'|'overhead'|'pending',number>>
}
export type ChatStreamEvent = {streamId:string;kind:'delta'|'replace'|'error';text?:string}
  | {streamId:string;kind:'campus_result';campusResult:CampusResult}
  | {streamId:string;kind:'regulation_cards';regulationCards:RegulationCard[];regulationsStatus:RegulationsStatus;answerHighlights?:AnswerHighlight[]}
  | {streamId:string;kind:'guest_status';text:string}
  | {streamId:string;kind:'guest_result';result:GuestReply}
  | {streamId:string;kind:'guest_done'}
  | {streamId:string;kind:'context_usage';usage:ContextUsage}
  | {streamId:string;kind:'conversation';conversation:{id:string;title:string;updatedAt:string}}

export function subscribeCampusChat(listener:(event:ChatStreamEvent)=>void) {
  return desktop().guetCampus?.onChatEvent?.(listener)
}

export interface CampusStatus {
  fullBackend?: true
  dashscopeProbe?: true
  dashscopeLive?: true
  dashscopeDirectSend?: true
  chatAvailable?: boolean
  guestChatAvailable?: true
  guestCloudInterpretation?: true
  configured: boolean
  authAvailable: boolean
  publicAvailable: boolean
  authenticated: boolean
  state: 'unconfigured' | 'guest' | 'authenticated' | 'expired' | 'offline'
  name?: string
  authOrigin?: string
  serviceMode?: 'real-school' | 'synthetic-school'
}
export type Scope = 'public' | 'school'
export type CampusLoginReason = 'first' | 'logout' | 'expired' | 'relogin'
type PublicOperation = 'guestChat' | 'guestChatStream' | 'cancelGuestChatStream' | 'status' | 'challenge' | 'signIn' | 'requestCode' | 'verifyCode' | 'cancelChallenge' | 'signOut'
export type Operation = PublicOperation | 'courseTable' | 'syncCourseTable' | 'capabilities' | 'chatTurn'
  | 'conversationList' | 'conversationCreate' | 'conversationMessages' | 'conversationRename' | 'conversationDelete'
  | 'chatStream' | 'chatIntentionalSend' | 'cancelChatStream'
  | 'portalOverview' | 'portalRefresh' | 'upcomingExams' | 'portalStatus' | 'portalWait' | 'cancelPortalWait' | 'portalTodos' | 'portalBulletins' | 'portalNotifications' | 'portalMfaStart' | 'portalMfaVerify'
  | 'emailSettings' | 'saveEmailSettings' | 'emailDeliveries' | 'previewEmail' | 'simulateEmail' | 'sendReviewedEmail'
  | 'openPortalItem' | 'requestEmailVerification' | 'verifyEmail' | 'profileIdentity' | 'updateProfileName'
  | 'regenerateAnswer' | 'copyReply' | 'attachTable' | 'describeTable' | 'computeTable' | 'exportAnswer' | 'downloadArtifact' | 'avatarGet' | 'avatarPut' | 'avatarDelete' | 'loginHistory' | 'memoryList' | 'memorySet' | 'memoryForget'
const publicOperations = new Set<Operation>(['copyReply','guestChat', 'guestChatStream', 'cancelGuestChatStream', 'status', 'challenge', 'signIn', 'requestCode', 'verifyCode', 'cancelChallenge', 'signOut'])

type Reply =
  | {ok: true; value: unknown}
  | {ok: false; error?: {code?: string}}

type DesktopSurface = Window & {
  guetCampus?: {request(op: Operation, args: Record<string, unknown>): Promise<Reply>; onChatEvent?(listener:(event:ChatStreamEvent)=>void):()=>void}
}

export class CampusRequestError extends Error {
  readonly code: string
  constructor(code: string) {
    super(code)
    this.name = 'CampusRequestError'
    this.code = code
  }
}
const blank: CampusStatus = {configured: false, authAvailable: false, publicAvailable: false, authenticated: false, state: 'unconfigured'}
const status = shallowRef<CampusStatus>(blank)
const scope = shallowRef<Scope | null>(null)
const epoch = shallowRef(0)
const reason = shallowRef<CampusLoginReason>('first')
let boot: Promise<void> | undefined
function desktop() { return window as DesktopSurface }
export const campusStatus = readonly(status)
export const campusScope = readonly(scope)
export const campusEpoch = readonly(epoch)
export const campusLoginReason = readonly(reason)

const invalidSessionCodes=new Set(['401','reauth_required','unauthorized','auth_required','session_expired','sign_in_required','authentication_required','session_invalid','invalid_session'])
export const isCampusSessionInvalid=(code:string)=>invalidSessionCodes.has(code)
export async function campusRequest<T>(op: Operation, args: Record<string, unknown> = {}): Promise<T> {
  const personal = !publicOperations.has(op)
  const guest = op==='guestChat'||op==='guestChatStream'
  if(guest&&(scope.value!=='public'||status.value.authenticated||status.value.guestChatAvailable!==true)){
    throw new CampusRequestError('guest_chat_unavailable')
  }
  if(personal&&(scope.value!=='school'||!status.value.authenticated||!status.value.serviceMode)){
    throw new CampusRequestError('sign_in_required')
  }
  const bridge = desktop().guetCampus
  if (!bridge) {
    if (op === 'status') return {...blank} as T
    throw new CampusRequestError('server_unconfigured')
  }
  const ticket=epoch.value
  let reply: Reply
  try { reply = await bridge.request(op, args) }
  catch { throw new CampusRequestError('client_unavailable') }
  if((personal||guest)&&ticket!==epoch.value)throw new CampusRequestError('cancelled')
  if (reply?.ok === true) return reply.value as T
  const code = reply?.error?.code
  // Portal reauthentication and field-level email errors do not expire
  // the campus session. Only the explicit school-session error codes do.
  if(personal&&typeof code==='string'&&isCampusSessionInvalid(code))void leaveCampus('expired')
  throw new CampusRequestError(typeof code === 'string' && /^[a-z_0-9]{1,48}$/.test(code) ? code : 'client_unavailable')
}

function switchScope(next: Scope | null) {
  if (next === scope.value) return
  scope.value = next
  epoch.value++
}

export async function refreshCampusStatus() {
  const ticket=epoch.value
  const source = await campusRequest<CampusStatus>('status')
  if(ticket!==epoch.value)return status.value
  const serviceMode=source?.serviceMode==='real-school'||source?.serviceMode==='synthetic-school'?source.serviceMode:undefined
  if(scope.value==='school'&&(!serviceMode||source?.authenticated!==true||!['authenticated','offline'].includes(source.state))){
    await leaveCampus('expired')
    return status.value
  }
  status.value = {
    configured: Boolean(serviceMode&&source?.configured===true),
    ...(serviceMode?{serviceMode}:{}),
    ...(source?.dashscopeLive===true&&source.fullBackend===true&&serviceMode?{dashscopeLive:true as const,...(source.dashscopeDirectSend===true?{dashscopeDirectSend:true as const}:{})}:{}),
    ...(source?.dashscopeProbe===true&&source.fullBackend===true&&serviceMode==='synthetic-school'?{dashscopeProbe:true as const}:{}),
    ...(source?.fullBackend===true?{fullBackend:true as const,chatAvailable:source.chatAvailable===true,
      ...(source.guestChatAvailable===true&&serviceMode?{guestChatAvailable:true as const,
        ...(source.guestCloudInterpretation===true&&source.dashscopeLive===true?{guestCloudInterpretation:true as const}:{})}:{})}:{}),
    authAvailable: Boolean(serviceMode&&source?.authAvailable===true),
    publicAvailable: false,
    authenticated: Boolean(serviceMode&&source?.authenticated===true&&(source.state==='authenticated'||source.state==='offline')),
    state: ['guest', 'authenticated', 'expired', 'offline'].includes(source?.state) ? source.state : 'unconfigured',
    ...(serviceMode&&source?.authenticated===true && typeof source?.name === 'string' ? {name: source.name.slice(0, 80)} : {}),
    ...(typeof source?.authOrigin === 'string' && /^https:\/\/[^/?#@\s]+$/.test(source.authOrigin) ? {authOrigin: source.authOrigin} : {}),
  }
  return status.value
}

export function initializeCampus(): Promise<void> {
  return boot ??= (async () => {
    try {
      const initial = await refreshCampusStatus()
      if (initial.authenticated) {
        switchScope('school')
      } else {
        if (initial.state === 'expired') reason.value = 'expired'
        switchScope('public')
      }
    } catch {
      status.value = {...blank, state: 'offline'}
      switchScope('public')
    }
  })()
}

export function enterGuestCampus() {
  if (scope.value !== 'school') switchScope('public')
}
export async function enterSchoolCampus() {
  const checked = await refreshCampusStatus()
  if (!checked.authenticated) return false
  reason.value = 'first'
  switchScope('school')
  return true
}

export async function leaveCampus(why: Exclude<CampusLoginReason, 'first'>) {
  // A delayed school failure must not invalidate an already-public view.
  if (scope.value !== 'school') return
  reason.value = why
  switchScope('public')
  const {name: _name, ...previous} = status.value
  status.value = {...previous, authenticated: false, state: why === 'expired' ? 'expired' : previous.configured ? 'guest' : 'unconfigured'}
  // On expiration, the native adapter already discarded the session. Logout
  // clears the local session even if revocation could not reach the server.
  if (why !== 'expired') {
    void campusRequest('signOut').catch(()=>{ /* the native client clears locally before revocation */ })
  }
}
