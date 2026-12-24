"""Offline component regressions; all observations belong to synthetic fixtures."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from conversations.campus_read import local_business_read


class ReadResults(unittest.TestCase):
    def alerts(self, rows, *, sources=None, scope=("notification",), **opts):
        seen = []
        def adapter(requested):
            seen.append(requested)
            return rows, sources or {k: "ok" for k in scope}
        observed = {}
        text, status = local_business_read("campus_alerts", "", None, adapter,
                                          alert_sources=scope, observed=observed, **opts)
        self.assertEqual(seen, [scope])
        return text, status, observed

    def test_unread_is_filtered_before_display_limit(self):
        batch = [{"title": "read-%s"%i, "unread": False} for i in range(5)]
        batch += [{"title": "late-A", "unread": True}, {"title": "late-B", "unread": True}]
        text, status, observed = self.alerts({"notification": batch}, unread_only=True)
        self.assertEqual(status, "verified")
        self.assertIn("late-A", text)
        self.assertIn("late-B", text)
        self.assertNotIn("read-", text)
        fact = observed["sources"]["notification"]
        self.assertEqual((fact["fetched"], fact["matched"], fact["displayed"], fact["truncated"]),
                         (7, 2, 2, False))

    def test_count_is_scoped_and_does_not_echo_rows(self):
        raw = [{"title": "letter-A", "unread": True}, {"title": "letter-B", "unread": False}]
        text, status, obs = self.alerts({"notification": raw}, unread_only=True, view="count")
        self.assertEqual(status, "verified")
        self.assertIn("本批", text)
        self.assertIn("1 条", text)
        self.assertNotIn("letter-", text)
        self.assertEqual(obs["sources"]["notification"]["displayed"], 0)

    def test_display_limit_does_not_change_count(self):
        raw = [{"title": f"entry-{i}", "unread": True} for i in range(9)]
        text, status, obs = self.alerts({"notification": raw})
        fact = obs["sources"]["notification"]
        self.assertEqual((status,fact["matched"],fact["displayed"],fact["truncated"]), ("verified",9,5,True))
        self.assertIn("仅显示", text)
        self.assertNotIn("entry-5", text)

    def test_unknown_flag_and_inapplicable_sources_are_not_read(self):
        raw = {"notification": [{"title": "uncertain", "unread": None}], "todo": []}
        text, status, obs = self.alerts(raw, scope=("notification","todo"), unread_only=True)
        self.assertNotEqual(status, "verified")
        self.assertIn("无法判断", text)
        self.assertEqual(obs["sources"]["notification"]["unknown"], 1)
        self.assertIsNone(obs["sources"]["todo"]["matched"])
        self.assertNotIn("本次没有查到", text)
        self.assertNotIn("- uncertain", text)

    def test_failed_source_and_malformed_data_do_not_claim_absence(self):
        text, status, obs = self.alerts({"notification":[],"bulletin":None},
            sources={"notification":"ok","bulletin":"failed"}, scope=("notification","bulletin"))
        self.assertEqual(status, "partial")
        self.assertEqual(obs["sources"]["notification"]["matched"], 0)
        self.assertIsNone(obs["sources"]["bulletin"]["matched"])
        self.assertNotIn("没有查到公告", text)

    def test_missing_title_is_not_a_verified_notification(self):
        text,status,obs=self.alerts({"notification":[{"title":"", "unread":True}]})
        self.assertEqual(status,"partial")
        self.assertEqual(obs["sources"]["notification"]["unknown"],1)
        self.assertNotIn("没有查到",text)

    def test_source_denied_and_needs_login_have_different_facts(self):
        states={"notification":"denied","bulletin":"needs_login"}
        text,status,obs=self.alerts({},scope=tuple(states),sources=states)
        self.assertEqual(status,"needs_user")
        self.assertIn("权限",text)
        self.assertIn("登录",text)
        self.assertEqual(obs["sources"]["notification"]["status"],"denied")
        self.assertNotIn("0 条",text)

    def course(self, day, response_day, rows, term=True, warning=None):
        observed={}
        data={"date_range":{"start_date":response_day, "end_date":response_day}, "activities":rows}
        if term:
            data["semester"]={"id":4,"startDate":"2027-02-01","endDate":"2027-05-31"}
        if warning:
            data["warnings"]=[warning]
        text,status = local_business_read("schedule","",lambda args: {"status":"success","data":data},None,
                        arguments={"start_date":day,"end_date":day},observed=observed)
        return text,status,observed

    def test_wrong_response_range_is_not_empty_and_cannot_drive_a_followup(self):
        text,status,obs = self.course("2027-04-17","2027-04-18",[])
        self.assertEqual(status,"not_verified")
        self.assertNotIn("has_courses", obs)
        self.assertNotIn("没有课程安排", text)

    def test_unknown_term_and_warnings_cannot_drive_a_followup(self):
        for term,warning in ((False,None),(True,"未覆盖")):
            with self.subTest(term=term,warning=warning):
                text,status,obs = self.course("2027-04-17","2027-04-17",[],term,warning)
                self.assertEqual(status,"not_verified")
                self.assertNotIn("has_courses",obs)

    def test_out_of_range_rows_are_not_shown_or_used_as_presence(self):
        rows=[{"courseName":"not-today","dates":["2027-04-18"]}]
        text,status,obs=self.course("2027-04-17","2027-04-17",rows)
        self.assertNotIn("not-today",text)
        self.assertIsNot(obs.get("has_courses"),True)

    def test_verified_empty_and_present_have_different_condition_state(self):
        d = "2027-04-17"
        for rows,expected in (([],False),([{"courseName":"demo","dates":[d]}],True)):
            with self.subTest(rows=rows):
                _,status,obs=self.course(d,d,rows)
                self.assertEqual((status,obs.get("has_courses")),("verified",expected))

    def test_mapper_keeps_unknown_unread_for_chat_only(self):
        from campus.portal.tronclass import notification_item
        for value in ("false", 1, None, True, False):
            raw = {"id":10,"unread":value}
            self.assertIs(type(notification_item(raw)["unread"]),bool)
            out=notification_item(raw, keep_read_state=True)["unread"]
            self.assertIs(out, value if type(value) is bool else None)

class Organization(unittest.IsolatedAsyncioTestCase):
    async def test_actual_status_and_each_original_line_survive_model_layout(self):
        import json
        from types import SimpleNamespace
        import asyncio, httpx
        from llm.business_response import organize
        from llm.dashscope_connection import MODEL
        items=(("campus_alerts","通知：\n- 展示样例","verified"),
               ("schedule","课表查询未完成。","not_verified"))
        wire=[]
        def layout(request):
            body=json.loads(request.content)
            data=json.loads(body["messages"][-1]["content"])
            wire.append(data)
            args={"claims":[{"task":1,"goal_id":5,"style":"bullets","evidence_ids":["T1.L1","T1.L2"]}]}
            return httpx.Response(200,json={"model":MODEL,"choices":[{"finish_reason":"tool_calls",
                "message":{"role":"assistant","tool_calls":[{"type":"function","function":{
                    "name":"arrange_verified_answer","arguments":json.dumps(args)}}]}}]})
        provider=SimpleNamespace(_one_call=False,_sai_check=False,_slots=asyncio.Semaphore(1),
                              _key="synthetic",_observe=None,_transport=httpx.MockTransport(layout))
        text=await organize(provider, items, goal_ids=(5,8))
        self.assertEqual([(x["goal_id"],x["status"]) for x in wire[0]],[(5,"verified"),(8,"not_verified")])
        for item in items:
            for line in item[1].splitlines():
                self.assertIn(line,text)


if __name__ == "__main__":
    unittest.main()
