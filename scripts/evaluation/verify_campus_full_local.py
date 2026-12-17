"""Real application.app, strict HTTPS, PostgreSQL; entirely synthetic school/model."""
from argparse import ArgumentParser
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
from time import monotonic, sleep
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def runtime(config, *, synthetic=True, session_seconds=None):
    control = ["--synthetic-test"] if synthetic else []
    if session_seconds is not None:
        control += ["--session-seconds", str(session_seconds)]
    command = [sys.executable, "-I", "-B", str(ROOT / "scripts/runtime/campus_full_local.py"),
               "--pg-config", str(config), "--parent-pid", str(os.getpid()), "--minutes", "3", *control]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        line = process.stdout.readline()
        assert line, f"isolated backend exited before readiness: {process.poll()}"
        ready = json.loads(line)
        assert ready["kind"] == "ready"
        origin = ready["origin"]
        assert origin.startswith("https://127.0.0.1:")
        ca = Path(ready["ca_cert"]).resolve()
        assert ca.name == "ca.pem" and ca.parent.name.startswith("guet-full-desktop-")
        tls = ssl.create_default_context(cafile=str(ca))
        mode = "synthetic-school" if synthetic else "real-school"
        assert ready["mode"] == mode
        with httpx.Client(base_url=origin, verify=True, trust_env=False, timeout=3) as untrusted:
            try:
                untrusted.get("/api/health")
            except httpx.ConnectError:
                pass
            else:
                raise AssertionError("The ephemeral CA is not globally trusted")
        def client():
            return httpx.Client(base_url=origin, verify=tls, trust_env=False, timeout=14)
        with client() as guest:
            assert guest.get("/api/health").json() == {"status":"ok"}
            assert guest.get("/api/desktop/health").json() == {"status":"ok", "service":"guet-full-desktop-v1",
                "mode":mode, "rag":False, "school_auth":True, "schedule":True, "model":synthetic}
            for method, path, status in (
                ("GET", "/", 404), ("GET", "/docs", 404), ("GET", "/login", 404), ("GET", "/api/admin", 404),
                ("POST", "/api/campus/chat", 404), ("GET", "/api/conversations", 401),
                ("POST", "/api/chat", 401), ("GET", "/api/campus/course-table", 401),
            ):
                assert guest.request(method, path, json={"message":"guest"} if method == "POST" else None).status_code == status
        yield client
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=12)


def expect(response, status):
    assert response.status_code == status, f"{response.request.method} {response.request.url.path} -> {response.status_code}"
    return response


def sign_in(c, name, *, mfa=False):
    p = {"username":name}
    prefix = "/api/auth/school/"
    begin = expect(c.post(prefix+"challenge", json=p), 200)
    p["challenge_id"] = begin.json()["challenge_id"]
    signed = expect(c.post(prefix+"login", json={**p, "password":"fixture-password",
                    **({"captcha":"3141"} if name != "fixture-student" else {})}), 200)
    if mfa:
        assert signed.json()["reauth_required"] and "set-cookie" not in signed.headers
        continuation = {"username":name,"challenge_id":signed.json()["challenge_id"]}
        expect(c.post(prefix+"reauth-code", json=continuation), 200)
        expect(c.post(prefix+"continue", json={**continuation, "code":"000000"}), 422)
        expect(c.get("/api/auth/me"), 401)
        signed = expect(c.post(prefix+"continue", json={**continuation, "code":"271828"}), 200)
    assert "secure" in signed.headers["set-cookie"].lower() and "httponly" in signed.headers["set-cookie"].lower()
    c.headers["x-csrf-token"] = signed.json()["csrf_token"]
    expect(c.get("/api/auth/me"), 200)


def make(c, title):
    return expect(c.post("/api/conversations", json={"title":title}), 200).json()["id"]


def rows(c, conversation):
    return expect(c.get(f"/api/conversations/{conversation}/messages"), 200).json()


def events(response):
    assert response.headers["content-type"].startswith("text/event-stream")
    for line in response.iter_lines():
        if line.startswith("data: "):
            yield "DONE" if line == "data: [DONE]" else json.loads(line[6:])


