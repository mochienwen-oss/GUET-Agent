"""Offline DeepSeek Chat Completions acceptance, never serving a live checkout.

Usage: python -B scripts/evaluation/verify_model_layer_asgi.py
The default source is this Git checkout. Only whitelisted source files are copied
into fresh OS temp storage. Use --source PATH for another checkout or --checkout
PATH for a prepared temporary checkout without .env. Use the project interpreter.

This exercises actual FastAPI chat and PPT routes, automatic title generation,
the grading model wrapper, SQLite accounting, and PPT tool transcripts/state.
Provider HTTP, the PostgreSQL chat lease, memory access/token estimates, and the
two workspace bootstrap subprocesses are replaced; no external service is used.
"""
import argparse
import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path, PurePosixPath

FIXTURE_URL = "https://model-layer-fixture.invalid/v1"
FIXTURE_KEY = "synthetic-offline-only"
MODEL = "deepseek-fixture"
TASK_TOKENS = {"planning": 1024, "title": 73, "grading": 155, "ppt": 1536}
CHAT_TITLE = "Fixture title"
GRADE = {"score": 7, "comment": "fixture only"}
TOOL_REASONING = "fixture-only tool reasoning"
PPT_TITLE = "Fixture updated tool title"
PPT_FINAL = "Fixture PPT read and update completed."
PROPOSED = [
    ("call_fixture_read", "read_file", {"path": "@project/sources/brief.json"}),
    ("call_fixture_update", "update_presentation_brief", {"title": PPT_TITLE}),
]


def forbid_network(event, args):
    if event in {"socket.connect", "socket.bind"} and isinstance(args[1], tuple) and args[1][0] in ("127.0.0.1", "::1"):
        # Windows asyncio creates an internal numeric socket pair; only allow that helper.
        frame = sys._getframe(1)
        for _ in range(6):
            if frame is None:
                break
            if frame.f_code is socket._fallback_socketpair.__code__:
                return
            frame = frame.f_back
    if event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname",
                 "socket.sendto", "subprocess.Popen", "os.system", "os.startfile"}:
        raise PermissionError("offline fixture blocked " + event)


def model_cfg():
    return {
        "version": "llm-api/2",
        "deepseek": {
            "base_url": FIXTURE_URL, "model": MODEL, "api_key_env": "GUET_EVAL_MODEL_KEY",
            "context_window_tokens": 32000, "parameters": {"thinking": {"type": "enabled"}},
        },
        "tasks": {name: {"max_output_tokens": limit} for name, limit in TASK_TOKENS.items()},
    }


def sse(events):
    return "".join("data: " + (e if isinstance(e, str) else json.dumps(e, ensure_ascii=False)) +
                   "\n\n" for e in events).encode("utf-8")


