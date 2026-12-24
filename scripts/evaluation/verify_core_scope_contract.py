"""Local service-vs-public-scope tests; never call remote models or school services."""
from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
from conversations import public_campus as pc,campus_router
from knowledge.regulations.regulation_intent import classify_regulation_intent as classify
def route(q):return pc.gate(q,campus_router.plan(q))
class Scope(unittest.TestCase):
    def test_rules_with_generic_owner(self):
        q="校内的成绩单要找谁盖章？"
        self.assertEqual(route(q).kind,"lookup")
    def test_two_independent_public_facets(self):
        q="开成绩证明要准备哪些材料？还有正式的成绩单交到哪里盖章？"
        self.assertEqual(classify(q).status,"policy")
    def test_known_person_not_public(self):
        for q in ("帮我查看王小红的分数是多少","查询别人的课表","查一下室友的课表，顺便看看他的成绩"):
            self.assertNotEqual(route(q).kind,"lookup")
    def test_independent_public_and_unbound_record(self):
        q="课程考核有什么要求？顺便帮我查同学的成绩"
        self.assertNotEqual(route(q).kind,"lookup")
if __name__=="__main__":unittest.main(verbosity=2)
