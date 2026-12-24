"""Campus adapter of the existing provider-native ReAct runtime."""
import asyncio
from concurrent.futures import TimeoutError as BridgeTimeout
import json
import re
from types import SimpleNamespace
from agent.core.request_control import check_cancelled, run_sync
from core.errors import ApiError
from llm.dashscope_live import scan_native_text

# These are existing tool capabilities, never an intent classifier.
SCHOOL = ("get_course_table","read_campus_alerts","read_notifications","read_todos","read_bulletins",
          "exams","free_classrooms","email_status","email_preview")
ARTIFACTS = ("describe_table","compute_table","create_document")
MEMORY = ("read_campus_preferences","set_campus_preference","forget_campus_preference","list_memories","forget_memories")
WRITES = frozenset(("compute_table","create_document","set_campus_preference","forget_campus_preference","forget_memories"))

def available_tools(request, viewer, selected=(), retry=False):
    # Guest may select a school capability, then receive the actual lack of authorization.
    names = ["search_regulations", *SCHOOL]
    if viewer is not None:
        names.append("read_tool_result")
        if getattr(request.app.state,"campus_memory_enabled",False):names.extend(MEMORY)
        if getattr(request.app.state,"desktop_full",None) is not None:
            if selected:names.extend(ARTIFACTS[:2])
            if not retry:names.append("create_document")
    if retry:names=[n for n in names if n not in WRITES and n!="email_preview"]
    return tuple(names)

def tool_schemas(request,viewer,selected=(),retry=False):
    from agent.orchestration.tools.catalog import campus_schemas
    return campus_schemas(available_tools(request,viewer,selected,retry))

def is_native(model):
    return callable(getattr(model,"complete_agent",None)) and not (
        getattr(model,"_one_call",False) or getattr(model,"_sai_check",False))

def safe_history_text(value, identity):
    """Redact concrete secrets only; ordinary user-supplied facts and dates remain usable."""
    if not isinstance(value,str):return value
    from llm.dashscope_live import _NATIVE_SECRET
    dates={}
    def hold(m):
        key="〈日历日期"+str(len(dates))+"〉";dates[key]=m.group();return key
    masked=re.sub(r"(?<!\d)20\d{2}[-年](?:0?[1-9]|1[0-2])[-月](?:0?[1-9]|[12]\d|3[01])日?(?!\d)",hold,value)
    masked=re.sub(r"[^\s@,，;；：:]+@[^\s@,，;；]+\.[^\s@,，;；]+","[已隐藏]",masked)
    masked=_NATIVE_SECRET.sub("[已隐藏]",masked)
    for item in identity:
        if isinstance(item,str) and len(item)>=2:masked=re.sub(re.escape(item),"[已隐藏]",masked,flags=re.I)
    for key,date in dates.items():masked=masked.replace(key,date)
    return masked

def safe_observation(value, *, identity=(), file_ids=()):
    # Explicit adapter public records and authorized selected file references only.
    secret_keys={"password","passwd","token","access_token","refresh_token","session_token","session",
                 "cookies","cookie","authorization","secret","credential","api_key","otp","student_id",
                 "username","user_id","owner_id","path","url","download_url","email","recipient"}
    if isinstance(value,dict):
        return {k:safe_observation(v,identity=identity,file_ids=file_ids)
                for k,v in value.items() if isinstance(k,str) and k.casefold() not in secret_keys}
    if isinstance(value,(list,tuple)):
        return [safe_observation(v,identity=identity,file_ids=file_ids) for v in value]
    if isinstance(value,str):
        return value if value in file_ids else safe_history_text(value,identity)
    return value

def planning_allowed(question,identity=()):
    # Compatibility name for isolated diagnostics; the active path checks concrete credentials.
    try:scan_native_text(question,identity=identity)
    except ApiError:return False
    return True

def error_result(code,detail):
    return {"status":"error","error":{"code":code,"detail":detail}}

