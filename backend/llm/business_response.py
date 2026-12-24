"""Shared bounded structured-provider call used by retrieval rewriting and explicit diagnostics."""
import asyncio
import json
import httpx
from llm.dashscope_connection import BASE_URL,MODEL
from agent.core.request_control import check_cancelled

async def _call(provider,name,contract,system,data,limit):
    if provider._one_call or provider._sai_check or provider._slots.locked():return None
    body={"model":MODEL,"stream":False,"temperature":0,"enable_thinking":False,"max_tokens":limit,
          "messages":[{"role":"system","content":system},{"role":"user","content":json.dumps(data,ensure_ascii=False)}],
          "tools":[{"type":"function","function":{"name":name,"description":system,"strict":True,
                                                     "parameters":contract.model_json_schema()}}],
          "tool_choice":{"type":"function","function":{"name":name}}}
    from llm.campus_intent import _decode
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
        val=_decode(raw);choices=val.get("choices",[])
        if val.get("model")!=MODEL or len(choices)!=1 or choices[0].get("finish_reason")!="tool_calls":return None
        m=choices[0]["message"];calls=m.get("tool_calls",[])
        if m.get("role")!="assistant" or m.get("refusal") or len(calls)!=1:return None
        call=calls[0]
        if call.get("type")!="function" or call["function"].get("name")!=name:return None
        if provider._observe:
            u=val.get("usage") or {}
            provider._observe({"task":name,"outcome":"returned","prompt_tokens":u.get("prompt_tokens"),"completion_tokens":u.get("completion_tokens")})
        return contract.model_validate(_decode(call["function"]["arguments"]),strict=True)
    except (ValueError,KeyError,TypeError,httpx.HTTPError,TimeoutError):return None
