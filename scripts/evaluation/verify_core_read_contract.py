"""Development checks: proposed reads -> actual tool arguments. No service, network or user data."""
import sys,unittest
from pathlib import Path
from datetime import date
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
from conversations.read_request import compile_request
DAY=date(2028,2,28)
TOOLS=("schedule","campus_alerts")

def wire(text,tool="schedule",*,values=None,kind="request"):
    args=dict(start_date="",end_date="",period=0,time_band="",refresh=False,sources=[],unread_only=False,view="list")
    args.update(values or {})
    return dict(choice="read",goals=[dict(id=1,span=text,kind=kind)],tasks=[dict(id=1,goal_id=1,tool=tool,span=text,arguments=args,depends_on=[],when="complete")])

class RequestContract(unittest.TestCase):
    def test_calendar_range(self):
        s="麻烦看看2月29日到3月1日这两天的安排"; args=dict(start_date="2028-02-29",end_date="2028-03-01")
        plan=compile_request(s,wire(s,values=args),DAY,TOOLS)
        self.assertEqual(plan.tasks[0].arguments.course.model_dump(exclude_none=True),dict(refresh=False,**args))
    def test_do_not_accept_extraneous_period_or_date(self):
        s="看看明天的课程"
        for args in [dict(start_date="2028-02-28"),dict(start_date="2028-02-29",period=7)]:
            self.assertIsNone(compile_request(s,wire(s,values=args),DAY,TOOLS))
    def test_excludes_and_corrects(self):
        old="不是周日";new="改为3月2日查课表";s=old+"，"+new
        w=wire(new,values={"start_date":"2028-03-02"})
        w["goals"]=[dict(id=1,span=old,kind="superseded"),dict(id=2,span=new,kind="request")]
        w["tasks"][0]["goal_id"]=2
        self.assertEqual(compile_request(s,w,DAY,TOOLS).tasks[0].arguments.course.start_date,"2028-03-02")
        w["tasks"][0]["goal_id"]=1
        self.assertIsNone(compile_request(s,w,DAY,TOOLS))
    def test_alert_preferences(self):
        s="看看还有几条未读通知";args={"sources":["notification"],"unread_only":True,"view":"count"}
        a=compile_request(s,wire(s,"campus_alerts",values=args),DAY,TOOLS).tasks[0].arguments
        self.assertEqual((a.sources,a.unread_only,a.view),(("notification",),True,"count"))
        self.assertIsNone(compile_request(s,wire(s,"campus_alerts",values={"sources":["notification"]}),DAY,TOOLS))
    def test_unknown_or_extra_task_is_not_permission(self):
        s="查询明天的课表，还有待办呢";w=wire("查询明天的课表",values={"start_date":"2028-02-29"})
        self.assertIsNone(compile_request(s,w,DAY,TOOLS))
        self.assertIsNone(compile_request("查询明天的课表",w,DAY,("campus_alerts",)))
    def test_require_verified_date_for_reference(self):
        s="和刚才同一天，看看第八节";w=wire(s,values={"start_date":"2028-03-03","period":8})
        self.assertIsNone(compile_request(s,w,DAY,TOOLS))
        self.assertEqual(compile_request(s,w,DAY,TOOLS,{"previous_tool":"schedule","start_date":"2028-03-03"}).tasks[0].arguments.period,8)
    def test_condition_polarity_and_order(self):
        first="如果明天有课";second="就看看通知";s=first+"，"+second
        w=wire(first,values={"start_date":"2028-02-29"})
        w["goals"].append(dict(id=2,span=second,kind="request"))
        w["tasks"].append({**wire(second,"campus_alerts",values={"sources":["notification"]})["tasks"][0],"id":2,"goal_id":2,"depends_on":[1],"when":"no_courses"})
        self.assertIsNone(compile_request(s,w,DAY,TOOLS))
        w["tasks"][1]["when"]="has_courses"
        self.assertEqual(compile_request(s,w,DAY,TOOLS).tasks[1].depends_on,(1,))
    def test_two_ranges_need_grounded_order(self):
        a="先看明天的课表";b="然后再看后天课程";w=wire(a,values={"start_date":"2028-02-29"})
        w["goals"].append(dict(id=2,span=b,kind="request"));w["tasks"].append({**wire(b,values={"start_date":"2028-03-01"})["tasks"][0],"id":2,"goal_id":2})
        self.assertIsNone(compile_request(a+"，"+b,w,DAY,TOOLS))
    def test_annotation_provenance(self):
        s="还是同一天，列下第九节的课";w=wire(s,values={"start_date":"2028-03-03","period":9})
        p=compile_request(s,w,DAY,TOOLS,{"previous_tool":"schedule","start_date":"2028-03-03"})
        self.assertEqual([(g.id,g.kind,g.span) for g in p.goals],[(1,"request",s)])
        self.assertEqual(dict(p.tasks[0].parameter_sources)["start_date"],"sealed_previous")
        self.assertEqual(dict(p.tasks[0].parameter_sources)["period"],"current")
    def test_invalid_leap_and_negation(self):
        s="2027年2月29日看课表"
        self.assertIsNone(compile_request(s,wire(s,values={"start_date":"2027-03-01"}),DAY,TOOLS))
        s="不要查我的课表"
        self.assertIsNone(compile_request(s,wire(s,values={}),DAY,TOOLS))
    def test_fast_plan_keeps_source_and_negative_without_executing_it(self):
        from conversations.business_plan import compile_reads
        p=compile_reads("别查通知，查明天的课表",None,DAY)
        self.assertEqual([g.kind for g in p.goals],["excluded","request"])
        self.assertEqual([(x.goal_id,x.tool) for x in p.tasks],[(2,"schedule")])
        self.assertEqual(dict(p.tasks[0].parameter_sources)["start_date"],"current")
    def test_strict_wire_requires_every_declared_field(self):
        from conversations.read_request import Proposal
        for obj in Proposal.model_json_schema()["$defs"].values():
            self.assertEqual(set(obj.get("properties",{})),set(obj.get("required",())),obj.get("title"))
    def test_local_merge_does_not_transfer_a_filter_to_another_source(self):
        from conversations.business_plan import compile_reads
        p=compile_reads("看通知和未读待办",None,DAY)
        self.assertEqual([(t.arguments.sources,t.arguments.unread_only) for t in p.tasks],
                         [(("notification",),False),(("todo",),True)])
if __name__=="__main__":unittest.main(verbosity=2)
