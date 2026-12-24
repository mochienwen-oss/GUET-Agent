"""Isolated candidate: production guest HTTP JSON/SSE and a mocked DashScope HTTP transport."""
from pathlib import Path
import json
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_campus_guest_chat import ORIGIN, HEAD, build, TestClient, guest, desktop_turn
from llm.dashscope_live import LiveModel
import httpx


class GuestAgentSeam(unittest.TestCase):
    question = "请查我的课表"

    def setUp(self):
        self.calls = []
        self.nonce = "ef" * 32
        self.cloud = {**HEAD, guest.CLOUD_HEADER: self.nonce}
        self.app = build()
        self.app.state.desktop_chat_course = Mock(side_effect=AssertionError("guests have no private reader"))
        self.app.state.desktop_chat_alerts = Mock(side_effect=AssertionError("guests have no private reader"))
        def transport(req):
            body = json.loads(req.content)
            self.calls.append(body)
            return self.respond(body)
        self.respond = lambda body: httpx.Response(503)
        self.model = LiveModel("synthetic-key", transport=httpx.MockTransport(transport))
        self.app.state.desktop_full = SimpleNamespace(guest_cloud_token=self.nonce, dashscope_live=self.model)
        self.client = TestClient(self.app, base_url=ORIGIN, client=("127.0.0.1", 22333))
        self.addCleanup(self.client.close)

    def submit(self, path, text, headers):
        r = self.client.post(path, headers=headers, json={"message": text})
        self.assertEqual(r.status_code, 200, r.text)
        if path == guest.PATH:
            return r.json()
        self.assertIn("data: [DONE]", r.text)
        return next(x["result"] for x in (json.loads(row[6:]) for row in r.text.splitlines()
                    if row.startswith("data: ") and row != "data: [DONE]") if "result" in x)

    def test_authorized_prompt_enters_semantic_chooser_on_both_http_routes(self):
        for tick, entry in enumerate((guest.PATH, guest.STREAM_PATH)):
            self.calls.clear()
            with patch.object(guest,"monotonic",return_value=10.0 + 3*tick):
                result = self.submit(entry, self.question, self.cloud)
            self.assertNotIn("regulation_cards", result)
            tools = [c["function"]["name"] for call in self.calls for c in call.get("tools", [])]
            self.assertTrue(tools, "a plain-text login explanation is not a semantic tool call")
            self.assertNotIn("synthetic-key", repr(self.calls))
            self.app.state.desktop_chat_course.assert_not_called()

    def chooser(self, *answers):
        queue = iter(answers)
        def mock_response(body):
            tool = body.get("tool_choice",{}).get("function",{}).get("name","")
            if tool != "choose_campus_step":
                return httpx.Response(503)
            action = next(queue)
            return httpx.Response(200,json={"model":body["model"],"choices":[{
                "finish_reason":"tool_calls","message":{"role":"assistant","tool_calls":[
                    {"type":"function","function":{"name":tool,"arguments":json.dumps(action)}}]}}]})
        self.respond = mock_response

    def test_http_observation_of_missing_login_is_not_a_private_empty_result(self):
        question = "请查看我的未读待办"
        self.chooser({"action":"select","goal_id":1,"span":question,"tool":"campus_alerts","subject":"self",
                      "args":{"sources":["todo"],"unread_only":True}}, {"action":"finish"})
        result=self.submit(guest.STREAM_PATH,question,self.cloud)
        self.assertIn("未登录",result["text"])
        self.assertEqual(len(self.calls),2)
        state=json.loads(self.calls[1]["messages"][-1]["content"])["state"]
        self.assertEqual(len(state),1)
        self.assertEqual(state[0]["tool"],"campus_alerts")
        self.assertEqual(state[0]["auth"],"login_required")
        self.assertNotEqual(state[0]["status"],"verified")
        self.assertNotIn("has_courses",state[0])
        self.app.state.desktop_chat_alerts.assert_not_called()

    def test_missing_egress_permission_and_known_sensitive_query_make_zero_provider_calls(self):
        for headers in (HEAD, {**HEAD, guest.CLOUD_HEADER:"00"*32}):
            result=self.submit(guest.PATH, self.question, headers)
            self.assertIn("未登录",result["text"])
        self.submit(guest.PATH,"我的学号是2026009988，请查我的课表",self.cloud)
        self.submit(guest.STREAM_PATH,"查我室友的成绩单",self.cloud)
        self.assertEqual(self.calls,[])
        self.app.state.desktop_chat_course.assert_not_called()

    def test_mixed_turn_publishes_only_selected_clause_and_keeps_other_tool_result(self):
        public,private="教室使用申请的条件是什么","请查看我的待办"
        question=f"{public}；{private}"
        self.chooser({"action":"select","goal_id":1,"span":public,"tool":"public_policy","subject":"public"},
                     {"action":"select","goal_id":2,"span":private,"tool":"campus_alerts","subject":"self","args":{"sources":["todo"]}},
                     {"action":"finish"})
        evidence={"text":"公开原文：场地使用需要事先申请。","regulations_status":"ok","regulation_cards":[
            {"doc_id":"sample-doc","version_id":"sample-version","section_id":"sample-section",
             "title":"场地使用","text":"场地使用需要事先申请。","heading_path":["场地使用"],"highlights":[]}]}
        with patch.object(desktop_turn,"answer_regulation_turn",return_value=evidence) as retrieval:
            result=self.submit(guest.PATH,question,self.cloud)
        self.assertIn("未登录",result["text"]);self.assertIn("场地使用",result["text"])
        self.assertEqual(result["regulation_cards"][0]["section_id"],"sample-section")
        self.assertEqual(retrieval.call_args.args,(public,))
        for call in self.calls:
            tool=call.get("tool_choice",{}).get("function",{}).get("name","")
            if tool!="choose_campus_step":self.assertNotIn(private,call["messages"][-1]["content"])
        self.app.state.desktop_chat_alerts.assert_not_called()

    def test_public_no_match_reaches_the_next_step_as_no_data_not_failure(self):
        q="申请转专业需要哪些条件？"
        self.chooser({"action":"select","goal_id":1,"span":q,"tool":"public_policy","subject":"public"},
                     {"action":"finish"})
        with patch.object(desktop_turn,"answer_regulation_turn",return_value={
                    "text":"没有找到相关规定。","regulations_status":"not_found","regulation_cards":[]}):
            result=self.submit(guest.PATH,q,self.cloud)
        choices=[json.loads(body["messages"][-1]["content"]) for body in self.calls
                 if body.get("tool_choice",{}).get("function",{}).get("name")=="choose_campus_step"]
        self.assertEqual(result["regulations_status"],"not_found")
        self.assertEqual([s["status"] for s in choices[-1]["state"]],["no_data"])

    def test_planning_rate_limit_counts_turns_and_leaks_nothing_on_rejection(self):
        self.chooser({"action":"finish"})
        with patch.object(guest,"monotonic",return_value=60.0):
            self.submit(guest.PATH,self.question,self.cloud)
            second=self.submit(guest.STREAM_PATH,self.question,self.cloud)
        self.assertEqual(len(self.calls),1)
        self.assertIn("稍后",second["text"])

if __name__ == "__main__":
    unittest.main(verbosity=2)
