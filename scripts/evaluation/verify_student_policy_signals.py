
"""Student worksheet signal families; separate deterministic held-out paraphrases."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from conversations import campus_router, public_campus
from knowledge.regulations import policy_values


def decide(question):
    return public_campus.gate(question, campus_router.plan(question))


class PublicPolicySignals(unittest.TestCase):
    def test_supplied_score_leaves_no_raw_value_in_lookup(self):
        for question, value in (
            ("我英语四级考了452，能认成大学英语多少分？", "452"),
            ("我六级刚好500，拿这个换英语课成绩算多少？", "500"),
            ("我托福拿了83，换成大英能有多少分？", "83"),
            ("CET 4 是 500，折算成大英拿几分？", "500"),
        ):
            with self.subTest(question=question):
                decision = decide(question)
                self.assertEqual(decision.kind, "lookup")
                self.assertEqual(str(decision.application.value), value)
                self.assertNotIn(value, decision.public_part)

    def test_rule_eligibility_and_not_found_admission_are_not_score_conversion(self):
        for question in (
            "专业限选课没过，平时分折算60、期末30，刚卡线能补考吗？",
            "我这学期想多修几门主修课，加起来36学分，能直接选吗？",
            "学校的住宿费减免标准是什么？",
            "我是第六学期，想一次修40学分，规定可以吗？",
            "校内教室借用手续在哪办",
            "帮我查英语成绩认定条件",
        ):
            with self.subTest(question=question):
                decision = decide(question)
                self.assertEqual(decision.kind, "lookup")
                self.assertIsNone(decision.application)

    def test_record_read_is_not_scalar_application(self):
        for question in (
            "核对王小明的成绩单",
            "查张明天的课表",
            "查一下张明天的课表",
            "查询李丽的课表",
            "帮我查下张明天的课表",
            "查一下明天的课表；另查李丽的课表",
            "给我查我室友明天的课表",
            "帮我确认平台现在把我四级452登记成了多少分",
            "帮我查实际认定结果，四级450折算是多少分？",
        ):
            with self.subTest(question=question):
                decision = decide(question)
                self.assertEqual(decision.kind, "out")
                self.assertIsNone(decision.application)

    def test_only_explicit_personal_read_and_never_modify(self):
        for question, kind, capability in (
            ("查我明天的课表。", "read", "schedule"),
            ("查一下明天的课表", "read", "schedule"),
            ("查询明天的课表", "read", "schedule"),
            ("查看明天的课表", "read", "schedule"),
            ("查查明天的课表", "read", "schedule"),
            ("帮我查下明天的课表", "read", "schedule"),
            ("看我后天的课表", "read", "schedule"),
            ("查我下周五的课表", "read", "schedule"),
            ("那查看通知和代办呢？", "read", "campus_alerts"),
            ("那么查一下教学代办和校园通知呢？", "read", "campus_alerts"),
            ("测试：“查我明天的课表”，不要真的查。", "stop", None),
            ("别查“看教学待办”这条示例", "stop", None),
            ("删除我的教学代办", "handled", None),
            ("今天哪间教室还有空", "live", None),
            ("帮我写这次作业", "out", None),
            ("四级452认成大英是多少？也帮我看下明天的课表。", "mixed", None),
            ("这个还能换吗？", "clarify", None),
            ("我的成绩够不够英语成绩认定条件", "clarify", None),
        ):
            with self.subTest(question=question):
                decision = decide(question)
                self.assertEqual((decision.kind, decision.capability), (kind, capability))


if __name__ == "__main__":
    unittest.main()
