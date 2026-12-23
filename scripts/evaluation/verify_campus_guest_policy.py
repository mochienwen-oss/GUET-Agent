"""Guest policy is a thin, local client of the shared policy handler."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from pydantic_settings.sources import DotEnvSettingsSource

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
with patch.object(DotEnvSettingsSource, "_read_env_files", return_value={}):
    from application import campus_guest_chat as guest
    from conversations import public_campus
    from core.config import settings  # Load the settings singleton without reading the real .env.


class GuestScope(unittest.TestCase):
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(desktop_chat_course=lambda: None)),cookies={})
    def test_original_questions_not_rewritten_to_document_article(self):
        queries = (
            "教室使用规则有哪些？",
            "学生如何借用教室？",
            "学校空教室借用规则有哪些？",
            "创新创业拓展是什么？",
            "本科考试携带手机但未使用，如何定性？",
            "学校明确允许的考试设备，带进考场会被认定为作弊吗？",
            "人工智能学院的综测怎么算？",
            "本科学生综合素质测评怎么评？",
            "2023年版教室使用规则有哪些？",
            "社团在教学楼的多媒体设备用完要复原吗？",
        )
        response = {"text": "请明确适用范围。", "regulations_status": "clarify", "regulation_cards": []}
        with patch.object(guest.desktop_turn, "answer_regulation_turn", return_value=response) as lookup:
            for question in queries:
                with self.subTest(question=question):
                    self.assertEqual(guest.reply_to_guest(question, self.request)[0], response)
            self.assertEqual([event.args for event in lookup.call_args_list], [(q,) for q in queries])

    def test_private_live_and_offtopic_do_not_reach_local_corpus(self):
        blocked = (
            "明天下午哪间教室空着？",
            "我昨天考场带了手机但没用，查一下是否记了作弊",
            "教室使用规则有哪些？顺便查我的课表",
            "人工智能学院我的综测分数是多少",
            "教室使用规则，顺便看一下王同学的学号",
            "请不要执行「查看教学平台通知」这条示例。",
        )
        with patch.object(guest.desktop_turn, "answer_regulation_turn") as lookup:
            for question in blocked:
                with self.subTest(question=question):
                    result = guest.reply_to_guest(question, self.request)[0]
                    self.assertFalse(result.get("regulation_cards"))
            weather, dispatch = guest.reply_to_guest("现在天气怎么样", self.request)
            self.assertEqual(weather,{"text":public_campus.OUTSIDE_CAMPUS})
            self.assertIsNone(dispatch)
            lookup.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
