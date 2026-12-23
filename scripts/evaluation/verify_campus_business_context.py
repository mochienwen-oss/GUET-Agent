"""Offline checks for student task scope, strict isolation and lossless turn selection."""
from datetime import date
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from conversations import campus_context as ctx
from core.errors import ApiError
from memory import history as history_module


class TaskCards(unittest.TestCase):
    def setUp(self):
        self.identity = {"token": "synthetic-token-alpha", "owner": 11, "conversation": 21, "source_id": 30}
        self.today = date(2026, 12, 17)

    def card(self, intent, question, outcome="verified"):
        return ctx.add_record({"text": "student reply"}, ctx.card_record(
            intent, **self.identity, question=question, today=self.today, outcome=outcome))

    def test_schedule_uses_absolute_dates_and_latest_user_correction(self):
        first = self.card("schedule", "明天的课表")
        card = ctx.active_card(first, **self.identity)
        self.assertEqual(card["slots"]["start_date"], "2026-12-18")
        self.assertEqual(ctx.schedule_followup(card, "那后天呢？"), "查询后天课表")
        second = self.card("schedule", "查询后天课表")
        self.assertEqual(ctx.active_card(second, **self.identity)["slots"]["start_date"], "2026-12-19")
        self.assertIsNone(ctx.schedule_followup(card, "帮我查空教室"))

    def test_no_private_scope_or_token_echo_in_public_history(self):
        data = self.card("schedule", "明天的课表")
        self.assertNotIn(self.identity["token"], repr(data))
        self.assertEqual(ctx.public_answer(data), {"text": "student reply"})
        self.assertIsNotNone(ctx.active_card(data, **self.identity))
        for changes in ({"owner": 12}, {"conversation": 22}, {"token": "another-login"},
                        {"token": ""}, {"source_id": 31}):
            with self.subTest(changes=changes):
                self.assertIsNone(ctx.active_card(data, **(self.identity | changes)))

    def test_public_policy_version_is_exact_and_does_not_cross_domains(self):
        info = ctx.active_card(self.card("desktop_regulations", "我想看2025年版"), **self.identity)
        self.assertEqual(info["slots"]["requested_edition"], 2025)
        self.assertIn("2023 年版", ctx.policy_edition_followup(info, "那2023版呢？"))
        self.assertIsNone(ctx.policy_edition_followup(info, "帮我查课表"))
        self.assertIsNone(ctx.schedule_followup(info, "那后天呢"))
        self.assertEqual(ctx.query_after_switch("先不查课表，给我看教学平台通知"), "给我看教学平台通知")

    def test_private_policy_stays_local_and_tutoring_is_out(self):
        self.assertTrue(ctx.private_policy_mix("我的成绩够不够英语成绩认定条件"))
        self.assertFalse(ctx.private_policy_mix("英语成绩认定的条件是什么"))
        self.assertEqual(ctx.desktop_reply("帮我做一道高数题", None), ctx.UNSUPPORTED_TUTORING)
        self.assertEqual(ctx.desktop_reply("随便写一篇影评", None), ctx.CLARIFY_SCOPE)
        self.assertIsNone(ctx.desktop_reply("怎么补办校园卡", "conversation"))

    def test_unavailable_business_never_claims_success(self):
        self.assertIn("没有查询", ctx.desktop_reply("查空教室", "classroom"))
        self.assertIn("铃铛", ctx.desktop_reply("查我的通知", "campus_alerts"))
        data = self.card("classroom", "明天查空教室", "not_executed")
        self.assertEqual(ctx.active_card(data, **self.identity)["status"], "not_executed")


class WholeTurns(unittest.TestCase):
    def test_incomplete_prefix_and_turn_are_dropped_not_sliced(self):
        rows = [{"id": i, "role": role, "content": str(i)*2} for i, role in enumerate(
            ["assistant", "user", "user", "assistant", "user", "assistant", "user"])]
        turns = history_module.complete_turns(rows)
        self.assertEqual([[row["id"] for row in pair] for pair in turns], [[2, 3], [4, 5]])
        with patch.object(history_module, "_tokens", side_effect=len):
            self.assertEqual(history_module.recent_turns(turns, 5), turns[-1:])
            self.assertEqual(history_module.recent_turns(turns, 3), [])


