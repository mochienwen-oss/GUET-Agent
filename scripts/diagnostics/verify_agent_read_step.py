"""Developer contract checks: typed single-step acts, synthetic local observations, no services."""
import sys
from datetime import date
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
from conversations.read_request import bind_step, ReadStep, KnownRead


TODAY=date(2028,2,28)
CAT=("schedule","campus_alerts")
def step(**extra):
    return ReadStep.model_validate(dict(action="select",goal_id=2,tool="schedule",
        subject="self",span="某个不同表述",args={"window":{"kind":"dates",
        "start":{"kind":"day_offset","offset":1}}})|extra,strict=True)
def bind(x,prev=None,available=CAT):
    return bind_step(x,today=TODAY,previous=prev or {},available=available)

class StepTests(unittest.TestCase):
    def test_calendar_is_computed_without_parsing_the_sentence(self):
        task=bind(step())
        self.assertEqual(task.arguments.course.start_date,"2028-02-29")
        self.assertEqual(task.goal_id,2)
        self.assertEqual(bind(step(span="换一种说法")).arguments,task.arguments)

    def test_named_services_and_ownership_are_not_model_authority(self):
        for kw,available in (({},()),({"subject":"other"},CAT),({"subject":"unknown"},CAT)):
            with self.subTest(kw=kw),self.assertRaises(ValueError):
                bind(step(**kw),available=available)

    def test_revise_requires_a_sealed_live_ref_and_only_replaces_given_fields(self):
        old=bind(step(args={"window":{"kind":"week","offset":1},"period":4}))
        prev={2:KnownRead(tool=old.tool,arguments=old.arguments,status="verified",has_courses=False)}
        new=bind(step(action="revise",ref_goal=2,args={"period":2}),prev)
        self.assertEqual(new.arguments.period,2)
        self.assertEqual(new.arguments.course.start_date,"2028-03-06")
        with self.assertRaises(ValueError):bind(step(action="revise",ref_goal=2),{})

    def test_no_courses_requires_verified_observation_not_failure(self):
        initial=bind(step(goal_id=1))
        nxt=step(tool="campus_alerts",args={"sources":["notification"],"view":"count","unread_only":True},
                 observation_goal=1,when="no_courses")
        for status,flag in (("not_verified",False),("verified",None),("verified",True)):
            with self.subTest(status=status,flag=flag),self.assertRaises(ValueError):
                bind(nxt,{1:KnownRead(tool=initial.tool,arguments=initial.arguments,status=status,has_courses=flag)})
        out=bind(nxt,{1:KnownRead(tool=initial.tool,arguments=initial.arguments,status="verified",has_courses=False)})
        self.assertEqual((out.arguments.view,out.arguments.unread_only),("count",True))

    def test_invalid_calendar_and_swapped_service_options_do_not_broaden(self):
        for kw in ({"args":{}},{"args":{"window":{"kind":"dates","start":{"kind":"iso","value":"2027-02-29"}}}},
                   {"args":{"window":{"kind":"semester"},"sources":["todo"]}},
                   {"tool":"campus_alerts","args":{"sources":["todo"],"window":{"kind":"semester"}}}):
            with self.subTest(args=kw),self.assertRaises(ValueError):bind(step(**kw))

    def test_terminal_step_never_reads(self):
        self.assertIsNone(bind(ReadStep(action="clarify",question="想查哪一周？")))
        with self.assertRaises(ValueError):bind(step(action="cancel", ref_goal=2))

    def test_completed_public_evidence_can_precede_a_personal_task(self):
        from conversations.business_plan import ReadArgs
        prior=KnownRead(tool="public_policy",status="verified",arguments=ReadArgs())
        self.assertEqual(bind(step(observation_goal=1), {1:prior}).tool,"schedule")
        empty=KnownRead(tool="public_policy",status="no_data",arguments=ReadArgs())
        with self.assertRaises(ValueError):bind(step(observation_goal=1), {1:empty})
        with self.assertRaises(ValueError):
            bind(step(when="has_courses",observation_goal=1),{1:prior})

    def test_typed_weekday_and_two_endpoint_window(self):
        q=step(args={"window":{"kind":"dates","start":{"kind":"weekday","offset":1,"weekday":5},
                "end":{"kind":"month_day","value":"03-13"}}})
        args=bind(q).arguments.course
        self.assertEqual((args.start_date,args.end_date),("2028-03-10","2028-03-13"))
        with self.assertRaises(ValueError):bind(step(args={"window":{"kind":"dates","start":
            {"kind":"iso","value":"2028-01-10"},"end":{"kind":"iso","value":"2028-04-10"}}}))

    def test_explicitly_clear_filter_without_widening_calendar(self):
        old=bind(step(args={"window":{"kind":"week","offset":0},"period":3,"refresh":True}))
        known={2:KnownRead(tool="schedule",status="verified",arguments=old.arguments)}
        new=bind(step(action="revise",ref_goal=2,args={"period":0}),known)
        self.assertIsNone(new.arguments.period)
        self.assertEqual(new.arguments.course.start_date,old.arguments.course.start_date)
        self.assertIs(new.arguments.course.refresh,False)

    def test_single_step_and_offline_runner_share_the_same_tool_observation(self):
        from conversations.business_plan import perform_read,run_reads,ReadPlan
        task=bind(step(tool="campus_alerts",args={"sources":["notification"],"view":"count","unread_only":True}))
        def alerts(keys):
            self.assertEqual(keys,("notification",))
            return {"notification":[{"title":"alpha","unread":True},{"title":"beta","unread":False}]},{"notification":"ok"}
        text,status,observed=perform_read(task,None,alerts)
        self.assertEqual(status,"verified")
        self.assertEqual(observed["sources"]["notification"]["matched"],1)
        self.assertEqual(run_reads(ReadPlan(tasks=(task,)),None,alerts),((task.tool,text,status),))
        self.assertEqual(perform_read(task,None,None)[1:],
                         ("not_executed",{}))

class ProjectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_provider_receives_public_topic_and_safe_observations_not_private_bodies(self):
        import asyncio,httpx,json
        from llm.dashscope_connection import MODEL
        from types import SimpleNamespace
        from conversations.read_request import infer_step
        captured=[]
        def respond(request):
            data=json.loads(request.content)
            self.assertEqual(data["tool_choice"]["function"]["name"],"choose_campus_step")
            self.assertEqual(len(data["tools"]),1)
            f=data["tools"][0]["function"]; self.assertIs(f["strict"],True)
            schema=f["parameters"]
            for obj in [schema,*schema["$defs"].values()]:
                if "properties" not in obj:continue
                self.assertEqual(set(obj["required"]),set(obj["properties"]))
                self.assertIs(obj["additionalProperties"],False)
            nullable=schema["$defs"]["StepArgs"]["properties"]["period"]["anyOf"]
            self.assertIn({"type":"null"},nullable)
            captured.append(json.loads(data["messages"][-1]["content"]))
            return httpx.Response(200,json={"model":MODEL,"choices":[{"finish_reason":"tool_calls","message":{
                "role":"assistant","tool_calls":[{"type":"function","function":{"name":"choose_campus_step",
                "arguments":json.dumps({"action":"finish"})}}]}}]})
        provider=SimpleNamespace(_one_call=False,_sai_check=False,_slots=asyncio.Semaphore(1),
            _key="synthetic",_observe=None,_transport=httpx.MockTransport(respond))
        state=[{"tool":"public_policy","goal_id":1,"status":"verified","topic":"图书续借规则"},
               {"tool":"campus_alerts","goal_id":2,"status":"verified","topic":"PRIVATE_TITLE_A",
                "raw_records":["PRIVATE_TITLE_B"],"sources":{"notification":{"status":"ok","matched":2,
                "title":"PRIVATE_TITLE_C"}}}]
        out=await infer_step(provider,"那还有吗",TODAY,("public_policy",),state)
        self.assertEqual(out.action,"finish")
        payload=captured[0];self.assertEqual(payload["state"][0]["topic"],"图书续借规则")
        self.assertEqual(payload["state"][1]["sources"]["notification"],{"matched":2,"status":"ok"})
        self.assertNotIn("PRIVATE_TITLE",repr(payload));self.assertEqual(list(payload["inventory"]),["public_policy"])

if __name__=="__main__":unittest.main()
