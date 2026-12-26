"""Shared bounded structured-provider call used by retrieval rewriting and explicit diagnostics."""
import asyncio
import json
from time import monotonic
import httpx
from llm.dashscope_connection import BASE_URL,MODEL
from agent.core.request_control import check_cancelled

async def _call(provider,name,contract,system,data,limit,*,account=False):
    if provider._one_call or provider._sai_check or provider._slots.locked():return None
    body={"model":MODEL,"stream":False,"temperature":0,"enable_thinking":False,"max_tokens":limit,
          "messages":[{"role":"system","content":system},{"role":"user","content":json.dumps(data,ensure_ascii=False)}],
          "tools":[{"type":"function","function":{"name":name,"description":system,"strict":True,
                                                     "parameters":contract.model_json_schema()}}],
          "tool_choice":{"type":"function","function":{"name":name}}}
    from llm.campus_intent import _decode
    reservation=None;usage=None;outcome="failed";started=monotonic()
    if account:
        from agent.runtime import run_store,cost_budget
        from llm.campus_tokenizer import count
        handle=run_store.current()
        check_cancelled()
        if handle is not None and handle.user_id is not None:
            reservation=cost_budget.reserve_call(purpose=name,estimated_input=count(json.dumps(body,ensure_ascii=False)),
                max_output=limit,user_id=handle.user_id,run_id=handle.run_id)
            if not reservation.allowed:return None
    try:
        check_cancelled()
        async with provider._slots,asyncio.timeout(12):
            t=provider._transport or httpx.AsyncHTTPTransport(verify=provider._tls,trust_env=False,retries=0)
            async with httpx.AsyncClient(transport=t,timeout=10,trust_env=False,follow_redirects=False) as c:
                async with c.stream("POST",BASE_URL+"/chat/completions",json=body,headers={"Authorization":"Bearer "+provider._key}) as resp:
                    if resp.status_code!=200:return None
                    raw=bytearray()
                    async for chunk in resp.aiter_bytes():
                        check_cancelled()
                        if len(raw)+len(chunk)>48000:return None
                        raw.extend(chunk)
        val=_decode(raw);choices=val.get("choices",[]);usage=val.get("usage")
        if val.get("model")!=MODEL or len(choices)!=1 or choices[0].get("finish_reason")!="tool_calls":return None
        m=choices[0]["message"];calls=m.get("tool_calls",[])
        if m.get("role")!="assistant" or m.get("refusal") or len(calls)!=1:return None
        call=calls[0]
        if call.get("type")!="function" or call["function"].get("name")!=name:return None
        if provider._observe:
            u=val.get("usage") or {}
            provider._observe({"task":name,"outcome":"returned","prompt_tokens":u.get("prompt_tokens"),"completion_tokens":u.get("completion_tokens")})
        result=contract.model_validate(_decode(call["function"]["arguments"]),strict=True)
        outcome="success"
        return result
    except (ValueError,KeyError,TypeError,httpx.HTTPError,TimeoutError):
        check_cancelled()
        return None
    finally:
        if account:
            run_store.record_llm_call(task=name,purpose=name,attempt=1,status=outcome,
                                      latency_ms=(monotonic()-started)*1000,raw_usage=usage)
            if reservation is not None and usage is not None:cost_budget.settle_call(reservation,usage)
