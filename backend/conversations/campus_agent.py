"""Campus adapter of the existing provider-native ReAct runtime."""
import asyncio
from concurrent.futures import ThreadPoolExecutor, TimeoutError as BridgeTimeout
from contextvars import copy_context
from threading import BoundedSemaphore
from time import monotonic
from contextlib import suppress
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

# One extra read worker per admitted pair, at most two across the process.
# Do not infer independence from words or from "read_private": calendar and
# exams share a mutable cache; portal reads share a session. Only this pair's
# stores (course cache and mail settings) are independently verified here.
_READ_POOL=ThreadPoolExecutor(max_workers=2,thread_name_prefix="campus-read")
_READ_SLOTS=BoundedSemaphore(2)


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

def request_bridge(loop, awaitable):
    """Wait cooperatively without turning a single tool deadline into a turn abort."""
    future=asyncio.run_coroutine_threadsafe(awaitable,loop)
    try:
        while True:
            check_cancelled()
            try:return future.result(timeout=.15)
            except BridgeTimeout:
                if future.done():return future.result()
    except BaseException:
        future.cancel()
        raise


async def native_events(question, **kwargs):
    """Transport real provisional provider text; only the result is authoritative."""
    events=asyncio.Queue()
    loop=asyncio.get_running_loop()
    def emit(kind,value):
        if kind in ("delta","replace"):
            loop.call_soon_threadsafe(events.put_nowait,(kind,value))
    async def produce():
        try:return await run_native(question,on_output=emit,**kwargs)
        finally:await events.put(("end",None))
    task=asyncio.create_task(produce())
    try:
        while True:
            kind,value=await events.get()
            if kind=="end":break
            yield kind,value
        try:result=await task
        except Exception:
            yield "replace",""
            raise
        yield "result",result
    finally:
        if not task.done():task.cancel()
        with suppress(asyncio.CancelledError,Exception):await task


