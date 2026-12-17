"""Offline classroom validation; no school sessions or model network."""
from datetime import date
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from campus.classroom_parameters import (CLASSROOM_JSON_SCHEMA, date_evidence,
    local_classroom_decision, normalize_classroom_query, parse_classroom, prepare_classroom)
from campus.parameter_contract import InvalidParameters, NeedsUser, ParameterProtocolError

TODAY = date(2026, 12, 17)


class Contract(unittest.TestCase):
    def setUp(self):
        q = dict.fromkeys(("start_date", "end_date", "weekdays", "units", "building", "room", "room_type", "seats"))
        q.update(start_date="2026-12-18", units=["1", "2", "3", "4"])
        self.body = {"decision":"ready","reason":None,"query":q,"clear":[]}

    def parse(self):
        return parse_classroom(json.dumps(self.body))

    def test_generated_contract_and_candidate(self):
        schema = CLASSROOM_JSON_SCHEMA["schema"]
        self.assertTrue(CLASSROOM_JSON_SCHEMA["strict"])
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(set(schema["properties"]["query"]["properties"]), set(self.body["query"]))
        got, clear = prepare_classroom(self.parse(), "明天上午的空教室", today=TODAY)
        self.assertEqual(got, {"start_date":"2026-12-18","units":["1","2","3","4"]})
        self.assertEqual(clear, [])

    def test_invalid_protocol(self):
        for raw in ('{"a":1,"a":2}', '{"a":{"x":1,"x":2}}', '{"a":NaN}', '[]', '{} trailing'):
            with self.subTest(raw=raw), self.assertRaises(ParameterProtocolError):
                parse_classroom(raw)

    def test_invalid_arguments(self):
        for key, value in (("seats", True), ("start_date", "2026-02-29"), ("units", [1]),
                           ("weekdays", ["8"]), ("units", ["1", "1"]), ("campus_id", 1)):
            original=self.body["query"].copy()
            self.body["query"][key]=value
            with self.subTest(key=key,value=value), self.assertRaises(InvalidParameters):
                self.parse()
            self.body["query"]=original

    def test_mismatch_or_missing_date(self):
        with self.assertRaises(NeedsUser):
            prepare_classroom(self.parse(), "后天上午的空教室", today=TODAY)
        result=local_classroom_decision("查一下上午的空教室", today=TODAY)
        self.assertEqual(result.reason,"missing_date")
        self.assertEqual(result.query.units,["1","2","3","4"])

    def test_followup_clears_only_when_explicit(self):
        previous={"start_date":"2026-12-18","building":"A教学楼","room":"123"}
        self.body["query"].update(start_date=None,units=None)
        self.body["clear"]=["building"]
        self.assertEqual(prepare_classroom(self.parse(),"不限楼栋",today=TODAY,previous=previous),
                         ({},["building"]))
        with self.assertRaises(InvalidParameters):
            prepare_classroom(self.parse(),"继续",today=TODAY,previous=previous)
        self.body["clear"]=[]
        self.body["query"]["room"]="555"
        with self.assertRaises(InvalidParameters):
            prepare_classroom(self.parse(),"室号 321",today=TODAY,previous=previous)

    def test_classroom_exact_relative_calendar(self):
        cases = (
            ("查明天第3节空教室", date(2026, 12, 31), {"start_date": "2027-01-01", "units": ["3"]}),
            ("查后天空教室", date(2026, 1, 30), {"start_date": "2026-02-01"}),
            ("查下周1、2、3、4、5的空教室", date(2026, 12, 27),
             {"start_date": "2026-12-28", "end_date": "2027-01-01", "weekdays": ["1", "2", "3", "4", "5"]}),
            ("查花江校区下周一、三、五空教室", date(2026, 12, 31),
             {"start_date": "2027-01-04", "end_date": "2027-01-08", "weekdays": ["1", "3", "5"]}),
            ("查下周一、二的第3节空教室", TODAY,
             {"start_date": "2026-12-21", "end_date": "2026-12-22", "weekdays": ["1", "2"], "units": ["3"]}),
            ("查询下星期１，７的第３节空教室", TODAY,
             {"start_date": "2026-12-21", "end_date": "2026-12-27", "weekdays": ["1", "7"], "units": ["3"]}),
            ("查下周3的空教室", TODAY, {"start_date": "2026-12-23"}),
            ("查下周一到下周五的空教室", TODAY,
             {"start_date": "2026-12-21", "end_date": "2026-12-25"}),
            ("查2027年1月2日至2027-01-04的空教室", TODAY,
             {"start_date": "2027-01-02", "end_date": "2027-01-04"}),
        )
        for text, today, expected in cases:
            with self.subTest(text=text, today=today):
                decision = local_classroom_decision(text, today=today)
                self.assertEqual(decision.decision, "ready", decision.reason)
                self.assertEqual(prepare_classroom(decision, text, today=today), (expected, []))

    def test_classroom_date_clarification_never_broadens(self):
        for text in (
            "查下周的空教室", "查下周8的空教室", "查下周一、九的空教室",
            "查下周一、、三的空教室", "查下周一、的空教室",
            "查下周星期二的空教室", "查下周一/三的空教室", "查下周一到五的空教室",
            "查下周一、3节空教室", "查下周1.3节空教室", "查下周一、三和明天的空教室",
            "查下周一、一的空教室", "查明天前后空教室",
        ):
            with self.subTest(text=text):
                result = local_classroom_decision(text, today=TODAY)
                self.assertEqual(result.reason, "ambiguous_date")
                with self.assertRaises(NeedsUser):
                    prepare_classroom(result, text, today=TODAY)
        result = local_classroom_decision("查第3节空教室", today=TODAY)
        self.assertEqual(result.reason, "missing_date")
        self.assertEqual(result.query.units, ["3"])

    def test_classroom_provider_must_preserve_exact_weekdays(self):
        text = "查下周一、三、五的空教室"
        candidate = local_classroom_decision(text, today=TODAY)
        candidate.query.weekdays = ["1", "2", "3", "4", "5"]
        with self.assertRaises(NeedsUser):
            prepare_classroom(candidate, text, today=TODAY)
        self.assertEqual(date_evidence("查下周一到下周五", today=TODAY),
                         (date(2026, 12, 21), date(2026, 12, 25)))

    def test_classroom_weekday_filter_reaches_original_school_request(self):
        from campus.tool import _query_classrooms
        from core.config import settings

        # SQLAlchemy initializes lazily; neither this fixture DSN nor school is dialed.
        with patch.object(settings, "database_url", "postgresql+psycopg://fixture:fixture@127.0.0.1:1/fixture"):
            from campus import classrooms

        text = "查询下周一、三、五的第3节空教室"
        decision = local_classroom_decision(text, today=TODAY)
        values, clear = prepare_classroom(decision, text, today=TODAY)
        query = normalize_classroom_query(decision)
        self.assertEqual({key: query[key] for key in values}, values)
        self.assertEqual(clear, [])
        runtime = SimpleNamespace(user_id="fixture-user", session_token="fixture-session")
        record = {"task_id": "fixture-task", "query": query}
        with patch.object(classrooms, "query_free_classrooms",
                   return_value={"date": query["start_date"], "units": ["3"], "summary": {}}) as school:
            with patch("campus.tool.campus_tasks.save_result", return_value={"result": {"saved_at": "fixture"}}):
                result = _query_classrooms(record, runtime)
        self.assertEqual(result["status"], "success")
        school.assert_called_once()
        body, token = school.call_args.args
        self.assertEqual((body.date, body.end_date, body.weekdays, body.units, body.campusId),
                         (date(2026, 12, 21), date(2026, 12, 25), [1, 3, 5], [3], 3))
        self.assertEqual(token, "fixture-session")

    def test_local_normalizer_uses_existing_bounds_and_ownership_scoped_patch(self):
        from campus.classroom_parameters import ClassroomDecision, ClassroomQuery

        too_long = ClassroomDecision(decision="ready", query=ClassroomQuery(
            start_date="2027-01-01", end_date="2027-02-02"))
        with self.assertRaises(NeedsUser):
            normalize_classroom_query(too_long)
        single = ClassroomDecision(decision="ready", query=ClassroomQuery(start_date="2027-01-02"))
        self.assertEqual(normalize_classroom_query(single, previous={
            "start_date": "2026-12-27", "end_date": "2026-12-31", "weekdays": ["6"], "units": ["3"],
        }), {"start_date": "2027-01-02", "units": ["3"], "campus_id": 3})

    def test_shared_date_evidence(self):
        self.assertEqual(date_evidence("查明天到后天",today=TODAY),(date(2026,12,18),date(2026,12,19)))
        self.assertEqual(date_evidence("查所有",today=TODAY),(None,None))
        for ambiguous in ("明天以后", "后天或今天", "下周末"):
            with self.subTest(ambiguous=ambiguous),self.assertRaises(NeedsUser):
                date_evidence(ambiguous,today=TODAY)


if __name__ == "__main__":
    unittest.main(verbosity=2)
