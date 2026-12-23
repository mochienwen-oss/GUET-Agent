"""Presentation contract for retrieved, complete and substantive original sections."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from knowledge.regulations.desktop_turn import answer_regulation_turn, public_payload

TITLE = "大学英语课程替换及成绩认定办法"
COND = "（一）认定条件"
STANDARD = "（二）认定标准"
TABLE = "| 类别 | 成绩 A | 大学英语成绩 |\n| --- | --- | --- |\n| CET4 | 425≤A<567 | A×0.1764 |"
BODY = "大学英语四级考试成绩达到425分及以上，可申请大学英语课程成绩认定。"


def fixture():
    return [
        {"title": TITLE, "heading_path": [TITLE,"一、课程替换"], "text":"课程替换手续由外国语学院按已公布的方案办理。"},
        {"title": TITLE, "heading_path": [TITLE,"二、成绩认定", STANDARD], "text":"换算标准如下：\n"+TABLE},
        {"title":"其他学校制度","heading_path":["认定条件"],"text":"相关办法另行公布。"},
        {"title": TITLE, "heading_path": [TITLE,"二、成绩认定", COND], "text": BODY},
    ]


class Presentation(unittest.TestCase):
    def serve(self, question, result):
        with patch("knowledge.regulations.service.query_regulations", return_value=result) as search:
            # This suite's named 16-candidate selector is the retrospective contract,
            # not today's K8 cross-encoder. The latter is covered against the actual public index.
            reply=public_payload(answer_regulation_turn(question,related=False))
        search.assert_called_once_with(question,limit=16)
        return reply

    def test_exact_condition_selects_complete_subsection_only(self):
        result=self.serve("大学英语四级成绩认定有什么条件？",{"status":"ok","cards":fixture()})
        self.assertEqual([(c["heading_path"][-1],c["text"]) for c in result["regulation_cards"]],[(COND,BODY)])
        self.assertIn("425分",result["text"])

    def test_table_keeps_source_bytes_in_popup(self):
        result=self.serve("大学英语四级成绩怎样换算？",{"status":"ok","cards":fixture()})
        self.assertEqual([c["text"] for c in result["regulation_cards"]],["换算标准如下：\n"+TABLE])
        self.assertIn("A×0.1764",result["text"])

    def test_unsupported_source_does_not_become_an_answer_just_by_ranking_first(self):
        for res in ({"status":"ok","cards":fixture()},{"status":"not_found","cards":[]}):
            result=self.serve("图书馆的无人机如何办理托运保险？",res)
            self.assertEqual(result["regulations_status"],"not_found")
            self.assertEqual(result["regulation_cards"],[])


if __name__ == "__main__":
    unittest.main(verbosity=2)