async def run_native(question, *, provider, request, viewer=None, owner_identity=(),
                     conversation_id=None, previous=(), attachments=(), retry=False, on_output=None, on_receipt=None, recovered=()):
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
    initial.extend(recovered)  # Server-saved, scoped, complete tool pairs from an interrupted retry only.
    cards={};files={};policy_status=[];conflict=False;receipts={};known_refs=set()
    loop=asyncio.get_running_loop()
    # All network/model and explicit async retrieval operations run on the request's event
    # loop. The reusable blocking runtime stays in its existing cooperative worker.
    def bridge(awaitable):
        return request_bridge(loop,awaitable)

    def remember_cards(rows):
        for card in rows:
            key=tuple(card.get(k) for k in ("doc_id","version_id","section_id"))
            cards[key]=card

    if recovered:
        # Reconstruct the same display from the paired, server-owned observations.
        # A retry may not cite a changed regulation or offer a deleted/foreign file.
        by_id={call["id"]:call["function"]["name"] for m in recovered for call in m.get("tool_calls",())}
        def recover_display():
            nonlocal conflict
            from knowledge.regulations.dashscope_sai import verified_source
            from knowledge.regulations.policy_coverage import public_identity
            from artifacts import chat_files
            from application.campus_artifacts import _owned
            from database.db import SessionLocal
            for msg in recovered:
                if msg.get("role")!="tool":continue
                result=json.loads(msg["content"]);name=by_id[msg["tool_call_id"]]
                if name=="search_regulations" and result.get("status")!="error":
                    good=[]
                    for row in result.get("sources") or ():
                        card={**public_identity(row),"title":row.get("title"),"heading_path":row.get("heading_path",[]),
                              "text":row.get("original"),"rank_group":row.get("rank_group")}
                        if public_identity(card) and verified_source(card):
                            remember_cards((card,));good.append(row)
                    if len(good)!=len(result.get("sources") or ()):
                        result.update(sources=good,status="partial" if good else "unavailable",
                                      detail="部分历史依据已无法核实，未作为当前证据。")
                    policy_status.append(result.get("status"));conflict|=bool(result.get("source_conflict"))
                file=result.get("file")
                if isinstance(file,dict):
                    try:
                        with SessionLocal() as db:
                            row=_owned(db,viewer,conversation_id,file.get("file_id",""),suffixes={".md",".docx",".csv",".xlsx"},role="result")
                            files[row.id]=chat_files.public(row)
                    except ApiError:
                        result=error_result("file_unavailable","此前生成的文件当前不可下载；未重新生成。")
                msg["content"]=json.dumps(result,ensure_ascii=False)
        await run_sync(recover_display)

    async def invoke(name,args):
        nonlocal conflict
        check_cancelled()
        if await request.is_disconnected():raise InterruptedError("guest disconnected")
        if name=="search_regulations":
            from knowledge.regulations.desktop_turn import retrieve_public_tool
            result=await retrieve_public_tool(args["query"],provider=provider,run_sync=run_sync,
                                              allow_cloud=True,identity=owner_identity,keywords=args.get("keywords",()))
            display=result["display"];observation=result["observation"]
            remember_cards(display.get("regulation_cards") or ());policy_status.append(display.get("regulations_status"))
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
            if n in WRITES:
                # If cancellation races a committed write, never issue it twice.
                receipts[fingerprint]=error_result("write_unconfirmed","写入结果未确认，未重复执行。")
            result=bridge(invoke(n,clean))
            if n in WRITES:
                receipts[fingerprint]=result
            return result
        return call_scoped(name,args,available=names,runtime_context=context,invoke=handler)

    def prefetch_read(calls):
        if viewer is None or {c["name"] for c in calls}!={"get_course_table","email_status"}:
            return None
        if not _READ_SLOTS.acquire(blocking=False):return None
        call=calls[1];started=monotonic()
        try:
            future=_READ_POOL.submit(copy_context().run,dispatch,call["name"],call["arguments"])
        except BaseException:
            _READ_SLOTS.release()
            raise
        future.add_done_callback(lambda _:_READ_SLOTS.release())
        return future,started

    from conversations import desktop_context as ctx
    from agent.runtime import run_store
    previous_window=initial[:first-2]
    def sanitize(value):return safe_history_text(value,owner_identity)
    summarizer=ctx.provider_summarizer(provider,bridge,sanitize=sanitize)
    def complete(messages,**options):
        nonlocal previous_window
        # Revalidate the login immediately before transmitting a personal observation.
        # An authorization failure never masquerades as an empty result.
        if viewer is not None and len(previous_window)>2:
            try:request.app.state.desktop_school_token(request,viewer)
            except ApiError:previous_window=previous_window[:2]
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
        suffix=messages[first-2:]
        fitted=ctx.fit_native_request([*previous_window,*suffix],len(previous_window),options.get("tools") or (),
                 summarizer=summarizer,tool_choice=options.get("tool_choice","auto"),streaming=options.get("on_delta") is not None)
        previous_window=fitted[:-len(suffix)]
        kwargs={"task":options["task"],"tools":options.get("tools"),"tool_choice":options.get("tool_choice","auto")}
        if options.get("on_delta") is not None:kwargs["on_delta"]=options["on_delta"]
        return bridge(provider.complete_agent(fitted,**kwargs))

    def progress(kind,_):
        if kind=="tool" and on_receipt:
            on_receipt(initial[first:])
    def run():
        handle=run_store.start_run(task="planning",purpose="campus_react",
                                   user_id=getattr(viewer,"id",None),conversation_id=conversation_id)
        try:
            with run_store.bind(handle):
                result=run_turn(initial,task="planning",tools=schemas,execute=dispatch,max_steps=5,max_calls=4,
                                complete_request=complete,on_output=on_output,on_progress=progress,prefetch_read=prefetch_read)
        except BaseException as exc:
            cancelled=isinstance(exc,(InterruptedError,TimeoutError,asyncio.CancelledError))
            run_store.finish_run(handle,status="cancelled" if cancelled else "failed",error_code=type(exc).__name__)
            raise
        run_store.finish_run(handle,status="paused" if result.get("paused") else "succeeded",
                             stop_reason="budget" if result.get("paused") else "answer")
        return result
    runtime=await run_sync(run)
    text=runtime["text"]
    if runtime.get("paused"):
        text=text or "本轮查询步数已用完，尚未获得完整答复。"
    out={"text":text,"calls":runtime["calls"],"files":list(files.values())}
    if policy_status:
        statuses=set(policy_status)
        if cards:
            state="ok" if statuses=={"ok"} else "partial"
        else:
            # Empty observations cannot satisfy an ok/partial source transport
            # contract; keep their most informative actual non-success state.
            state=next((s for s in ("unavailable","clarify","not_found","out_of_scope") if s in statuses),"unavailable")
        out["regulations_status"]=state
        from conversations.answer_stream import source_highlights
        out["regulation_cards"]=source_highlights(question,text,list(cards.values()))
        if conflict:out["source_conflict"]=True
    # Store matched native tool messages, not a semantic goal ledger or synthetic result summaries.
    round_messages=initial[first:]
    return out,round_messages,schemas
