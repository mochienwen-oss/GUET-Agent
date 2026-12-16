"""One explicitly enabled, non-personal DashScope probe; not a chat provider."""
from hashlib import sha256
from pathlib import Path
import json
import re
import ssl
from threading import Lock
from time import monotonic

import httpx

from agent.core.request_control import check_cancelled
from core.errors import ApiError


BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
MODEL = "deepseek-v4.1-flash-1017"
ENV_KEY = "DASHSCOPE_API_KEY"
QUESTION = "请只回答：连接成功"
FIXTURE = "fixture-mfa"
_PUBLIC_CA_SHA256 = "bb92c6ac31c92f4f553bffd6bf093db02c858c23e111b0b4df9bafa3fdbe00d1"
_EXPECTED = ("连接成功", "连接成功。", "连接成功！", "连接成功!", "“连接成功”")
# RFC 6750 b64token; reject whitespace and every header/control separator.
_KEY = re.compile(r"[A-Za-z0-9._~+/\-]{12,4096}=*")
_ASSIGN = re.compile(rb"(?:export[ \t]+)?DASHSCOPE_API_KEY[ \t]*=(.*)")


def make_tls():
    bundle = Path(__file__).resolve().parent / "resources" / "certifi-2026.11.20.pem"
    public = bundle.read_bytes()
    if sha256(public).hexdigest() != _PUBLIC_CA_SHA256:
        raise RuntimeError("dashscope_public_ca_integrity_failed")
    # Only exact verified public roots are included. No enterprise roots,
    # global trust changes, or skipping certificate and hostname validation.
    return ssl.create_default_context(cadata=public.decode("ascii"))


def from_config(path, process_value, key_file):
    """Validate public metadata first, then read only the one approved private variable."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))["deepseek"]
        if (data["base_url"], data["model"], data["api_key_env"]) != (BASE_URL, MODEL, ENV_KEY):
            raise ValueError()
    except (OSError, ValueError, TypeError, KeyError):
        raise RuntimeError("dashscope_untrusted_config") from None
    if not process_value:
        original = Path(r"D:\guet-agent\.env")
        if key_file is None or key_file.resolve(strict=True) != original:
            raise RuntimeError("dashscope_key_missing")
        count = 0
        with original.open("rb") as stream:
            for line in stream:
                raw = line.removeprefix(b"\xef\xbb\xbf").strip()
                match = _ASSIGN.fullmatch(raw)
                if match:
                    count += 1
                    if count > 1:
                        raise RuntimeError("dashscope_key_ambiguous")
                    value = match[1].strip()
                    if value[:1] in (b"'", b'"') and value.endswith(value[:1]):
                        value = value[1:-1]
                    try:
                        process_value = value.decode("ascii")
                    except UnicodeDecodeError:
                        raise RuntimeError("dashscope_key_invalid") from None
    if not isinstance(process_value,str) or len(process_value.strip()) > 4096 or not _KEY.fullmatch(process_value.strip()):
        raise RuntimeError("dashscope_key_missing_or_invalid")
    return Probe(process_value.strip())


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