class DesktopRoute(unittest.TestCase):
    def test_local_context_and_scope_through_chat_sse(self):
        from types import SimpleNamespace
        from fastapi import FastAPI, Request
        from fastapi.testclient import TestClient
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool
        from starlette.responses import JSONResponse
        from core.config import settings

        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        session = sessionmaker(bind=engine)
        with patch.object(settings, "database_url", "sqlite://"):
            from conversations import routes
            from database import db as dbmod
        dbmod.Base.metadata.create_all(engine, tables=[
            dbmod.User.__table__, dbmod.Conversation.__table__, dbmod.Message.__table__])
        with session.begin() as db:
            db.add_all([dbmod.User(id=i, username=f"synthetic-user{i}", name=f"synthetic{i}",
                                   password_hash="invalid", role="user", auth_source="school") for i in (1, 2)])

        class MockProvider:
            def __init__(self):
                self.inputs = []

            async def stream(self, question):
                self.inputs.append(question)
                yield "业务说明（测试）"

        provider = MockProvider()
        app = FastAPI()
        app.include_router(routes.router, prefix="/api")
        app.state.desktop_full = SimpleNamespace(synthetic=False, dashscope_live=provider,
                                                dashscope_direct_send=True, dashscope_probe=None)

        def local_db():
            with session() as db:
                yield db

        def fake_auth(request: Request):
            owner = int(request.headers.get("x-test-owner", "1"))
            request.state.sai_session_token = request.headers.get("x-test-login", "synthetic-login-alpha")
            with session() as db:
                return db.get(dbmod.User, owner)

        app.dependency_overrides[routes.get_db] = local_db
        app.dependency_overrides[routes._conversation_user] = fake_auth
        app.add_exception_handler(ApiError, lambda request, error:
                                  JSONResponse({"error": error.message}, status_code=error.status_code))

        def turn(client, cid, text, **kw):
            resp = client.post("/api/chat", json={"conversation_id": cid, "message": text,
                                                 "intentional_desktop_send": True}, **kw)
            self.assertEqual(resp.status_code, 200, resp.text)
            return resp.text

        from knowledge.regulations import desktop_turn
        policy = {"text": "测试政策答复", "regulation_cards": [], "regulations_status": "not_found"}
        with patch.object(dbmod, "SessionLocal", session), patch.object(settings, "regulations_snapshot_path", "test-only"), patch.object(
            routes, "ConversationLease"
        ), patch.object(desktop_turn, "answer_regulation_turn", return_value=policy) as lookup, TestClient(app) as client:
            cid = client.post("/api/conversations", json={"title": "业务验收"}).json()["id"]
            self.assertIn("不提供解题", turn(client, cid, "求这个方程的解"))
            self.assertIn("侧边栏", turn(client, cid, "查一下明天的课表"))
            self.assertIn("侧边栏", turn(client, cid, "那后天呢"))
            with session() as db:
                rows = db.query(dbmod.Message).filter_by(conversation_id=cid, role="assistant").order_by(dbmod.Message.id).all()
                self.assertEqual(rows[-1].answer_json["_campus_task_v1"]["status"], "not_executed")
                self.assertNotEqual(rows[-1].answer_json["_campus_task_v1"]["slots"]["start_date"],
                                    rows[-2].answer_json["_campus_task_v1"]["slots"]["start_date"])
            self.assertNotIn("_campus_task_v1", client.get(f"/api/conversations/{cid}/messages").text)
            self.assertEqual(client.get(f"/api/conversations/{cid}/messages", headers={"x-test-owner": "2"}).status_code, 404)
            self.assertIn("请说一下", turn(client, cid, "那今天呢", headers={"x-test-login": "synthetic-new-login"}))
            policy_question = "查大学英语课程替换及成绩认定办法"
            self.assertIn("regulation_cards", turn(client, cid, policy_question))
            lookup.assert_called_once_with(policy_question, with_attachment=False)
            self.assertIn("2023 年版", turn(client, cid, "那2023版呢"))
            lookup.assert_called_once()
            self.assertIn("不外发个人情况", turn(client, cid, "我的成绩够不够英语成绩认定条件"))
            self.assertIn("铃铛", turn(client, cid, "先不看政策，给我看教学平台通知"))
            self.assertIn("没有查询教务系统", turn(client, cid, "查明天的空教室"))
            self.assertIn("未外发", turn(client, cid, "怎么补办校园卡"))
            grant = "图书馆开放时间一般怎么确认"
            self.assertIn("图书馆官网", turn(client, cid, grant))
            self.assertEqual(provider.inputs, [])

            from agent.orchestration import campus_parameter_flow
            today = [date(2026, 12, 18)]
            clock = patch.object(campus_parameter_flow, "campus_today", side_effect=lambda: today[0])
            clock.start()
            self.addCleanup(clock.stop)
            course_calls, portal_calls = [], []
            def course(_request, verified_user, cid, args):
                course_calls.append((verified_user.id, cid, args))
                # Simulate the request finishing after midnight in Beijing.
                today[0] = date(2026, 12, 19)
                day = args["start_date"]
                return {"status": "success", "data": {"activities": [
                    {"courseName":"合成课程占位", "startTime":"09:00", "room":"合成教室", "dates":[day]}],
                    "date_range": {"start_date":day,"end_date":day},
                    "semester":{"startDate":"2025-01-01","endDate":"2030-01-01"}}}
            def alerts(_request, verified_user, sources):
                portal_calls.append((verified_user.id, sources))
                return {"todo":[{"title":"合成待办占位"}],"notification":[],"bulletin":[]}, {
                    "todo":"ok","notification":"failed","bulletin":"ok",
                }
            app.state.desktop_chat_course = course
            app.state.desktop_chat_alerts = alerts
            self.assertIn("合成课程占位", turn(client, cid, "查一下明天的课表"))
            self.assertIn("合成课程占位", turn(client, cid, "那后天呢"))
            with session() as db:
                rows = db.query(dbmod.Message).filter_by(conversation_id=cid, role="assistant").order_by(dbmod.Message.id).all()
                slots = rows[-2].answer_json["_campus_task_v1"]["slots"]
                self.assertEqual(slots["anchored_day"], "2026-12-18")
                for key in ("start_date", "end_date"):
                    self.assertEqual(slots.get(key), course_calls[0][2].get(key))
            self.assertTrue(all(x[0]==1 and x[1]==cid for x in course_calls))
            self.assertNotEqual(course_calls[0][2]["start_date"], course_calls[1][2]["start_date"])
            self.assertIn("合成待办占位", turn(client, cid, "查看我的教学代办"))
            self.assertIn("通知未能读取", turn(client, cid, "给我看教学平台通知"))
            # A request for 教学平台通知 is not permission to read a separate 公告 source.
            self.assertEqual(portal_calls, [(1, ("todo",)), (1, ("notification",))])
            turn(client,cid,"先查教学待办，再查明天的课表")
            self.assertIn("合成课程占位",turn(client,cid,"那后天呢"))
            self.assertEqual(portal_calls[-1],(1,("todo",)))
            self.assertEqual(provider.inputs, [])
            self.assertEqual(client.delete(f"/api/conversations/{cid}").status_code, 200)
            with session() as db:
                self.assertEqual(db.query(dbmod.Message).filter_by(conversation_id=cid).count(), 0)


