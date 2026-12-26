"""Actual guest HTTP/SSE and provider seams using public-only synthetic history."""
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch
import httpx

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"evaluation"))
from verify_campus_guest_chat import ORIGIN,HEAD,build,guest,TestClient
from llm.dashscope_live import LiveModel
from llm.dashscope_connection import MODEL
from core.config import settings

class NativeGuestHistory(TestCase):
    def test_scoped_server_history_and_streaming(self):
        app=build()
        seen=[]
        key="ab"*32
        headers={**HEAD,guest.CLOUD_HEADER:key}
        a={**headers,guest.SESSION_HEADER:"a1"*32}
        b={**headers,guest.SESSION_HEADER:"b1"*32}
        def respond(req):
            body=json.loads(req.content)
            seen.append(body)
            response="PUBLIC REPLY"
            message={"role":"assistant","content":response}
            if not body["stream"]:
                return httpx.Response(200,json={"model":MODEL,"choices":[{"index":0,"message":message,"finish_reason":"stop"}]})
            delta=[{"role":"assistant","content":"PUBLIC "},{"content":"REPLY"},{}]
            chunks=[]
            for i,v in enumerate(delta):
                packet={"model":MODEL,"id":"fixture","choices":[{"index":0,"delta":v,"finish_reason":"stop" if i==2 else None}]}
                chunks.append("data: "+json.dumps(packet)+"\n\n")
            return httpx.Response(200,headers={"content-type":"text/event-stream"},content="".join(chunks)+"data: [DONE]\n\n")
        model=LiveModel("synthetic-no-cloud",transport=httpx.MockTransport(respond))
        app.state.desktop_full=SimpleNamespace(guest_cloud_token=key,dashscope_live=model)
        with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",12345)) as client:
            for i,(h,q) in enumerate(((a,"first public question"),(b,"separate public question"),(a,"follow up"),(headers,"legacy isolated"))):
                with patch.object(guest,"monotonic",return_value=10+i*3):
                    r=client.post(guest.STREAM_PATH,headers=h,json={"message":q})
                self.assertEqual(r.status_code,200,r.text)
                self.assertTrue(r.text.endswith("data: [DONE]\n\n"),r.text)
                frames=[json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ") and line!="data: [DONE]"]
                self.assertEqual([v["delta"] for v in frames if "delta" in v],["PUBLIC ","REPLY"],frames)
                self.assertEqual(frames[-1]["result"],{"text":"PUBLIC REPLY"})
            self.assertEqual(len(seen),4)
            self.assertIn({"role":"user","content":"first public question"},seen[2]["messages"])
            self.assertIn({"role":"assistant","content":"PUBLIC REPLY"},seen[2]["messages"])
            self.assertNotIn("first public question",repr(seen[1]))
            self.assertNotIn("separate public question",repr(seen[2]))
            self.assertNotIn("first public question",repr(seen[3]))
            self.assertNotIn(a[guest.SESSION_HEADER],repr(seen))
            bad=client.post(guest.PATH,headers={**HEAD,guest.SESSION_HEADER:a[guest.SESSION_HEADER]},json={"message":"public query"})
            self.assertEqual(bad.status_code,403)
            with patch.object(guest,"monotonic",return_value=1900):
                later=client.post(guest.STREAM_PATH,headers=a,json={"message":"expired history"})
            self.assertEqual(later.status_code,200)
            self.assertNotIn("first public question",repr(seen[-1]))


    def test_deadline_and_disconnect_never_commit_guest_history(self):
        from llm.campus_tokenizer import count
        count("warm tokenizer") # warm before a sub-second deadline fixture
        for path in (guest.PATH,guest.STREAM_PATH):
            for mode in ("deadline","disconnect"):
                with self.subTest(path=path,mode=mode):
                    app=build()
                    calls=[]
                    cancelled=[]
                    started=asyncio.Event()
                    key="ab"*32
                    headers={**HEAD,guest.CLOUD_HEADER:key,guest.SESSION_HEADER:"c1"*32}
                    async def respond(req):
                        body=json.loads(req.content);calls.append(body)
                        if len(calls)==1:
                            started.set()
                            try:await asyncio.sleep(30)
                            except asyncio.CancelledError:
                                cancelled.append(True);raise
                        return httpx.Response(200,json={"model":MODEL,"choices":[{"index":0,"message":{"role":"assistant","content":"fresh"},"finish_reason":"stop"}]})
                    model=LiveModel("synthetic-no-cloud",transport=httpx.MockTransport(respond))
                    app.state.desktop_full=SimpleNamespace(guest_cloud_token=key,dashscope_live=model)
                    with patch.object(guest,"monotonic",return_value=10), patch.object(settings,"agent_request_timeout_seconds",5 if mode=="deadline" else 6):
                        if mode=="deadline":
                            with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",12345)) as client:
                                r=client.post(path,headers=headers,json={"message":"abandoned question"})
                            if path==guest.PATH:self.assertEqual(r.status_code,504,r.text)
                            else:
                                self.assertEqual(r.status_code,200,r.text)
                                self.assertIn("[DONE]",r.text)
                                self.assertNotIn("fresh",r.text)
                        else:
                            async def disconnect():
                                disconnect_signal=asyncio.Event()
                                received=False
                                body=json.dumps({"message":"abandoned question"}).encode()
                                async def receive():
                                    nonlocal received
                                    if not received:
                                        received=True
                                        return {"type":"http.request","body":body,"more_body":False}
                                    await disconnect_signal.wait()
                                    return {"type":"http.disconnect"}
                                async def send(message):pass
                                scope={"type":"http","asgi":{"version":"3.0","spec_version":"2.3"},"http_version":"1.1","method":"POST","scheme":"https","path":path,"raw_path":path.encode(),"query_string":b"",
                                       "headers":[(k.lower().encode(),v.encode()) for k,v in {**headers,"Host":"127.0.0.1:23456","Content-Type":"application/json"}.items()],
                                       "server":("127.0.0.1",23456),"client":("127.0.0.1",12345),"root_path":""}
                                task=asyncio.create_task(app(scope,receive,send))
                                await asyncio.wait_for(started.wait(),3)
                                disconnect_signal.set()
                                try:await asyncio.wait_for(task,2)
                                except (asyncio.CancelledError,RuntimeError):pass
                            asyncio.run(disconnect())
                    self.assertEqual(len(calls),1)
                    self.assertEqual(cancelled,[True])
                    with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",12345)) as client,patch.object(guest,"monotonic",return_value=20):
                        r=client.post(guest.PATH,headers=headers,json={"message":"new turn"})
                    self.assertEqual(r.status_code,200,r.text)
                    self.assertEqual(r.json(),{"text":"fresh"})
                    self.assertEqual(len(calls),2)
                    self.assertNotIn("abandoned question",repr(calls[-1]))

if __name__=="__main__":
    main(verbosity=2)
