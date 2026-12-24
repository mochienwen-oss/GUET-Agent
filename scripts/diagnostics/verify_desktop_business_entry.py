"""Campus parity at full desktop ASGI boundary; CAS & school data are synthetic, SMTP is captured."""
import os, re, sys, tempfile, unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'scripts'/'runtime')]
from core import platform_boot
from fastapi.testclient import TestClient
from pydantic_settings import BaseSettings
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

ORIGIN='https://127.0.0.1:18443'
saved=BaseSettings.__init__
def local(self,*a,**kw):
    if self.__class__.__module__=='core.config':
        kw.update(_env_file=None,database_url='sqlite://',redis_url='',allowed_origins=[ORIGIN],
                  qq_smtp_sender='',qq_smtp_auth_code='')
    return saved(self,*a,**kw)
with patch.object(BaseSettings,'__init__',local),patch('sqlalchemy.create_engine',
    lambda url,**kw:create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)):
    from database import db
    from application import campus_real_local as impl, campus_mail_preview
from application.desktop_full import LocalDesktop
from notifications import mail
from notifications.models import EmailNotificationDailyCheck,EmailNotificationEvent,EmailNotificationPreference,EmailNotificationDelivery
from security.rate_limit import _local

class FullParity(unittest.TestCase):
    def client(self,*,mail_live=False):
        s=ExitStack();self.addCleanup(s.close)
        path=Path(s.enter_context(tempfile.TemporaryDirectory(prefix='guet-campus-tools-test-')))
        opts=LocalDesktop(ORIGIN,path,True)
        if mail_live:
            original=campus_mail_preview.register
            def reg(*args,**kw):return original(*args,**{**kw,'synthetic':False})
            s.enter_context(patch.object(campus_mail_preview,'register',reg))
            self.out=[]
            s.enter_context(patch.object(mail,'configured',return_value=True))
            s.enter_context(patch.object(mail,'send',side_effect=lambda address,subject,body,**kw:self.out.append((address,subject,body))))
        app=impl.create_app(ORIGIN,synthetic=True,full_profile=opts)
        c=s.enter_context(TestClient(app,base_url=ORIGIN,client=('127.0.0.1',42000)))
        if mail_live:
            db.Base.metadata.create_all(db.engine,tables=[m.__table__ for m in (EmailNotificationDailyCheck,
              EmailNotificationEvent,EmailNotificationPreference,EmailNotificationDelivery)])
        self.app=app
        _local.clear()
        return c

    def login(self,c):
        u={'username':'fixture-student'};p='/api/auth/school/'
        challenge=c.post(p+'challenge',json=u).json()['challenge_id']
        r=c.post(p+'login',json={**u,'challenge_id':challenge,'password':'fixture-password'})
        self.assertEqual(r.status_code,200,r.text)
        return {'x-csrf-token':r.json()['csrf_token']}
    def test_room_source_exams_portal_mfa_and_realtime(self):
        c=self.client(); prefix='/api/portal/'
        self.assertEqual(c.get('/api/campus/exams').status_code,401)
        h=self.login(c)
        x=c.get('/api/campus/exams');self.assertEqual(x.status_code,200,x.text)
        self.assertEqual(x.json()['scope'],'upcoming_marked')
        self.assertIn('合成课程',x.text)
        self.assertEqual(c.get(prefix+'status').status_code,428)
        self.assertTrue(c.post(prefix+'mfa/start',json={},headers=h).json()['required'])
        self.assertEqual(c.post(prefix+'mfa/verify',json={'code':'271828'},headers=h).status_code,200)
        self.assertTrue(c.get(prefix+'status').json()['session_ready'])
        self.assertEqual(c.post(prefix+'overview/refresh',json={},headers=h).status_code,200)
        self.assertEqual(c.get(prefix+'bulletins?page=1&page_size=7').json()['page'],1)
        self.assertEqual(c.get(prefix+'notifications?limit=1').status_code,200)
        self.assertEqual(c.get(prefix+'notifications?private=1').status_code,400)
        stream=c.get(prefix+'stream');self.assertEqual(stream.status_code,200,stream.text)
        self.assertIn('text/event-stream',stream.headers['content-type']);self.assertIn('"resync"',stream.text)
        self.assertEqual(c.post('/api/auth/logout',json={},headers=h).status_code,200)
        self.assertEqual(c.get(prefix+'stream').status_code,401)

    def test_real_mail_adapter_only_uses_reviewed_draft_and_capture(self):
        c=self.client(mail_live=True);h=self.login(c);p='/api/profile/email-notifications'
        self.assertEqual(c.get(p).json()['availability'],'ready')
        addr='student@example.invalid'
        sent=c.post(p+'/verification',json={'email':addr},headers=h);self.assertEqual(sent.status_code,200,sent.text)
        self.assertEqual(len(self.out),1)
        code=re.search(r'(?<!\d)\d{6}(?!\d)',self.out[0][2])[0]
        self.assertEqual(c.post(p+'/verify',json={'code':code},headers=h).json()['verified_email'],addr)
        c.get('/api/campus/exams')
        draft=c.post(p+'/preview',json={'sources':['exam']},headers=h).json()
        self.assertTrue(draft['delivery_available'],draft)
        self.assertFalse(draft['simulation'])
        self.assertEqual(len(self.out),1)
        payload={'sources':['exam'],'previewId':draft['previewId']}
        self.assertEqual(c.post(p+'/send',json={**payload,'sources':['todo']},headers=h).status_code,409)
        self.assertEqual(c.post(p+'/send',json=payload).status_code,403)
        self.assertEqual(len(self.out),1)
        result=c.post(p+'/send',json=payload,headers=h)
        self.assertEqual(result.status_code,202,result.text);self.assertEqual(result.json()['status'],'sent')
        self.assertEqual(self.out[1],(addr,draft['subject'],draft['body']))
        self.assertEqual(c.post(p+'/send',json=payload,headers=h).status_code,409)
        self.assertEqual(len(self.out),2);self.assertEqual(c.get(p+'/deliveries').json()[0]['status'],'sent')

    def test_undeliverable_or_uncertain_mail_not_resent(self):
        c=self.client(mail_live=True);h=self.login(c);p='/api/profile/email-notifications'
        from sqlalchemy import select
        # Create the same verified address state as the separate verification-flow test.
        with db.SessionLocal() as session:
            who=session.scalars(select(db.User).where(db.User.username=='fixture-student')).first()
            if who is None:who=session.scalars(select(db.User).where(db.User.auth_source=='school')).one()
            session.add(EmailNotificationPreference(user_id=who.id,verified_email='student@example.invalid'));session.commit()
        c.get('/api/campus/exams')
        draft=c.post(p+'/preview',json={'sources':['exam']},headers=h).json()
        self.assertTrue(draft['delivery_available'])
        with patch.object(mail,'send',side_effect=mail.MailFailure('unknown')) as wire:
            args={'sources':['exam'],'previewId':draft['previewId']}
            send=c.post(p+'/send',json=args,headers=h);self.assertEqual(send.json()['status'],'unknown',send.text)
            self.assertEqual(c.post(p+'/send',json=args,headers=h).status_code,409);self.assertEqual(wire.call_count,1)
        draft=c.post(p+'/preview',json={'sources':['exam']},headers=h).json()
        with db.SessionLocal() as session:
            owner=session.query(EmailNotificationPreference).one();owner.verified_email='updated@example.invalid';session.commit()
        with patch.object(mail,'send') as wire:
            args={'sources':['exam'],'previewId':draft['previewId']}
            send=c.post(p+'/send',json=args,headers=h);self.assertEqual(send.status_code,409,send.text);wire.assert_not_called()

    def test_smtp_explicit_enable_no_real_credentials(self):
        from campus_full_local import desktop_smtp
        env={'QQ_SMTP_SENDER':'student@example.invalid','QQ_SMTP_AUTH_CODE':'fake-password'}
        self.assertEqual(desktop_smtp(env,permitted=True),{})
        env['GUET_CAMPUS_SMTP_ENABLED']='1'
        self.assertEqual(desktop_smtp(env,permitted=False),{})
        self.assertEqual(desktop_smtp(env,permitted=True),env)
        with self.assertRaises(ValueError):desktop_smtp({'GUET_CAMPUS_SMTP_ENABLED':'1'},permitted=True)

if __name__=='__main__':unittest.main(verbosity=2)