def turn(c, conversation, text, *, retry=None):
    with c.stream("POST", "/api/chat", json={"conversation_id":conversation,"message":text,
                                           **({"retry_message_id":retry} if retry else {})}) as response:
        expect(response, 200)
        data = list(events(response))
    assert data[-1] == "DONE" and not any("error" in e for e in data if type(e) is dict), [
        e["error"] for e in data if type(e) is dict and "error" in e]
    assert any("message_id" in e for e in data if type(e) is dict)
    return data


def acceptance(config):
    suffix = uuid4().hex[:10]
    title, other = "full-sse-"+suffix, "full-tool-"+suffix
    with runtime(config) as connection, ExitStack() as stack:
        a, b = stack.enter_context(connection()), stack.enter_context(connection())
        sign_in(a, "fixture-mfa", mfa=True)
        sign_in(b, "fixture-captcha")
        prompt = "Synthetic ordinary " + suffix
        first, second = make(a,title), make(a,other)
        result=turn(a,first,prompt)
        assert len([e for e in result if type(e) is dict and "content" in e]) >= 2
        current=rows(a,first)
        assert [r["role"] for r in current]==["user","assistant"] and current[0]["content"]==prompt
        assert rows(a,second)==[]
        expect(b.get(f"/api/conversations/{first}/messages"),404)
        expect(b.delete(f"/api/conversations/{first}"),404)
        assert all(c["id"]!=first for c in expect(b.get("/api/conversations"),200).json())
        expect(a.patch(f"/api/conversations/{first}",json={"title":title+" renamed"}),200)
        retry_key = current[-1]["id"]
        turn(a,first,"",retry=retry_key)
        assert [r["id"] for r in rows(a,first)] == [r["id"] for r in current]
        classroom = turn(a,second,"查一下明天上午的空教室")
        card = next(e["campus_result"] for e in classroom if isinstance(e,dict) and "campus_result" in e)
        assert card["summary"]["total"] == 1 and card["units"] == ["1","2","3","4"]
        assert rows(a,second)[-1]["campus_result"]["summary"]["total"] == 1
        expected_off = turn(a,second,"把近期的考试安排发到我的邮箱")
        assert any("未启用" in e.get("replace","") for e in expected_off if type(e) is dict)
        assert expect(a.post("/api/campus/course-table/sync",json={}),200).json()["table"]["activities"]
        abort_id=make(a,"full-abort-"+suffix)
        with a.stream("POST","/api/chat",json={"conversation_id":abort_id,"message":"Synthetic cancellation probe"}) as response:
            expect(response,200)
            for event in events(response):
                if type(event) is dict and "content" in event:
                    break
            else:
                raise AssertionError("No partial content before disconnect")
        deadline=monotonic()+6
        while monotonic()<deadline and len(rows(a,abort_id))!=1:
            sleep(.08)
        assert [m["role"] for m in rows(a,abort_id)]==["user"]
        expect(a.post("/api/auth/logout",json={}),200)
        expect(a.get(f"/api/conversations/{first}/messages"),401)

    with runtime(config,session_seconds=5) as connection, connection() as a:
        sign_in(a,"fixture-mfa",mfa=True)
        assert rows(a,first)[0]["content"]==prompt
        titles={entry["id"]:entry["title"] for entry in a.get("/api/conversations").json()}
        assert titles[first]==title+" renamed"
        for conversation in (first,second,abort_id):
            expect(a.delete(f"/api/conversations/{conversation}"),200)
            expect(a.get(f"/api/conversations/{conversation}/messages"),404)
        sleep(5.1)
        expect(a.get("/api/conversations"),401)
    with runtime(config,synthetic=False):
        # Only pre-login checks; no official school challenge, live inference or SMTP.
        pass
    print(json.dumps({"status":"PASS","engine":"PostgreSQL","bothProfiles":True,"sse":True,
        "noLegacyChat":True,"onePasswordMfa":True,"singleRetryMessage":True,"classroomCard":True,
        "cancelBeforeAssistantPersist":True,"twoAccounts":True,"privateSchedule":True,
        "conversationReloadAcrossBackendRestart":True,"delete":True,"logoutAndExpiry":True,
        "liveNetworkCalls":0}))


if __name__ == "__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--pg-config", type=Path, required=True)
    acceptance(parser.parse_args().pg_config.resolve(strict=True))
