"""Offline verification of course selection; never accesses school or a model."""
import sys
from datetime import date
from pathlib import Path
from unittest import TestCase, main

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from campus.course_parameters import CourseSelectionV1, course_arguments, render_course_result
from campus.parameter_contract import NeedsUser
from pydantic import ValidationError


class Course(TestCase):
    today = date(2026, 12, 17)

    def test_scope(self):
        self.assertEqual(course_arguments("查看明天的课表", today=self.today),
                         {"refresh": False, "start_date": "2026-12-18"})
        self.assertEqual(course_arguments("查下周课表", today=self.today),
                         {"refresh": False, "start_date": "2026-12-21", "end_date": "2026-12-27"})
        self.assertEqual(course_arguments("查2026-12-18到2026-12-23的课表", today=self.today),
                         {"refresh": False, "start_date": "2026-12-18", "end_date": "2026-12-23"})
        self.assertEqual(course_arguments("课表", today=self.today), {"refresh": False})

    def test_refresh(self):
        self.assertEqual(course_arguments("请重新同步我的课表", today=self.today), {"refresh": True})
        self.assertEqual(course_arguments("不要同步我的课表", today=self.today), {"refresh": False})
        for bad in ("刷新是什么意思", "查课表并刷新缓存"):
            with self.assertRaises(NeedsUser):
                course_arguments(bad, today=self.today)

    def test_refuses_instead_of_widening(self):
        for bad in ("看周五课表", "看下学期课表", "明天到的课表", "课表2026-02-30",
                    "查课表 id 711", "查课表2026-12-18或2026-12-23", "本周到课表"):
            with self.subTest(bad=bad), self.assertRaises(NeedsUser):
                course_arguments(bad, today=self.today)
        for bad in ({"refresh": "true"}, {"start_date": 42}, {"semester_id": 1},
                    {"start_date": "2026-12-18", "end_date": "2027-06-01"}):
            with self.assertRaises(ValidationError):
                CourseSelectionV1.model_validate(bad)

    def test_presentation(self):
        data = {
            "semester": {"id": 1, "startDate": "2026-09-01", "endDate": "2027-01-31"},
            "date_range": {"start_date": "2026-12-18", "end_date": "2026-12-18"},
            "activities": [],
        }
        self.assertIn("没有课程", render_course_result({"status": "success", "data": data}))
        self.assertIn("不能据此断言无课", render_course_result({"status": "success",
                          "data": {**data, "scope_note": "未覆盖"}}))
        self.assertIn("重新登录", render_course_result({"status": "needs_user",
                          "error": {"code": "school_login_required"}}))
        rendered = render_course_result({"status": "success", "data": {**data,
                    "activities": [{"courseName": "数学", "room": "合成教室",
                                    "username": "private-identifier"}]}})
        self.assertIn("数学", rendered)
        self.assertNotIn("private-identifier", rendered)


if __name__ == "__main__":
    main()
