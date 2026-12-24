"""Developer-only check for the native tool adapter; synthetic login, no live services."""
import json
import unittest
from datetime import datetime,timedelta
from types import SimpleNamespace

import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from verify_desktop_business_entry import FullParity, db
from application import campus_real_local as impl
from unittest.mock import patch
from security.auth import COOKIE_NAME
from notifications.mail import BEIJING
from core.errors import ApiError

class NativeObservations(FullParity):
    def test_real_business_observations(self):
        c=self.client()
        headers=self.login(c)
        req=SimpleNamespace(app=self.app,state=SimpleNamespace(sai_session_token=c.cookies.get(COOKIE_NAME)))
        with db.SessionLocal() as session:
            user=session.query(db.User).filter(db.User.auth_source=='school').one()
            cb=self.app.state.desktop_native_tool
            today=datetime.now(BEIJING).date()
            monday=today-timedelta(days=today.weekday())
            q={'refresh':True,'semester_id':None,'start_date':str(monday),'end_date':str(monday)}
            course=cb(req,user,1,'get_course_table',q)
            self.assertEqual(course['status'],'success')
            self.assertEqual(course['data']['date_range'],{'start_date':str(monday),'end_date':str(monday)})
            self.assertEqual(course['data']['activities'][0]['dates'],[str(monday)])
            self.assertNotIn('synthetic@example.invalid',json.dumps(course,ensure_ascii=False))
            term=course['data']['semesters'][1]['id']
            explicit=cb(req,user,1,'get_course_table',{'semester_id':term,'refresh':True})
            self.assertEqual(explicit['data']['semester']['id'],term)
            rooms=cb(req,user,1,'free_classrooms',{'date':str(today),'units':[1,2],'seats':50})
            self.assertEqual(rooms['data']['units'],['1','2'])
            self.assertTrue(rooms['data']['summary']['buildings'][0]['rooms'])
            fixture=impl._synthetic_table
            upcoming=today+timedelta(days=2)
            def with_exam(term=None):
                table=fixture(term)
                table['activities'][0].update(isExam=True,examTime=f'{upcoming} 14:30')
                return table
            with patch.object(impl,'_synthetic_table',with_exam):
                exam=cb(req,user,1,'exams',{})
            self.assertEqual(exam['data']['scope'],'upcoming_marked')
            self.assertTrue(any((row.get('when') or '').startswith(f'{upcoming}T14:30') for row in exam['data']['items']),exam)
            err=cb(req,user,1,'read_notifications',{'limit':1})
            self.assertNotEqual(err['data']['sources']['notification'],'ok')
            c.post('/api/portal/mfa/start',json={},headers=headers)
            self.assertEqual(c.post('/api/portal/mfa/verify',json={'code':'271828'},headers=headers).status_code,200)
            rows=cb(req,user,1,'read_notifications',{'limit':1})
            self.assertEqual(rows['data']['sources']['notification'],'ok')
            self.assertEqual(len(rows['data']['notification']),1)
            self.assertIs(rows['data']['notification'][0]['unread'],True)
            self.assertNotIn('link',rows['data']['notification'][0])
            bulletin=cb(req,user,1,'read_bulletins',{'page':1,'page_size':7})
            self.assertEqual(bulletin['data']['page'],1)
            combined=cb(req,user,1,'read_campus_alerts',{})
            self.assertEqual(set(combined['data']['sources']),{'notification','todo','exam'})
            self.assertEqual(combined['data']['sources']['exam'],'ok')
            self.assertIn('exams',combined['data'])
            self.assertNotIn('recipient',cb(req,user,1,'email_preview',{'sources':['exam']})['data'])
            with self.assertRaises(ApiError):
                cb(req,SimpleNamespace(role='admin',auth_source='school'),1,'get_course_table',{})

class ClassroomIds(unittest.TestCase):
    def test_school_identifiers_are_verified_before_free_list(self):
        from campus import classrooms
        from core import redis_cache
        buildings=[{'id':31,'nameZh':'Building North'},{'id':32,'nameZh':'Building South'}]
        rooms=[{'id':81,'nameZh':'Room 101','code':'N101'},{'id':82,'nameZh':'Room 102','code':'N102'}]
        events=[]
        def school(_client,method,url,_token,**kwargs):
            events.append((method,url,kwargs))
            if url.endswith('/get-buildings'):return buildings
            if url.endswith('/get-rooms'):
                self.assertEqual(kwargs['params']['buildingId'],'31')
                return rooms
            if url==classrooms.FREE_LIST:return {'roomList':[]}
            raise AssertionError(url)
        today=datetime.now(BEIJING).date().isoformat()
        def invoke(**kwargs):
            events.clear()
            return classrooms.query_free_classrooms(classrooms.FreeClassroomRequest(date=today,**kwargs),'fixture-token')
        def assert_rejected(**kwargs):
            with self.assertRaises(ApiError) as error:invoke(**kwargs)
            self.assertEqual(error.exception.status_code,400)
            self.assertFalse(any(event[1]==classrooms.FREE_LIST for event in events),events)
        with patch.object(classrooms.school_auth,'session_cookies',return_value=[{'name':'unused','value':'fixture'}]), \
             patch.object(classrooms,'_school_json',side_effect=school), \
             patch.object(classrooms.httpx,'Client'), \
             patch.object(redis_cache,'cache_get',return_value=None), \
             patch.object(redis_cache,'cache_set'):
            assert_rejected(buildingId='999')
            assert_rejected(buildingId='31',roomId='999')
            assert_rejected(building='Building South',buildingId='31')
            assert_rejected(buildingId='31',room='Room 102',roomId='81')
            for args in (
                {'buildingId':'31','roomId':'81'},
                {'building':'Building North','room':'N101'},
                {'building':'Building North','buildingId':'31','room':'Room 101','roomId':'81'},
            ):
                result=invoke(**args)
                self.assertEqual(result['summary']['total'],0)
                self.assertEqual(len(events),3)
                payload=events[-1][2]['json']
                self.assertEqual((payload['buildingId'],payload['roomId']),('31','81'))
                self.assertIs(payload['hasDataPermission'],False)

if __name__=='__main__':
    suite=unittest.TestSuite([NativeObservations('test_real_business_observations'),
                              ClassroomIds('test_school_identifiers_are_verified_before_free_list')])
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