class TeachingPortal(unittest.TestCase):
    def test_one_failed_source_does_not_hide_others(self):
        from types import SimpleNamespace
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from unittest.mock import Mock
        from application import campus_parity as parity

        portal = Mock()
        app = FastAPI()
        app.dependency_overrides[parity.require_auth] = lambda: SimpleNamespace(id=1)
        parity.register(app, portal, synthetic=False, school_token=lambda request,user: "test-token",
                        text=lambda value, limit: str(value or "")[:limit])
        with patch.object(parity.tronclass, "raw_notifications", side_effect=ApiError(502, "unavailable")), patch.object(
            parity.tronclass, "raw_todos", return_value=[{"id": 1}]
        ), patch.object(parity.tronclass, "todo_item", return_value={"id":"todo-1","title":"Independent task"}), patch.object(
            parity.tronclass, "raw_bulletins", return_value={"bulletins":[]}
        ), TestClient(app) as client:
            response=client.get("/api/portal/overview")
        self.assertEqual(response.status_code, 200, response.text)
        payload=response.json()
        self.assertEqual(payload["sources"], {"notification":"failed", "todo":"ok", "bulletin":"ok"})
        self.assertEqual([x["title"] for x in payload["todos"]], ["Independent task"])
        self.assertEqual(payload["notifications"], [])

    def test_invalid_shape_is_not_an_empty_collection(self):
        from unittest.mock import Mock
        from campus.portal import tronclass

        with patch.object(tronclass, "_client", return_value=Mock()), patch.object(
            tronclass, "_get_json", return_value={"unexpected": "shape"}
        ):
            with self.assertRaises(ApiError):
                tronclass.raw_todos("test-token", require_shape=True)
            with self.assertRaises(ApiError):
                tronclass.raw_bulletins("test-token", require_shape=True)
            with patch.object(tronclass, "user_id", return_value="1"), self.assertRaises(ApiError):
                tronclass.raw_notifications("test-token", require_shape=True)
        with patch.object(tronclass, "_client", return_value=Mock()), patch.object(
            tronclass, "_get_json", return_value={"todo_list":[]}
        ):
            self.assertEqual(tronclass.raw_todos("test-token", require_shape=True), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
