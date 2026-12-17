"""Regression cases for the classroom intent gate; no date parser imports."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from campus.classroom_intent import classify_classroom_intent as classify


class ClassroomIntentTests(unittest.TestCase):
    def test_queries(self):
        for text in (
            "\u6211\u60f3\u67e5\u660e\u5929\u7b2c3\u8282\u7684\u7a7a\u6559\u5ba4", "\u8bf7\u5e2e\u6211\u67e5\u770b\u660e\u5929\u7684\u7a7a\u6559\u5ba4",
            "\u67e5\u8be2\u540e\u5929\u6559\u5ba4\u7c7b\u578b\u4e3a\u673a\u623f\u7684\u7a7a\u6559\u5ba4", "\u660e\u5929\u6709\u7a7a\u7684\u6559\u5ba4\u5417",
            "查空教室", "查询空教室", "帮我找空教室", "麻烦帮我查一下花江校区明天第3节的空教室",
            "明天下午有空教室吗", "下周一、三、五空教室", "明天上午有没有空闲教室",
            "请问明天有哪些空教室", "查询明天的空教室，教室类型：机房",
            "查空教室明天下午", "明天空教室", "请帮我查2026-12-18第3节的空教室",
        ):
            with self.subTest(text=text):
                self.assertEqual(classify(text), "query")

    def test_unrelated_negated_or_quoted(self):
        for text in (
            "明天我要上课", "明天", "周五", "第3节", "改成后天", "明天帮我查课表",
            "空教室是什么意思", "空教室怎么查询", "不要查明天的空教室", "不用查空教室",
            "明天不要帮我找空教室", "我昨天查了空教室", "我已经查过空教室",
            "如果明天要查空教室怎么办", "假设明天有空教室", "翻译：查询明天的空教室",
            "改写帮我查明天空教室", "请用空教室造句", "举个例子：明天下午有空教室吗",
            "他说要查空教室", "“明天下午有空教室吗”", "print('查明天的空教室')",
            "我们明天就在空教室见面", "这是我昨天的空教室查询报告", "明天的事明天再说",
            "下周一上课", "周一、周三我有课", "把第二段改成后天发",
        ):
            with self.subTest(text=text):
                self.assertEqual(classify(text), "none")

    def test_only_owned_followups(self):
        for text in ("改成后天", "第3节", "明天下午", "周一、三、五", "不限楼栋", "取消教室限制"):
            with self.subTest(text=text):
                self.assertEqual(classify(text), "none")
                self.assertEqual(classify(text, has_owned_pending=True), "follow_up")
        for text in ("明天我要上课", "如果改成后天呢", "翻译第3节", "改成后天再给我发邮件"):
            self.assertEqual(classify(text, has_owned_pending=True), "none")

    def test_ambiguous(self):
        for text in ("空教室", "查靠窗能插电的空教室", "查询明天或后天的空教室"):
            self.assertEqual(classify(text), "clarify")


if __name__ == "__main__":
    unittest.main()
