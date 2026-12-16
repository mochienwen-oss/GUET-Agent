"""Offline classroom validation; no school sessions or model network."""
from datetime import date
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from campus.classroom_parameters import (CLASSROOM_JSON_SCHEMA, date_evidence,
    local_classroom_decision, parse_classroom, prepare_classroom)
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

    def test_shared_date_evidence(self):
        self.assertEqual(date_evidence("查明天到后天",today=TODAY),(date(2026,12,18),date(2026,12,19)))
        self.assertEqual(date_evidence("查所有",today=TODAY),(None,None))
        for ambiguous in ("明天以后", "后天或今天", "下周末"):
            with self.subTest(ambiguous=ambiguous),self.assertRaises(NeedsUser):
                date_evidence(ambiguous,today=TODAY)


if __name__ == "__main__":
    unittest.main(verbosity=2)
