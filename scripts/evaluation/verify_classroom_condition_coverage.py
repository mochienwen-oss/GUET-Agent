"""Offline regression cases for guarded classroom condition coverage."""
from datetime import date
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from campus.classroom_parameters import local_classroom_decision, parse_classroom, prepare_classroom
from campus.parameter_contract import InvalidParameters, NeedsUser, ParameterProtocolError
from campus.tool import _normalize

TODAY = date(2026, 12, 17)


class ConditionCoverage(unittest.TestCase):
    def validated(self, question, previous=None):
        decision = local_classroom_decision(question, today=TODAY, previous=previous)
        self.assertEqual(decision.decision, "ready")
        candidate = parse_classroom(decision.model_dump_json())
        return prepare_classroom(candidate, question, today=TODAY, previous=previous)

    def test_units_and_ranges(self):
        for term, expected in (
            ("第3节", ["3"]), ("第3、5、8节", ["3", "5", "8"]),
            ("第3节和第5节", ["3", "5"]), ("第3到5节", ["3", "4", "5"]),
            ("第三节", ["3"]),
        ):
            with self.subTest(term=term):
                args, _ = self.validated(f"查明天{term}空教室")
                self.assertEqual(args["units"], expected)

    def test_room_types_and_weekdays(self):
        for kind in ("机房", "专业实验室"):
            args, _ = self.validated(f"查询明天的空教室，教室类型：{kind}")
            self.assertEqual(args["room_type"], kind)
        args, _ = self.validated("查询2026-12-21至2026-12-27的空教室，周一、周三")
        self.assertEqual((args["start_date"], args["end_date"], args["weekdays"]),
            ("2026-12-21", "2026-12-27", ["1", "3"]))

    def test_ambiguity_and_diagnostics(self):
        cases = ["查询空教室", "查询明天到的空教室",
                 "查明天或后天空教室", "查询明天第13节空教室",
                 "查询明天101教室", "查明天尧山校区的空教室",
                 "查明天带投影的空教室"]
        failures = []
        for question in cases:
            with self.subTest(question=question):
                candidate = local_classroom_decision(question, today=TODAY)
                with self.assertRaises(NeedsUser) as exc:
                    prepare_classroom(candidate, question, today=TODAY)
                failures.append(str(exc.exception))
        self.assertIn("校区", failures[-2])
        self.assertNotIn("校区", failures[-1])

    def test_inherited_legacy_period_and_explicit_date_replacement(self):
        args, clear = self.validated("不限楼栋", {"date":"2026-12-18", "period":"morning"})
        result = _normalize(args, {"date":"2026-12-18","period":"morning"}, clear)
        self.assertEqual((result["start_date"],result["units"]),("2026-12-18",["1","2","3","4"]))
        previous = {"start_date":"2026-12-21","end_date":"2026-12-27",
                    "weekdays":["1"], "building":"A教学楼", "units":["3"]}
        args, clear = self.validated("改成后天", previous)
        result = _normalize(args, previous, clear)
        self.assertEqual(result["start_date"], "2026-12-19")
        self.assertNotIn("end_date", result)
        self.assertNotIn("weekdays", result)
        self.assertEqual((result["building"],result["units"]),("A教学楼",["3"]))

    def test_provider_cannot_drop_or_replace_stated_filter(self):
        for question, field, replacement in (
            ("查明天第3节空教室", "units", None),
            ("查明天第3节空教室", "units", ["4"]),
            ("查明天的空教室，教室类型：机房", "room_type", None),
            ("查明天的空教室，教室类型：机房", "room_type", "电教室"),
            ("查询2026-12-21至2026-12-27的空教室，周一、周三", "weekdays", None),
        ):
            with self.subTest(question=question, replacement=replacement):
                proposal = local_classroom_decision(question,today=TODAY).model_dump(mode="json")
                self.assertEqual(proposal["decision"], "ready")
                proposal["query"][field] = replacement
                candidate = parse_classroom(json.dumps(proposal, ensure_ascii=False))
                with self.assertRaises((InvalidParameters, NeedsUser)):
                    prepare_classroom(candidate, question, today=TODAY)

    def test_parser_rejects_identity_and_nonfinite(self):
        for raw in ('{"decision":"ready","query":{"session_token":"fixture"}}',
                    '{"decision":"ready","query":{"seats": 1e999}}',
                    '{"decision":"ready","query":{"seats":1,"seats":2}}'):
            with self.subTest(raw=raw), self.assertRaises(InvalidParameters):
                parse_classroom(raw)
        with self.assertRaises(ParameterProtocolError):
            parse_classroom('{"decision":"ready","query":{"seats": 1e999}}')


if __name__ == "__main__":
    unittest.main(verbosity=2)