class Provider:
    def __init__(self, httpx):
        self.httpx = httpx
        self.chat_calls = []
        self.ppt_calls = []
        self.title_calls = []
        self.grading_calls = []

    @staticmethod
    def _tool_responses(body):
        return {m["tool_call_id"]: json.loads(m["content"])
                for m in body["messages"] if m["role"] == "tool"}

    @staticmethod
    def _usage():
        return {"prompt_tokens": 23, "completion_tokens": 5, "total_tokens": 28}

    @classmethod
    def _stream_response(cls, text, calls=()):
        def chunk(delta, reason=None):
            return {"id": "chatcmpl-fixture", "model": MODEL,
                    "choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}
        packets = [chunk({"content": x}) for x in (text[:5], text[5:]) if x]
        if calls:
            packets.append(chunk({"reasoning_content": TOOL_REASONING}))
            for i, (call_id, name, args) in enumerate(calls):
                args = json.dumps(args, ensure_ascii=False)
                packets.append(chunk({"tool_calls": [{"index": i, "id": call_id, "type": "function",
                                                     "function": {"name": name, "arguments": args[:7]}}]}))
                packets.append(chunk({"tool_calls": [{"index": i, "function": {"arguments": args[7:]}}]}))
        return packets + [chunk({}, "tool_calls" if calls else "stop"),
                          {"usage": cls._usage()}, "[DONE]"]

    @staticmethod
    def _body(request, *, stream):
        assert str(request.url) == FIXTURE_URL + "/chat/completions"
        assert request.headers["Authorization"] == "Bearer " + FIXTURE_KEY
        body = json.loads(request.read())
        assert body["model"] == MODEL and body["stream"] is stream
        assert body["thinking"] == {"type": "enabled"}
        assert "max_completion_tokens" not in body and isinstance(body["messages"], list)
        return body

    def send_sync(self, request):
        body = self._body(request, stream=True)
        names = {tool["function"]["name"] for tool in body.get("tools", ())}
        if "read_file" in names:
            assert body["max_tokens"] == TASK_TOKENS["ppt"]
            assert {"read_file", "update_presentation_brief"} <= names
            self.ppt_calls.append(body)
            outputs = self._tool_responses(body)
            if len(self.ppt_calls) == 1:
                assert not outputs
                packets = self._stream_response("", PROPOSED)
            else:
                assert len(self.ppt_calls) == 2
                assert set(outputs) == {p[0] for p in PROPOSED}
                assert any(m.get("reasoning_content") == TOOL_REASONING and m.get("tool_calls")
                           for m in body["messages"])
                assert all(out["status"] == "success" for out in outputs.values())
                assert "Fixture PPT goal" in json.dumps(outputs["call_fixture_read"]["data"])
                assert outputs["call_fixture_update"]["data"]["brief"]["goal"] == PPT_TITLE
                packets = self._stream_response(PPT_FINAL)
        else:
            assert body["max_tokens"] == TASK_TOKENS["planning"] and not names, body
            self.chat_calls.append(body)
            assert any(m.get("role") == "user" and "synthetic ordinary question" in m.get("content", "")
                       for m in body["messages"])
            packets = self._stream_response(f"Fixture ordinary turn {len(self.chat_calls)}.")
        return self.httpx.Response(200, headers={"content-type": "text/event-stream"},
                                   content=sse(packets), request=request)

    async def send_async(self, request):
        body = self._body(request, stream=False)
        if body["max_tokens"] == TASK_TOKENS["title"]:
            assert "response_format" not in body and not body.get("tools"), body
            assert "synthetic ordinary question" in body["messages"][-1]["content"]
            self.title_calls.append(body)
            content = CHAT_TITLE
        else:
            assert body["max_tokens"] == TASK_TOKENS["grading"]
            assert body["response_format"] == {"type": "json_object"} and not body.get("tools")
            assert "synthetic rubric" in body["messages"][-1]["content"]
            self.grading_calls.append(body)
            content = json.dumps(GRADE)
        return self.httpx.Response(200, json={
            "id": "chatcmpl-fixture-json", "model": MODEL,
            "choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": self._usage(),
        }, request=request)


def run(checkout, work):
    # Drop inherited service endpoints, model keys, file paths and other local
    # application settings before Python imports the copied backend.
    os_env = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATH", "PATHEXT",
              "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
              "PROGRAMFILES", "PROGRAMFILES(X86)", "TEMP", "TMP", "TMPDIR",
              "CONDA_PREFIX", "LANG", "LC_ALL", "LC_CTYPE"}
    for name in tuple(os.environ):
        if name.upper() not in os_env:
            os.environ.pop(name, None)
    cfg = work / "model-fixture.json"
    cfg.write_text(json.dumps(model_cfg()), encoding="utf-8")
    os.environ.update(DATABASE_URL=f"sqlite:///{(work / 'fixture.sqlite').as_posix()}", REDIS_URL="",
                      VECTOR_BACKEND="qdrant", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      LLM_API_CONFIG_PATH=str(cfg), GUET_EVAL_MODEL_KEY=FIXTURE_KEY,
                      PYTHONDONTWRITEBYTECODE="1")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(checkout / "backend"))
    sys.addaudithook(forbid_network)
    import core.platform_boot
    import httpx
    from sqlalchemy import create_engine
    from agent.runtime import model_calls, run_store
    from campus import tasks
    from core.config import settings
    from database import db
    from security.passwords import hash_password
    from application.app import app
    from conversations import routes as conversations, titles
    from memory import history, user_memory
    from presentations.execution import subgraph
    from presentations.master import master_workspace

    assert Path(db.__file__).resolve().is_relative_to(checkout)
    settings.admin_username = "fixture-user"
    settings.agent_daily_token_budget = 200000
    settings.agent_ppt_workdir = str(work / "ppt")
    settings.agent_ppt_timeout_sec = 20
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    db.SessionLocal.configure(bind=engine)
    db.Base.metadata.create_all(engine)
    with db.SessionLocal() as session:
        user = db.User(username=settings.admin_username, name="Fixture user",
                       password_hash=hash_password("fixture-only-password"), role="admin")
        session.add(user)
        session.commit()
        fixture_user_id = user.id
    tasks.latest = lambda **_: None
    history.covered_id = lambda *_: 0
    history._tokens = lambda text: (len(text) + 3) // 4
    history.history = lambda rows, *_, **__: [{"role": r["role"], "content": r["content"]} for r in rows]
    user_memory.read = lambda *_: ""
    user_memory.enqueue = lambda *_, **__: None

    held, lock = set(), threading.Lock()
    class FixtureLease:
        def __init__(self, conversation):
            with lock:
                assert conversation not in held
                held.add(conversation)
            self.id = conversation

        def close(self):
            with lock:
                held.discard(self.id)
    conversations.ConversationLease = FixtureLease

    def init_command(name, args, cwd, **kwargs):
        cwd = Path(cwd).resolve()
        assert cwd.is_relative_to(work.resolve())
        if name == "project_manager.py":
            assert args[0] == "init" and args[2] == "--dir" and Path(args[3]).resolve() == cwd
            project = (cwd / args[1]).resolve()
            assert project.is_relative_to(cwd)
            (project / "svg_output").mkdir(parents=True)
        else:
            assert name == "attribution_guard.py" and not args, (name, args)
        return {"exit_code": 0, "output": "fixture workspace bootstrap"}
    master_workspace.command = init_command
    provider = Provider(httpx)
    httpx.HTTPTransport.handle_request = lambda _, request: provider.send_sync(request)
    httpx.AsyncHTTPTransport.handle_async_request = lambda _, request: provider.send_async(request)

    async def acceptance():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.local") as client:
            logged = await client.post("/api/auth/login", json={
                "username": "fixture-user", "password": "fixture-only-password"})
            assert logged.status_code == 200, logged.text
            client.headers["X-CSRF-Token"] = logged.json()["csrf_token"]
            question = "Hello, this is a synthetic ordinary question."
            conv = await client.post("/api/conversations", json={"title": titles.placeholder_title(question)})
            assert conv.status_code == 200, conv.text
            conversation = conv.json()["id"]

            async def ask(payload, expected, new_title=None):
                response = await client.post("/api/chat", json={"conversation_id": conversation, **payload})
                assert response.status_code == 200, response.text
                assert response.headers["content-type"].split(";")[0] == "text/event-stream"
                wire = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
                assert wire[-1] == "[DONE]" and wire.count("[DONE]") == 1, wire
                events = [json.loads(line) for line in wire[:-1]]
                assert not [e for e in events if e.get("error")], events
                assert "user_message_id" in events[0]
                assert "".join(event.get("content", "") for event in events) == expected, events
                assert [e["replace"] for e in events if "replace" in e][-1] == expected
                assert [e["title"] for e in events if "title" in e] == ([new_title] if new_title else []), events
                identifier = [e["message_id"] for e in events if "message_id" in e]
                assert len(identifier) == 1
                out = await client.get(f"/api/conversations/{conversation}/messages")
                assert out.status_code == 200, out.text
                rows = out.json()
                assert len(rows) == 2 and rows[0]["role"] == "user" and rows[1]["role"] == "assistant", rows
                assert rows[1]["id"] == identifier[0] and rows[1]["content"] == expected
                return rows[0]["id"], rows[1]["id"]

            ids = await ask({"message": question}, "Fixture ordinary turn 1.", CHAT_TITLE)
            retry_ids = await ask({"message": "", "retry_message_id": ids[1]}, "Fixture ordinary turn 2.")
            assert ids == retry_ids and not held and len(provider.chat_calls) == 2
            conv_list = await client.get("/api/conversations")
            assert next(c for c in conv_list.json() if c["id"] == conversation)["title"] == CHAT_TITLE
            assert len(provider.title_calls) == 1
            print("PASS: ordinary /api/chat SSE, title event and persistence, retry replaces exact id", flush=True)

            task = await client.post("/api/ppt/tasks", json={
                "conversation_id": conversation, "brief": {"goal": "Fixture PPT goal", "audience": "fixture staff"}})
            assert task.status_code == 200, task.text
            task_id = task.json()["task_id"]
            submission = await client.post(f"/api/ppt/task/{task_id}/messages", json={
                "expected_revision": task.json()["revision"], "message": "Please read my brief and update its title."})
            assert submission.status_code == 202, submission.text
            state = None
            for _ in range(240):
                poll = await client.get(f"/api/ppt/task/{task_id}")
                assert poll.status_code == 200, poll.text
                state = poll.json()
                if not state["background_running"]:
                    break
                await asyncio.sleep(.03)
            assert state["stage"] == "dialogue" and not state["background_running"], state
            assert state["brief"]["goal"] == PPT_TITLE and state["chat_messages"][-1]["content"] == PPT_FINAL, state
            assert state["progress"]["tool_calls"] == 2 and state["progress"]["model_requests"] == 2, state
            assert state["progress"]["total_tokens"] == 56
            restored = subgraph.load_state(task_id, for_resume=True)
            assert restored["chat_messages"][-1]["content"] == PPT_FINAL, restored["chat_messages"]
            assert restored["brief"]["goal"] == PPT_TITLE
            assert {m["tool_call_id"] for m in restored["master"]["messages"] if m["role"] == "tool"} == {
                p[0] for p in PROPOSED}
            assert TOOL_REASONING not in json.dumps(state["chat_messages"])
            print("PASS: PPT HTTP background worker, two native tool IDs, prior reasoning replay, final state", flush=True)

            trace = {}
            grading = await run_store.call_in_run_async(
                task="grading", purpose="grading", user_id=fixture_user_id, conversation_id=conversation,
                fn=lambda: model_calls.complete(
                    [{"role": "user", "content": "Apply the synthetic rubric and output JSON."}],
                    task="grading", purpose="grading", json_object=True, trace=trace),
            )
            assert json.loads(grading["text"]) == GRADE and len(provider.grading_calls) == 1
            assert trace["api_requests"][0]["task"] == "grading" and trace["api_responses"][0]["usage"]["total_tokens"] == 28
            print("PASS: grading through the guarded model wrapper, JSON/task budget, audit and usage", flush=True)

        with db.SessionLocal() as session:
            runs = session.query(db.AgentRun).all()
            calls = session.query(db.AgentCall).all()
            budget = session.query(db.AgentBudgetDay).one()
            reservations = session.query(db.AgentBudgetReservation).all()
            statuses = sorted((r.purpose, r.status) for r in runs)
            assert statuses == [("chat", "succeeded"), ("chat", "succeeded"), ("grading", "succeeded"),
                                ("ppt", "succeeded"), ("title", "succeeded")], statuses
            assert len([c for c in calls if c.kind == "tool" and c.status == "success"]) == 2
            assert len([c for c in calls if c.kind == "llm" and c.status == "success"]) == 6
            assert len(reservations) == 6 and {r.status for r in reservations} == {"settled"}
            assert budget.used == 168 and budget.reserved == 0
        print("PASS: SQLite run telemetry, six DeepSeek usages settled, no leaked reservations", flush=True)

    try:
        asyncio.run(acceptance())
    finally:
        engine.dispose()


