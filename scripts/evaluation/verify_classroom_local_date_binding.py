"""Offline boundary checks; never connect to teacher, a provider, or a database."""
from datetime import date
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from core import platform_boot  # noqa: F401
from core.errors import ApiError
from agent.orchestration.campus_parameter_flow import classroom_step
from campus import classroom_dialog as pending, classroom_parameters as parameters
from campus.classroom_dialog import ClassroomTurn


class LocalClassroomGate(unittest.TestCase):
    def test_admitted_turn_uses_one_frozen_calendar_day_and_runs_once(self):
        # A Beijing midnight after admission must not reinterpret the already admitted turn.
        turn = ClassroomTurn("\u67e5\u660e\u5929\u7b2c3\u8282\u7684\u7a7a\u6559\u5ba4", date(2026, 12, 31),
                             recheck_school=Mock())
        execute = Mock(return_value={"status": "success"})
        with patch.object(parameters, "_classroom_date_window", wraps=parameters._classroom_date_window) as resolve:
            with patch("agent.orchestration.campus_parameter_flow.campus_today", side_effect=AssertionError("refreshed date")):
                self.assertTrue(classroom_step(turn, execute)[2])
        resolve.assert_called_once()
        self.assertEqual(resolve.call_args.args[1], date(2026, 12, 31))
        execute.assert_called_once_with("start_campus_service", {"service":"empty_classroom",
                                          "query":{"start_date":"2027-01-01","units":["3"]}})
        self.assertEqual(turn.recheck_school.call_count, 2)

    def test_common_request_shapes_resolve_after_classification(self):
        from campus.classroom_intent import classify_classroom_intent
        phrases = (
            "\u660e\u5929\u6709\u7a7a\u7684\u6559\u5ba4\u5417",
            "\u660e\u5929\u4e0b\u5348\u6709\u7a7a\u6559\u5ba4\u5417",
            "\u67e5\u8be2\u540e\u5929\u6559\u5ba4\u7c7b\u578b\u4e3a\u673a\u623f\u7684\u7a7a\u6559\u5ba4",
            "\u8bf7\u5e2e\u6211\u67e5\u770b\u660e\u5929\u7684\u7a7a\u6559\u5ba4",
        )
        for text in phrases:
            with self.subTest(text=text):
                self.assertEqual(classify_classroom_intent(text), "query")
                self.assertEqual(parameters.local_classroom_decision(text, today=date(2026, 12, 31)).decision, "ready")

    def test_revocation_after_resolution_prevents_tool(self):
        execute = Mock(side_effect=AssertionError("school called with obsolete session"))
        recheck_school = Mock(side_effect=[None, ApiError(401, "fixture revoked")])
        turn = ClassroomTurn("\u67e5\u660e\u5929\u7b2c3\u8282\u7684\u7a7a\u6559\u5ba4", date(2026, 12, 31),
                             recheck_school=recheck_school)
        _, outcome, attempted = classroom_step(turn, execute)
        self.assertFalse(attempted)
        self.assertEqual(outcome["error"]["code"], "school_session_required")
        execute.assert_not_called()
        recheck_school.assert_called()

    def test_no_date_without_bound_route_or_revoked_session(self):
        with patch.object(parameters, "_classroom_date_window", side_effect=AssertionError("unbound resolver")):
            tool = Mock()
            self.assertFalse(classroom_step(None, tool)[2])
            turn = ClassroomTurn("\u67e5\u7a7a\u6559\u5ba4", date(2026,12,31),
                                 recheck_school=Mock(side_effect=ApiError(401, "fixture revoked")))
            self.assertFalse(classroom_step(turn, tool)[2])
        tool.assert_not_called()

    def test_pending_is_one_immediate_owned_reply_and_expires(self):
        with pending._lock:
            pending._pending.clear()
        with patch.object(pending, "monotonic", return_value=0):
            pending.remember_pending("fixture-token-a", 1, 17, 74, {"units":["3"]})
            self.assertIsNone(pending.take_pending("fixture-token-b", 1, 17, 74))
            self.assertIsNone(pending.take_pending("fixture-token-a", 2, 17, 74))
            self.assertIsNone(pending.take_pending("fixture-token-a", 1, 18, 74))
            self.assertEqual(pending.take_pending("fixture-token-a", 1, 17, 74), '{"units":["3"]}')
            self.assertIsNone(pending.take_pending("fixture-token-a", 1, 17, 74))
            pending.remember_pending("fixture-token-a", 1, 17, 90, {})
            self.assertIsNone(pending.take_pending("fixture-token-a", 1, 17, 89))
            self.assertIsNone(pending.take_pending("fixture-token-a", 1, 17, 90))
            pending.remember_pending("fixture-token-a", 1, 17, 120, {})
        with patch.object(pending, "monotonic", return_value=601):
            self.assertIsNone(pending.take_pending("fixture-token-a", 1, 17, 120))

    def test_exact_teacher_wire_without_transport(self):
        from core.config import settings
        with patch.object(settings, "database_url", "postgresql+psycopg://fixture:fixture@127.0.0.1:1/fixture"):
            from campus import classrooms
        stub_client = Mock()
        stub_context = Mock()
        stub_context.__enter__ = Mock(return_value=stub_client)
        stub_context.__exit__ = Mock(return_value=False)
        request = classrooms.FreeClassroomRequest(date=date(2026,12,21),end_date=date(2026,12,25),
                                                  weekdays=[1,3,5],units=[3],campusId=3)
        with patch.object(classrooms, "_school_json", return_value={"roomList":[]}) as school:
            with patch.object(classrooms.httpx, "Client", return_value=stub_context):
                with patch.object(classrooms.school_auth,"session_cookies",return_value=[{
                     "name":"fixture-local","value":"synthetic","domain":"bkjwtest.guet.edu.cn"}]):
                    with patch("core.redis_cache.cache_get",return_value=None), patch("core.redis_cache.cache_set"):
                        result=classrooms.query_free_classrooms(request,"fixture-token")
        school.assert_called_once()
        self.assertEqual(school.call_args.args[1:3],("POST",classrooms.FREE_LIST))
        wire=school.call_args.kwargs["json"]
        self.assertEqual(wire["campusId"], 3)
        self.assertEqual(wire["dateTimeSegmentCmd"],{"startDateTime":"2026-12-21","endDateTime":"2026-12-25",
                         "startTime":"","endTime":"","weekdays":["1","3","5"],"units":[3]})
        self.assertEqual(result["summary"]["total"],0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