async def run_native(question, *, provider, request, viewer=None, owner_identity=(),
                     conversation_id=None, previous=(), attachments=(), retry=False):
    """One shared run_turn, with ASGI's already-authenticated request as its tool scope."""
    from agent.runtime.loop import run_turn
    from agent.orchestration.tools.catalog import campus_schemas, call_scoped
    from llm.campus_prompt import react_messages
    from agent.runtime.tools.policy import args_fingerprint
    from agent.orchestration.campus_parameter_flow import campus_today
    selected=tuple(attachments)
    names=available_tools(request,viewer,selected,retry)
    schemas=campus_schemas(names)
    context=SimpleNamespace(user_id=viewer.id,conversation_id=conversation_id) if viewer is not None else None
    # Historical summaries were previously local-only; remove concrete credentials before forwarding.
    history=[{**m,"content":safe_history_text(m.get("content"),owner_identity)}
             if m.get("role") in ("user","assistant") and not m.get("tool_calls") else m for m in previous]
    initial=react_messages(question,today=campus_today().isoformat(),history=history,attachments=selected)
    first=len(initial)
    cards={};files={};policy_status=[];conflict=False;receipts={};known_refs=set()
    loop=asyncio.get_running_loop()
    # All network/model and explicit async retrieval operations run on the request's event
    # loop. The reusable blocking runtime stays in its existing cooperative worker.
    def bridge(awaitable):
        f=asyncio.run_coroutine_threadsafe(awaitable,loop)
        try:
            while True:
                check_cancelled()
                try:return f.result(timeout=.15)
                except BridgeTimeout:
                    if f.done():return f.result()
        except BaseException:
            f.cancel();raise

    async def invoke(name,args):
        nonlocal conflict
        check_cancelled()
        if await request.is_disconnected():raise InterruptedError("guest disconnected")
        if name=="search_regulations":
            from knowledge.regulations.desktop_turn import retrieve_public_tool
            result=await retrieve_public_tool(args["query"],provider=provider,run_sync=run_sync,
                                              allow_cloud=True,identity=owner_identity,keywords=args.get("keywords",()))
            display=result["display"];observation=result["observation"]
            new={}
            for card in display.get("regulation_cards") or ():
                key=tuple(card.get(k) for k in ("doc_id","version_id","section_id"))
                if not all(key):key=(card.get("title"),tuple(card.get("heading_path",())),card.get("text"))
                new[key]=card
            if len(cards.keys()|new.keys())>8:
                # Existing eight-card desktop limit: don't expose evidence without its source view.
                return error_result("source_display_limit","本轮显示的独立原文小节已到上限；请基于已取得的依据回答或另行查询。")
            cards.update(new);policy_status.append(display.get("regulations_status"))
            conflict=conflict or bool(display.get("source_conflict"))
            return observation
        if viewer is None:
            return error_result("login_required","未登录；没有读取校园账号数据。")
        try:
            if name in SCHOOL:
                handler=getattr(request.app.state,"desktop_native_tool",None)
                if handler is None:return error_result("tool_unavailable","校园服务接口未启用。")
                data=await run_sync(handler,request,viewer,conversation_id,name,args)
            elif name=="read_tool_result":
                from agent.runtime.tools import results as stored
                request.app.state.desktop_school_token(request,viewer)
                data=await run_sync(stored.read,context,**args)
            elif name in ("list_memories","forget_memories"):
                from memory import user_memory
                request.app.state.desktop_school_token(request,viewer)
                data=await run_sync(getattr(user_memory,name),runtime_context=context,**args)
                if name=="list_memories":
                    known_refs.update(r["id"] for r in data.get("memories",[]) if isinstance(r,dict) and isinstance(r.get("id"),str))
            elif name in MEMORY:
                from application.campus_memory import list_values,set_value,remove
                from database.db import SessionLocal
                def preferences():
                    request.app.state.desktop_school_token(request,viewer)
                    with SessionLocal() as db:
                        if name=="set_campus_preference":set_value(db,viewer.id,args["key"],args["value"])
                        elif name=="forget_campus_preference":remove(db,viewer.id,args["key"])
                        return {"status":"success","data":{"items":[{"key":k,"value":v} for k,v in list_values(db,viewer.id).items()]}}
                data=await run_sync(preferences)
            else:
                from application.campus_artifacts import execute
                from database.db import SessionLocal
                def artifact():
                    with SessionLocal() as db:
                        return execute(name,args,db=db,user=viewer,conversation_id=conversation_id,
                                       selected_attachment_ids=selected)
                data=await run_sync(artifact)
        except ApiError as e:
            return error_result("login_required" if e.status_code==401 else str(e.status_code),str(e.message))
        if not isinstance(data,dict):return error_result("invalid_result","工具未返回可核对的结果。")
        file=data.get("file")
        if isinstance(file,dict) and file.get("file_id"):
            files[file["file_id"]]=file
        clean=safe_observation(data,identity=owner_identity,file_ids=(*selected,*files,*known_refs))
        if name not in ("read_tool_result","list_memories","forget_memories") and name in (*SCHOOL,*ARTIFACTS):
            from agent.runtime.tools import results as stored
            if isinstance(clean.get("sources"),dict):
                # Externalizer expects source citations; school per-source status is part of data.
                clean={**clean,"data":{"sources":clean["sources"],"result":clean.get("data")}}
                clean.pop("sources",None)
            clean=await run_sync(stored.externalize,clean,user_id=viewer.id,conversation_id=conversation_id,tool=name)
            if isinstance(clean.get("data"),dict) and clean["data"].get("result_ref"):
                known_refs.add(clean["data"]["result_ref"])
        return clean

    def dispatch(name,args):
        def handler(n,clean):
            fingerprint=(n,args_fingerprint(clean))
            if n in WRITES and fingerprint in receipts:
                # Replay the same confirmed receipt on provider retries. Never duplicate a write.
                return receipts[fingerprint]
            result=bridge(invoke(n,clean))
            if n in WRITES:
                receipts[fingerprint]=result
            return result
        return call_scoped(name,args,available=names,runtime_context=context,invoke=handler)

    def complete(messages,**options):
        # Revalidate the login immediately before transmitting a personal observation.
        # An authorization failure never masquerades as an empty result.
        if viewer is not None and any(m.get("role")=="tool" for m in messages[first:]):
            # File-only and public-only turns do not require a current school ticket.
            school_private=(*SCHOOL,*MEMORY,"read_tool_result")
            school_calls=any(c.get("function",{}).get("name") in school_private for m in messages[first:]
                             for c in (m.get("tool_calls") or []))
            if school_calls:
                try:request.app.state.desktop_school_token(request,viewer)
                except ApiError:
                    # The tool's actual denial is safe; replace any earlier data once the grant is lost.
                    school_ids={c["id"] for m in messages[first:] for c in m.get("tool_calls",[]) if c.get("function",{}).get("name") in school_private}
                    for m in messages[first:]:
                        if m.get("role")=="tool" and m.get("tool_call_id") in school_ids:
                            value=json.loads(m["content"])
                            if value.get("status") in ("error","needs_login","needs_mfa"):continue
                            m["content"]=json.dumps(error_result("login_required","校园会话失效；不再使用之前的个人查询结果。"),ensure_ascii=False)
        return bridge(provider.complete_agent(messages,task=options["task"],tools=options.get("tools"),
                                               tool_choice=options.get("tool_choice","auto")))

    runtime=await run_sync(run_turn,initial,task="planning",tools=schemas,execute=dispatch,max_steps=5,max_calls=3,
                           complete_request=complete)
    text=runtime["text"]
    if runtime.get("paused"):
        text=text or "本轮查询步数已用完，尚未获得完整答复。"
    out={"text":text,"calls":runtime["calls"],"files":list(files.values())}
    if policy_status:
        out["regulations_status"]="partial" if len(set(policy_status))>1 else policy_status[-1]
        from conversations.answer_stream import source_highlights
        out["regulation_cards"]=source_highlights(question,text,list(cards.values()))
        if conflict:out["source_conflict"]=True
    # Store matched native tool messages, not a semantic goal ledger or synthetic result summaries.
    round_messages=initial[first:]
    return out,round_messages,schemas