def source_candidate(path):
    if path.parts[:1] != ("backend",) or any(
        part.startswith(".") or part in {"data", "tests", "__pycache__"} for part in path.parts
    ):
        return False
    if path.parts[:4] == ("backend", "agent", "skills", "ppt_master"):
        return len(path.parts) == 5 and path.name in {
            "__init__.py", "registry.py", "manifest.json", "SKILL.md"
        }
    return path.suffix == ".py" or (
        path.suffix == ".txt" and (
            path.parts[:3] == ("backend", "agent", "prompts")
            or path.parts[:2] == ("backend", "prompts")
            or path.as_posix() == "backend/presentations/master/ppt-agent.txt"
        )
    )


def copy_backend_source(source, isolated):
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    paths = subprocess.check_output(
        ["git", "-C", str(source), "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "backend"],
        env=env,
    ).decode("utf-8").split("\0")
    for path in sorted({PurePosixPath(raw) for raw in paths if raw and source_candidate(PurePosixPath(raw))}):
        local = source.joinpath(*path.parts)
        if not local.exists():
            continue  # A tracked module moved in the working tree.
        if not local.is_file() or not local.resolve().is_relative_to(source):
            raise ValueError(f"source path outside checkout: {path}")
        target = isolated.joinpath(*path.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(local, target)
    if not (isolated / "backend" / "application" / "app.py").is_file():
        raise ValueError("expected GUET backend sources were not found")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--source", type=Path, help="read-only Git checkout to snapshot")
    inputs.add_argument("--checkout", type=Path, help="already isolated temporary backend fixture")
    opts = parser.parse_args()
    tmp = Path(tempfile.gettempdir()).resolve()
    with tempfile.TemporaryDirectory(prefix="guet-model-asgi-", dir=tmp) as directory:
        work = Path(directory)
        if opts.checkout is not None:
            checkout = opts.checkout.resolve(strict=True)
            if (checkout == tmp or not checkout.is_relative_to(tmp) or not (checkout / "backend").is_dir()
                    or (checkout / ".env").exists() or (checkout / "backend" / ".env").exists()):
                parser.error("--checkout must be a disposable backend under OS temp with no .env")
        else:
            source = (opts.source or Path(__file__).resolve().parents[2]).resolve(strict=True)
            checkout = work / "copied-source"
            copy_backend_source(source, checkout)
        run(checkout, work)


if __name__ == "__main__":
    main()
