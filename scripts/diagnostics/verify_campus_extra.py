"""Offline, protocol-observable campus business features; no real account or mail provider."""
import os, sys, unittest
os.environ['DATABASE_URL']='postgresql+psycopg://fixture:fixture@127.0.0.1:1/no_db'
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'backend'))
from application.campus_extra import SPECS, perform, exam_view
from core.errors import ApiError

class CampusTools(unittest.TestCase):
    def go(self, tool, args=None, **handlers):
        handlers={'rooms': lambda q:None,'exams': lambda:[], 'settings':lambda:{}, 'preview':lambda s:{}, **handlers}
        return perform(tool, args or {}, synthetic=True, **handlers)

    def test_no_send_or_credentials_on_registry(self):
        self.assertEqual(set(SPECS),{'free_classrooms','exams','email_status','email_preview'})
        self.assertNotIn("send",self.go("send")[0])
        self.assertEqual(self.go("send")[1],'not_executed')

    def test_rooms_hit_and_filter(self):
        seen=[]
        def rooms(q):
            seen.append((q.date.isoformat(),q.building,q.units))
            return {'date':q.date.isoformat(),'units':['2'],'summary':{'total':1,'buildings':[{'name':'A','rooms':[{'name':'A101'}]}]}}
        txt,s,_=self.go('free_classrooms',{'start_date':'2027-03-01','building':'A','units':[2]},rooms=rooms)
        self.assertEqual(seen,[('2027-03-01','A',[2])]);self.assertEqual(s,'verified');self.assertIn('A101',txt)

    def test_reject_mismatched_or_unknown_data(self):
        self.assertEqual(self.go('free_classrooms',{'start_date':'2027-03-01'},rooms=lambda q:{'date':'2028-03-01','units':['1'],'summary':{'total':0,'buildings':[]}})[1],'not_verified')
        self.assertEqual(self.go('exams',exams=lambda:None)[1],'not_verified')
        self.assertEqual(self.go('free_classrooms',{'start_date':'invalid'})[1],'needs_user')
        self.assertEqual(self.go('exams',{'user_id':9})[1],'needs_user')

    def test_exam_scope_never_all_exams(self):
        self.assertEqual(exam_view([])['scope'],'upcoming_marked')
        txt,s,_=self.go('exams');self.assertIn('标注',txt);self.assertEqual(s,'verified')
        txt,s,_=self.go('exams',exams=lambda:[{'title':'物理实验','detail':'时间待教务确认'}]);self.assertIn('物理实验',txt);self.assertEqual(s,'verified')

    def test_no_mail_record_egress_or_send(self):
        txt,s,obs=self.go('email_status',settings=lambda:{'availability':'ready','enabled':False,'verified_email':'private@example.org','template':'compact'})
        self.assertEqual(s,'verified');self.assertNotIn('example.org',txt+str(obs))
        calls=[]
        def preview(src):
            calls.append(src);return {'delivery_available':True,'simulation':True,'source_status':{'todo':'ok'},'body':'secret','previewId':'not-for-model','recipient':'private@example.org'}
        txt,s,obs=self.go('email_preview',{'sources':['todo']},preview=preview)
        self.assertEqual(calls,[['todo']]);self.assertIn('未发送',txt)
        self.assertNotIn('secret',txt+str(obs));self.assertNotIn('not-for-model',txt+str(obs))
        self.assertNotEqual(s,'not_verified')
        self.assertEqual(self.go('email_preview',{'sources':['exam','exam']})[1],'needs_user')

if __name__=='__main__':unittest.main()
