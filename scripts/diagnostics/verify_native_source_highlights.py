"""Display-only source highlights: no changed text, identity, answer or order."""
import os
import unittest
import sys
from pathlib import Path
from unittest.mock import patch
os.environ["DATABASE_URL"]="sqlite:///:memory:"
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))

def card(body, section="a", highlights=()):
    return {"title":"合成校务办法","heading_path":["合成校务办法","条款"],"doc_id":"fixture","version_id":"v1",
            "section_id":section,"rank_group":"primary","text":body,"highlights":list(highlights)}

class SourceHighlights(unittest.TestCase):
    def render(self,q,a,cards,verified=lambda c: True):
        from conversations.answer_stream import source_highlights
        with patch("knowledge.regulations.dashscope_sai.verified_source",side_effect=verified):
            result=source_highlights(q,a,cards)
        self.assertEqual([{k:v for k,v in c.items() if k!="highlights"} for c in result],
                         [{k:v for k,v in c.items() if k!="highlights"} for c in cards])
        for c in result:
            last=0
            self.assertLessEqual(len(c["highlights"]),12)
            for s in c["highlights"]:
                self.assertGreaterEqual(s["start"],last)
                self.assertLessEqual(len(s["text"]),160)
                self.assertEqual(c["text"][s["start"]:s["end"]],s["text"])
                last=s["end"]
        return result
    def test_semantic_paraphrase_and_original_condition(self):
        source="\U0001f331教学说明。\n对考核成绩存在异议的学生，须在成绩公布后十四日内提交书面复核申请。实验报告由任课教师归档。"
        unrelated=card("食堂供应早餐，餐具回收处设在入口右侧。","other")
        out=self.render("考试分数不满意，多久能复查？","成绩刚公布的话，14天以内可以书面申请复核。",[card(source),unrelated])
        self.assertEqual(out[0]["highlights"][0]["text"],"对考核成绩存在异议的学生，须在成绩公布后十四日内提交书面复核申请。")
        self.assertEqual(out[0]["highlights"][0]["start"],source.index("对考核"))
        self.assertEqual(out[1]["highlights"],[])
    def test_formula_and_multi_sentence(self):
        s="登记说明。\n| 项目 | 费用 |\n| --- | --- |\n| 校园材料费 | 总额=数量×0.625 |\n需提交纸质登记证明。退回原件之后方可结束办理。"
        q="校园材料的费用怎么折算？办理完还需做什么？"
        a="数量乘以0.625。例如数量为40，总额25。要交纸质登记证明，办理结束前退回原件。"
        marked=self.render(q,a,[card(s)])[0]["highlights"]
        self.assertTrue(any("数量×0.625" in h["text"] for h in marked),marked)
        self.assertTrue(any("纸质登记证明" in h["text"] for h in marked),marked)
        self.assertTrue(any("退回原件之后" in h["text"] for h in marked),marked)
    def test_repeated_unicode_with_real_offsets_and_invalid_span(self):
        body="\U0001f4d8校园说明。\n提交原件后才能领证。提交原件后才能领证。\n登记有效期为七日。"
        forged={"start":1,"end":2,"text":"\U0001f4d8"}
        result=self.render("怎么领证？","提交原件后方可领取证件。",[card(body,highlights=[forged])])[0]["highlights"]
        self.assertEqual(len([s for s in result if "提交原件" in s["text"]]),1,result)
        self.assertEqual(result[0]["start"],body.index("提交原件"))
        self.assertNotIn(forged,result)
    def test_verified_conflict_offsets_preserved_and_fake_source_not_marked(self):
        body="材料办结时间为七日。"
        exact={"start":body.index("七日"),"end":body.index("七日")+2,"text":"七日"}
        original=card(body,highlights=[exact])
        fake=card("材料办结时间为八日。",section="forged",highlights=[exact])
        out=self.render("材料办结时间？","材料办结时间尚有待核实。",[original,fake],verified=lambda c:c["section_id"]!="forged")
        self.assertIn(exact,out[0]["highlights"])
        self.assertEqual(out[1]["highlights"],[])
        self.assertEqual(original["highlights"],[exact])
    def test_no_evidence_or_shared_banal_word_does_not_force_mark(self):
        source=card("学生可以在校内登记餐券。")
        self.assertEqual(self.render("学生如何参加竞赛？","学生需要报名。",[source])[0]["highlights"],[])
        self.assertEqual(self.render("你好","你好",[]),[])

    def test_same_document_background_must_not_repeat_answer_fact(self):
        action=card("借用实验设备须先由导师签字确认。","action")
        fee=card("实验设备押金为300元，验收归还之后按原支付渠道退回。","fee")
        background=card("实验设备借用登记工作由实验中心负责，导师签字档案由学院保存。","background")
        background["rank_group"]="related"
        q="借用实验设备怎么办？需要交多少押金？"
        answer="借用实验设备须由导师签字，押金为300元，验收归还后按原支付渠道退回。"
        result=self.render(q,answer,[action,fee,background])
        self.assertEqual([v["section_id"] for v in result if v["highlights"]],["action","fee"])

    def test_date_and_actual_deadline_not_same_day_background(self):
        rule=card("申报截止日期为12月10日，逾期不予受理。","deadline")
        background=card("12月10日之后集中核对申报材料，审核结果将另行公布。","notice")
        q="申报截止和逾期还能不能补？"
        answer="申报截止为12月10日，逾期不受理。"
        result=self.render(q,answer,[rule,background])
        self.assertTrue(result[0]["highlights"])
        self.assertEqual(result[1]["highlights"],[])

    def test_question_only_topic_does_not_justify_highlight(self):
        topic=card("实验室借用预约时间和场地费用由管理部门统计。")
        q="实验室借用预约时间和场地费用到底是多少？"
        answer="目前无法确认具体金额或时间。"
        self.assertEqual(self.render(q,answer,[topic])[0]["highlights"],[])

    def test_distinct_facts_in_one_answer_sentence_and_related_rank(self):
        x=card("材料申请须经导师签字确认。","permission")
        y=card("受理后的七日内领取办结凭证。","time")
        y["rank_group"]="related"
        b=card("申请材料中的导师签字档案由管理人员归档，办结凭证存档三年。","archive")
        b["rank_group"]="related"
        answer="材料申请要导师签字确认，受理后七日内领取办结凭证。"
        result=self.render("申请需要哪些条件？何时可以领凭证？",answer,[x,y,b])
        self.assertEqual([v["section_id"] for v in result if v["highlights"]],["permission","time"])

if __name__=="__main__":unittest.main(verbosity=2)
