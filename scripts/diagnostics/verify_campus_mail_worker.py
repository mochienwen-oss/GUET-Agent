"""Development regression for opted-in automatic campus mail (never uses network)."""
import os,sys,tempfile
from pathlib import Path
from datetime import datetime,timedelta
from contextlib import ExitStack
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'backend'))
_tmp=tempfile.TemporaryDirectory()
os.environ['DATABASE_URL']='sqlite:///'+(Path(_tmp.name)/'mail-regression.db').as_posix()
from database.db import Base,engine,SessionLocal,User,Session
from notifications.models import EmailNotificationPreference as Preference,EmailNotificationDelivery as Delivery,EmailNotificationEvent as Event,EmailNotificationDailyCheck as DailyCheck
from notifications import service,mail,routes
from application import campus_mail_live


def test_opt_in_schedule_and_model():
    Base.metadata.create_all(engine,tables=[x.__table__ for x in (User,Session,Preference,Delivery,Event,DailyCheck)])
    clock=[datetime(2027,1,1,15,0)] # 23:00 Beijing
    captured=[]; reads=[]; model_calls=[]
    users={}; tokens={}
    with SessionLocal() as db:
        for kind in ('scheduled','model','default','cancelled'):
            row=User(username='fixture-'+kind,password_hash='unused',name=kind,auth_source='school');db.add(row);db.flush()
            user_id=row.id; users[kind]=user_id; tokens[kind]='fixture-token-'+kind
            db.add(Session(token=tokens[kind],user_id=user_id,created_at=clock[0]-timedelta(hours=1),expires_at=clock[0]+timedelta(days=5)))
            db.add(Preference(user_id=user_id,verified_email=kind+'@fixture.invalid'))
        db.commit()

    def fake_events(token,enabled_at,now,selected=None):
        reads.append(token)
        return {'notification':('ok',[dict(source='notification',source_id='new-note',title='Unselected fixture notice',when=mail.local_time(now+timedelta(minutes=1)).isoformat())]),
                'todo':('ok',[dict(source='todo',source_id='todo-1',title='Selected fixture deadline',due='2027-01-03T12:00:00+08:00')])}
    def fake_exams(user_id,token,now):return 'ok',[]
    def fake_prio(user_id,candidates):
        model_calls.append((user_id,candidates));return [{'name':'prioritize_campus_email','arguments':{'event_ids':[candidates[0]['id']]}}]
    def capture(recipient,subject,body,message_id=None):
        assert recipient.endswith('@fixture.invalid') and message_id
        captured.append((recipient,subject,body,message_id))
    def blocked(*args,**kwargs):raise AssertionError('Unexpected network attempt')
    def save(kind,enabled,mode='scheduled'):
        with SessionLocal() as db:user=db.get(User,users[kind]);db.expunge(user)
        return campus_mail_live.save(user,routes.EmailPreferences(enabled=enabled,mode=mode,send_time='00:00',template='compact',scheduled_sources={'todo':True,'notification':False,'exam':False}))
    def statuses():
        with SessionLocal() as db:return [(x.user_id,x.status,x.details['sources'],x.attempts) for x in db.query(Delivery).order_by(Delivery.user_id).all()]
    with ExitStack() as stack:
        for obj,name,value in [(mail,'configured',lambda:True),(mail,'utcnow',lambda:clock[0]),(routes,'utcnow',lambda:clock[0]),
                (mail,'send',capture),(service.campus,'read_portal_events',fake_events),(service.campus,'read_exams',fake_exams),
                (service,'session_cookies',lambda token:bool(token in tokens.values())),(service,'_model_call',fake_prio)]:
            stack.enter_context(patch.object(obj,name,value))
        stack.enter_context(patch('socket.create_connection',blocked));stack.enter_context(patch('socket.socket.connect',blocked));stack.enter_context(patch('smtplib.SMTP_SSL',blocked))
        with SessionLocal() as db:
            assert not routes.get_settings(db.get(User,users['default']),db)['enabled']
        for kind,mode in [('scheduled','scheduled'),('model','model'),('cancelled','scheduled')]:
            assert save(kind,True,mode)['enabled'] is True  # real desktop save -> persisted settings
        service.queue_due(clock[0]);service.deliver_once(clock[0]);assert not captured and not statuses()
        clock[0]=datetime(2027,1,1,15,10) # before scheduled digest; live collection triggers model mode immediately
        service.record_collection(users['model'],tokens['model'],clock[0],fake_events(tokens['model'],None,clock[0]))
        service.queue_due(clock[0]); rows=statuses()
        assert len(rows)==1 and rows[0][0]==users['model'] and rows[0][1]=='pending' and rows[0][2]==['todo']
        service._send_due(); assert len(captured)==1 and captured[0][0]=='model@fixture.invalid'
        clock[0]=datetime(2027,1,1,16,0) # next midnight in Beijing: actual daily collector
        service.check_once(clock[0]);assert set(reads)=={tokens[k] for k in ('scheduled','model','cancelled')},reads
        service.queue_due(clock[0]);rows=statuses()
        assert len(rows)==3 and all(x[2]==['todo'] for x in rows),rows
        assert [x[1] for x in rows if x[0]==users['model']]==['sent']
        assert all(x[1]=='pending' and x[3]==0 for x in rows if x[0] != users['model'])
        assert len(model_calls)==1 and model_calls[0][0]==users['model'] and all(x['source']=='todo' for x in model_calls[0][1])
        assert save('cancelled',False)['enabled'] is False # authorization removed after queue, before send
        service._send_due();service._send_due()
        assert sorted(x[0] for x in captured)==['model@fixture.invalid','scheduled@fixture.invalid'],captured
        assert all('Selected fixture deadline' in x[2] and 'Unselected fixture notice' not in x[2] for x in captured)
        assert len({x[3] for x in captured})==2
        rows=statuses();assert sorted(x[1] for x in rows)==['cancelled','sent','sent']
        assert [x for x in rows if x[0]==users['cancelled']][0][3]==0
        with SessionLocal() as db:
            assert db.query(DailyCheck).filter(DailyCheck.status=='done').count()==3
            assert db.query(Event).filter(Event.source=='notification',Event.active.is_(True),Event.delivery_id.is_(None)).count()>=3
            for kind in ('scheduled','model','default','cancelled'):
                user=db.get(User,users[kind]); logs=routes.list_deliveries(user,db)
                if kind=='default': assert logs==[]
                else: assert len(logs)==1 and logs[0]['status']==('cancelled' if kind=='cancelled' else 'sent')
    print('PASS: real preference save; quiet default; Beijing midnight daily collection; early model capture and midnight scheduled queue; selected-only events; revoke before send; two captures exactly once; sent/cancelled history; zero network')


if __name__=='__main__':
    try:test_opt_in_schedule_and_model()
    finally:engine.dispose();_tmp.cleanup()
