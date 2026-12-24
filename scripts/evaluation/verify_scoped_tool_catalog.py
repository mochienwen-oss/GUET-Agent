"""Candidate contract checks with no real models, school accounts or external sends."""
import asyncio,json,sys,unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
from conversations.campus_agent import Outcome,drive,planning_allowed
from conversations.read_request import ReadStep

class ScopedTools(unittest.IsolatedAsyncioTestCase):
    def test_supplied_grade_is_not_an_egress_veto(self):
        self.assertTrue(planning_allowed("我的四级452分可以折算成多少？"))
        self.assertFalse(planning_allowed("我登录时输入的验证码：824165"))
    async def test_reference_to_someone_is_not_an_identity_or_a_grant(self):
        for q in ("舍友提醒我看一下自己的考试安排","我想了解同桌说的缓考政策","我室友的成绩能不能调出来","朋友的门禁卡遗失应该找谁办理"):
            self.assertTrue(planning_allowed(q),q)
        for q in ("同学说他的密码：S3crEt42","查这位的记录：第三方@example.edu","请查同桌 20260107293 的成绩"):
            self.assertFalse(planning_allowed(q),q)
        q="帮我拉取同桌的个人课表"
        provider=SimpleNamespace(campus_step=AsyncMock(return_value={"action":"select","span":q,"tool":"schedule","subject":"other","goal_id":1}))
        perform=AsyncMock()
        answer=await drive(q,provider=provider,today=date(2026,12,23),previous={},capabilities=("schedule",),perform=perform)
        self.assertTrue(answer["text"]);perform.assert_not_awaited()

    async def test_selected_schema_not_all_tools_and_failure_has_no_side_effect(self):
        from conversations.campus_tool_access import bind_selected
        from pydantic import BaseModel,ConfigDict
        class Find(BaseModel):
            model_config=ConfigDict(extra="forbid",strict=True)
            count:int
        provider=SimpleNamespace(campus_arguments=AsyncMock(side_effect=[None,Find(count=2)]))
        ctx={"question":"看看这部分内容","goal_id":1,"prior":{}}
        self.assertIsNone(await bind_selected(provider,"free_classrooms",Find,ctx))
        self.assertEqual((await bind_selected(provider,"free_classrooms",Find,ctx)).count,2)
        self.assertEqual([call.args[0] for call in provider.campus_arguments.call_args_list],["free_classrooms"]*2)
    async def test_normal_social_does_not_require_a_fake_business_or_a_rag_read(self):
        p=SimpleNamespace(campus_step=AsyncMock(return_value={"action":"chat","question":"不客气，祝你今天顺利。"}))
        run=AsyncMock()
        res=await drive("谢啦",provider=p,today=date(2026,12,23),previous={},capabilities=("public_policy",),perform=run)
        self.assertEqual(res["text"],"不客气，祝你今天顺利。");run.assert_not_awaited()
    async def test_unregistered_tool_cannot_execute_and_no_free_form_files(self):
        run=AsyncMock()
        p=SimpleNamespace(campus_step=AsyncMock(return_value={"action":"select","goal_id":1,"span":"查一下","tool":"anything","subject":"self"}))
        res=await drive("查一下",provider=p,today=date(2026,12,23),previous={},capabilities=("public_policy",),perform=run)
        self.assertTrue(res["text"]);run.assert_not_awaited()

if __name__=="__main__":unittest.main()
