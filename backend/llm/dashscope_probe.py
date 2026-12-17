"""One explicitly enabled, non-personal DashScope probe; not a chat provider."""
import json
from threading import Lock
from time import monotonic

import httpx

from agent.core.request_control import check_cancelled
from core.errors import ApiError


from llm.dashscope_connection import BASE_URL, ENV_KEY, MODEL, make_tls, read_key

QUESTION = "请只回答：连接成功"
FIXTURE = "fixture-mfa"
_EXPECTED = ("连接成功", "连接成功。", "连接成功！", "连接成功!", "连接成功.")


def from_config(path, process_value, key_file):
    return Probe(read_key(path, process_value, key_file))


class _ProtocolError(ValueError):
    pass


class Probe:
    __slots__ = ("_key", "_lock", "_reserved", "_attempted")

    def __init__(self, key):
        self._key = key
        self._lock = Lock()
        self._reserved = False
        self._attempted = False

    def reserve(self):
        with self._lock:
            if self._reserved or self._attempted:
                raise ApiError(409,"dashscope_probe_already_used")
            self._reserved = True

    def complete(self, on_delta):
        """Send only literal protocol fields and this one fixed test question."""
        with self._lock:
            if not self._reserved or self._attempted or not callable(on_delta):
                raise ApiError(409,"dashscope_probe_not_available")
            self._attempted = True
            key, self._key = self._key, ""
        outcome, status, returned, usage = "transport_error", None, None, None
        chunks, output, done, finished = 0, "", False, False
        transport_stage = None
        # Do not read/render API errors, raw response headers, prompts or reasoning.
        body = {"model": MODEL, "messages": [{"role":"user","content":QUESTION}],
                "temperature":0, "max_tokens":64, "stream":True,
                "stream_options":{"include_usage":True}}
        cutoff = monotonic()+28
        try:
            check_cancelled()
            tls = make_tls()
            transport = httpx.HTTPTransport(verify=tls, trust_env=False, retries=0)
            timeout = httpx.Timeout(connect=7.0, read=14.0, write=7.0, pool=7.0)
            with httpx.Client(transport=transport, timeout=timeout,
                              trust_env=False, follow_redirects=False) as client:
                with client.stream("POST", BASE_URL+"/chat/completions", json=body,
                                   headers={"Authorization":"Bearer "+key,"Accept":"text/event-stream"}) as response:
                    status = response.status_code
                    if status != 200:
                        outcome = "http_error"
                        raise ApiError(503,"dashscope_probe_provider_rejected")
                    if "text/event-stream" not in response.headers.get("content-type","").lower():
                        raise _ProtocolError()
                    received, buffer = 0, b""
                    for raw in response.iter_bytes():
                        check_cancelled()
                        received += len(raw)
                        if received>65536 or monotonic()>cutoff:
                            raise _ProtocolError()
                        buffer += raw
                        while b"\n" in buffer:
                            line,buffer=buffer.split(b"\n",1)
                            if not line.startswith(b"data:"):
                                continue
                            line=line[5:].strip()
                            if line==b"[DONE]":
                                done=True
                                break
                            event=json.loads(line)
                            if type(event) is not dict or event.get("error"):
                                raise _ProtocolError()
                            if event.get("model")==MODEL:
                                returned=MODEL
                            counts = event.get("usage")
                            if type(counts) is dict:
                                names=("prompt_tokens","completion_tokens","total_tokens")
                                if all(type(counts.get(k)) is int and 0<=counts[k]<=100000 for k in names):
                                    usage={k:counts[k] for k in names}
                            choices=event.get("choices")
                            if type(choices) is not list or len(choices)>1:
                                raise _ProtocolError()
                            for choice in choices:
                                if type(choice) is not dict or choice.get("index",0)!=0:
                                    raise _ProtocolError()
                                reason=choice.get("finish_reason")
                                if reason not in (None, "stop"):
                                    raise _ProtocolError()
                                finished=finished or reason=="stop"
                                part=choice.get("delta") or {}
                                if type(part) is not dict or part.get("tool_calls") or part.get("function_call"):
                                    raise _ProtocolError()
                                delta=part.get("content") or ""
                                if not isinstance(delta,str):
                                    raise _ProtocolError()
                                if delta:
                                    output+=delta
                                    if len(output)>24 or not any(x.startswith(output.strip()) for x in _EXPECTED):
                                        raise _ProtocolError()
                                    chunks+=1
                                    on_delta(delta)
                        if done:
                            break
                    if not done or not finished or output.strip() not in _EXPECTED or not chunks:
                        raise _ProtocolError()
            outcome="ok"
            return {"text":output, "calls":[], "usage":usage,
                    "message":{"role":"assistant","content":output}}
        except (InterruptedError, TimeoutError):
            outcome="cancelled"
            raise
        except (_ProtocolError, ValueError, UnicodeError):
            outcome="protocol_error"
            raise ApiError(503,"dashscope_probe_invalid_response") from None
        except httpx.HTTPError as error:
            outcome="transport_error"
            if isinstance(error, httpx.ConnectError) and "CERTIFICATE_VERIFY_FAILED" in str(error):
                transport_stage = "tls_before_http"
            raise ApiError(503,"dashscope_probe_transport_failed") from None
        finally:
            print(json.dumps({"kind":"dashscope_probe","attempt":1,"outcome":outcome,
                  "http_status":status,"requested_model":MODEL,"returned_model":returned,
                  "usage":usage,"chunks":chunks,"transport_stage":transport_stage}),flush=True)
