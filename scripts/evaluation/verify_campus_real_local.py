"""Verify both desktop preview modes over real loopback HTTPS; never call official GUET."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
from time import sleep

import httpx

ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def preview(synthetic):
    flags = ['--synthetic-test'] if synthetic else []
    process = subprocess.Popen([sys.executable, '-I', '-B', str(ROOT / 'scripts/runtime/campus_real_local.py'),
                                '--parent-pid', str(os.getpid()), '--minutes', '1', *flags],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        item = json.loads(process.stdout.readline())
        mode = 'synthetic-school' if synthetic else 'real-school'
        assert item['kind'] == 'ready' and item['mode'] == mode
        assert item['origin'].startswith('https://127.0.0.1:')
        ca = Path(item['ca_cert'])
        assert ca.parent.name.startswith('guet-campus-real-')
        with httpx.Client(base_url=item['origin'], verify=ssl.create_default_context(cafile=str(ca)),
                          trust_env=False, timeout=10) as client:
            health = client.get('/api/health')
            assert health.status_code == 200
            assert health.json() == {'status': 'ok', 'service': 'guet-campus-mfa-086-preview', 'mode': mode,
                                     'rag': False, 'school_auth': True, 'schedule': True}
            yield client, ca
    finally:
        # Stop only this test-owned server, never any user preview.
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=8)


def guest(client):
    for path in ('/api/auth/me', '/api/campus/course-table', '/api/portal/overview',
                 '/api/profile/email-notifications', '/api/campus/capabilities'):
        assert client.get(path).status_code == 401
    assert client.post('/api/campus/course-table/sync', json={}).status_code == 401
    assert client.post('/api/portal/mfa/start', json={}).status_code == 401
    assert client.post('/api/campus/chat', json={'text':'synthetic guest'}).status_code == 401
    assert client.post('/api/campus/free-classroom', json={'date':'2026-05-01'}).status_code == 404
    assert client.post('/api/profile/email-notifications/verification', json={'email': 'fixture@example.invalid'}).status_code == 401
    for path in ('/api/auth/school/resume', '/api/knowledge/search', '/api/chat', '/api/portal/overview/refresh',
                 '/api/portal/notifications/read'):
        assert client.post(path, json={}).status_code == 404


def synthetic():
    with preview(True) as (client, ca):
        guest(client)
        raw = ssl.create_default_context()
        with httpx.Client(base_url=str(client.base_url), verify=raw, trust_env=False) as not_trusted:
            try:
                not_trusted.get('/api/health')
            except httpx.ConnectError:
                pass
            else:
                raise AssertionError('untrusted CA succeeded')
        user = {'username': 'fixture-student'}
        path = '/api/auth/school/'
        begin = client.post(path + 'challenge', json=user)
        prior = {'challenge_id': begin.json()['challenge_id'], **user}
        assert client.post(path + 'login', json={**prior, 'password': 'synthetic-wrong'}).status_code == 401
        assert client.post(path + 'login', json={**prior, 'password': 'fixture-password'}).status_code == 401
        token = client.post(path + 'challenge', json=user).json()['challenge_id']
        signed = client.post(path + 'login', json={**user, 'challenge_id': token, 'password': 'fixture-password'})
        assert signed.status_code == 200 and 'secure' in signed.headers['set-cookie'].lower()
        csrf = {'X-CSRF-Token': signed.json()['csrf_token']}
        parity(client, csrf)
        route = '/api/campus/course-table'
        assert client.get(route).json() == {'table': None}
        assert client.post(route + '/sync', json={}).status_code == 403
        synced = client.post(route + '/sync', json={}, headers=csrf)
        assert synced.status_code == 200
        table = synced.json()['table']
        assert set(table) == {'semester', 'syncedAt', 'termStartDate', 'termEndDate', 'semesterId',
                              'semesters', 'activities', 'units', 'warnings', 'unplaced', 'courseRemarks'}
        assert table['termStartDate'] < table['termEndDate'] and table['semesterId'] == 1
        assert table['activities'][0]['weekday'] == 1
        assert table['activities'][0]['courseName'] == '合成课程'
        activity = table['activities'][0]
        assert activity['teachers'] == ['合成教师']  # Discard contact, number and duplicate fixture entries.
        assert activity['credits'] == 2.5 and activity['building'] == '合成教学楼'
        assert activity['courseType'] == '合成课程类型' and activity['campus'] == '合成校区'
        assert activity['roomDescribe'] == '合成教室说明'
        assert table['units'][0] == {'indexNo': 1, 'nameZh': '第一节', 'startTime': '08:00', 'endTime': '08:45'}
        assert table['units'][2]['startTime'] == table['units'][2]['endTime'] == ''
        assert table['courseRemarks'] == [{'courseName': '合成课程', 'remark': '合成校园考试时间待确认'}]
        assert client.get(route).json() == {'table': table}
        assert client.post(route + '/sync', json={'semesterId': 999}, headers=csrf).status_code == 400
        assert client.post(route + '/sync', json={'semesterId': 2}, headers=csrf).json()['table']['semesterId'] == 2
        empty = client.post('/api/profile/email-notifications/preview', json={'sources':['exam']}, headers=csrf).json()
        assert empty['source_status'] == {'exam': 'ok'} and not empty['delivery_available']
        assert empty['reason'] == 'email_no_content'
        assert client.post(route + '/sync', json={}, headers=csrf).json()['table']['semesterId'] == 1
        exams = client.post('/api/profile/email-notifications/preview', json={'sources':['exam']}, headers=csrf).json()
        assert exams['source_status'] == {'exam': 'ok'} and '合成课程' in exams['body'] and '合成作业待办' not in exams['body']
        assert client.post('/api/auth/logout', json={}, headers=csrf).status_code == 200
        guest(client)
        alternate = {'username': 'fixture-captcha'}
        challenge = client.post(path + 'challenge', json=alternate).json()['challenge_id']
        assert client.post(path + 'login', json={**alternate, 'challenge_id': challenge,
                           'password': 'fixture-password', 'captcha': '3141'}).status_code == 200
        assert client.get('/api/profile/email-notifications/deliveries').json() == []
        assert client.get('/api/profile/email-notifications').json()['send_time'] == '20:00'
        assert client.get('/api/portal/overview').json() == {'error': 'portal_mfa_required'}
        assert {p.name for p in ca.parent.iterdir()} == {'ca.pem', 'server.pem', 'server-key.pem'}


def synthetic_mfa():
    with preview(True) as (client, _ca):
        path = '/api/auth/school/'
        account = {'username': 'fixture-mfa'}

        def begin():
            primary = {**account, 'challenge_id': client.post(path + 'challenge', json=account).json()['challenge_id']}
            assert client.post(path + 'continue', json={**primary, 'code': '271828'}).status_code == 410
            second = client.post(path + 'login', json={**primary, 'password': 'fixture-password', 'captcha': '3141'})
            result = second.json()
            assert second.status_code == 200 and 'set-cookie' not in second.headers
            assert result['reauth_required'] and result['expires_in'] == 120
            return {**account, 'challenge_id': result['challenge_id']}

        abandoned = begin()
        assert client.post(path + 'cancel', json=abandoned).json() == {'ok': True}
        assert client.post(path + 'reauth-code', json=abandoned).status_code == 410
        assert client.post(path + 'continue', json={**abandoned, 'code': '271828'}).status_code == 410
        challenge = begin()
        assert client.post(path + 'reauth-code', json={**challenge, 'username': 'fixture-captcha'}).status_code == 410
        assert client.post(path + 'continue', json={**challenge, 'username':'fixture-captcha', 'code':'271828'}).status_code == 410
        assert client.post(path + 'continue', json={**challenge, 'password':'unexpected', 'code':'271828'}).status_code == 422
        assert client.post(path + 'reauth-code', json=challenge).json() == {'ok': True}
        bad = client.post(path + 'continue', json={**challenge, 'code':'000000'})
        assert bad.status_code == 422 and bad.json() == {'error':'invalid_code'}
        assert client.get('/api/auth/me').status_code == 401
        good = client.post(path + 'continue', json={**challenge, 'code':'271828'})
        assert good.status_code == 200 and 'secure' in good.headers['set-cookie'].lower()
        assert client.get('/api/auth/me').status_code == 200
        assert client.post(path + 'continue', json={**challenge, 'code':'271828'}).status_code == 410
        assert client.post('/api/auth/logout', json={}, headers={'X-CSRF-Token':good.json()['csrf_token']}).status_code == 200
        guest(client)


def parity(client, csrf):
    assert client.get('/api/campus/capabilities').json() == {
        'portal': True, 'classrooms': True, 'timetable': True, 'grades': False, 'emailDelivery': 'simulation'}
    portal = '/api/portal'
    first = client.get(portal + '/overview')
    assert first.status_code == 428 and first.json() == {'error': 'portal_mfa_required'}
    assert client.get('/api/auth/me').status_code == 200
    assert client.post(portal + '/mfa/start', json={}).status_code == 403
    assert client.post(portal + '/mfa/start', json={}, headers=csrf).json()['required'] is True
    assert client.post(portal + '/mfa/start', json={}, headers=csrf).status_code == 429
    wrong = client.post(portal + '/mfa/verify', json={'code': '111111'}, headers=csrf)
    assert wrong.status_code == 428, (wrong.status_code, wrong.json())
    assert client.post(portal + '/mfa/verify', json={'code': '271828'}, headers=csrf).status_code == 428
    assert client.post(portal + '/mfa/start', json={}, headers=csrf).json()['required'] is True
    assert client.post(portal + '/mfa/verify', json={'code': '271828'}, headers=csrf).json() == {'ok': True}
    items = client.get(portal + '/overview').json()
    assert items['identity'] == {} and all(len(items[name]) == 1 for name in ('todos','bulletins','notifications')), items
    for name in ('todos','bulletins','notifications'):
        assert 'url' not in items[name][0] and len(client.get(portal + '/' + name).json()[name]) == 1
        assert items[name][0]['link'].startswith('https://courses.guet.edu.cn/')
    chat = '/api/campus/chat'
    assert client.post(chat, json={'text':'你好'}).status_code == 403
    greeting = client.post(chat, json={'text':'你好'}, headers=csrf).json()
    assert greeting['kind'] == 'message' and greeting['simulation'] is True and 'result' not in greeting
    turn = client.post(chat, json={'text':'查一下明天上午的空教室'}, headers=csrf).json()
    assert turn['tool'] == 'empty_classroom' and turn['kind'] == 'tool' and turn['simulation'] is True
    assert turn['result']['summary']['total'] == 1 and turn['result']['units'] == ['1','2','3','4']
    no_rooms = client.post(chat, json={'text':'合成验收：无结果'}, headers=csrf).json()
    assert no_rooms['result']['summary'] == {'total':0,'buildings':[]}
    denied = client.post(chat, json={'text':'合成验收：参数越界'}, headers=csrf)
    assert denied.status_code == 422 and denied.json()['error'] == 'invalid_classroom_tool_arguments'
    assert client.post(chat, json={'text':'你好','room':'fixture'}, headers=csrf).status_code == 422
    assert client.post('/api/campus/free-classroom', json={'date':'2026-05-01'}, headers=csrf).status_code == 404

    mail = '/api/profile/email-notifications'
    state = client.get(mail).json()
    assert state['mail_ready'] is False and state['availability'] == 'simulation'
    draft = {key: state[key] for key in ('enabled', 'mode', 'send_time', 'scheduled_sources', 'template')}
    assert client.put(mail, json={**draft, 'enabled': True}, headers=csrf).status_code == 503
    assert client.put(mail, json={**draft, 'send_time': '13:30'}, headers=csrf).json()['send_time'] == '13:30'
    body = {'sources': ['notification', 'todo']}
    before = client.post(mail + '/preview', json=body, headers=csrf).json()
    assert before['simulation'] is True and before['delivery_available'] is False and before['recipient'] is None
    assert client.post(mail + '/send', json={**body,'previewId':before['previewId']}, headers=csrf).status_code == 409
    assert client.post(mail + '/verification', json={'email':'unapproved@example.invalid'}, headers=csrf).status_code == 400
    pending = client.post(mail + '/verification', json={'email':'fixture@example.invalid'}, headers=csrf)
    assert pending.status_code == 200, (pending.status_code, pending.json())
    assert pending.json()['simulation'] is True
    assert client.post(mail + '/verify', json={'code':'000000'}, headers=csrf).status_code == 400
    assert client.post(mail + '/verify', json={'code':'135790'}, headers=csrf).json()['verified_email'] == 'fixture@example.invalid'
    assert client.post(mail + '/verify', json={'code':'135790'}, headers=csrf).status_code == 400
    preview = client.post(mail + '/preview', json=body, headers=csrf).json()
    assert preview['recipient'] == 'fixture@example.invalid' and preview['delivery_available'] is True
    assert '合成作业待办' in preview['body'] and '合成教学通知' in preview['body']
    assert '合成校园考试' not in preview['body'] and preview['source_status'] == {'todo':'ok', 'notification':'ok'}
    confirmation = {**body, 'previewId': preview['previewId']}
    receipt = client.post(mail + '/send', json=confirmation, headers=csrf)
    assert receipt.status_code == 202 and receipt.json()['status'] == 'simulated'
    assert receipt.json()['capture_sha256'] == sha256((preview['subject'] + '\n' + preview['body']).encode()).hexdigest()
    assert client.post(mail + '/send', json=confirmation, headers=csrf).status_code == 409
    history = client.get(mail + '/deliveries').json()[0]
    assert history['id'] == receipt.json()['id'] and history['phase'] == 'captured'


def main():
    with preview(False) as (client, _ca):
        guest(client)
    synthetic()
    synthetic_mfa()
    print('PASS real TLS health/guest denial; synthetic TLS auth with code-only CAS MFA/timetable/portal MFA/reads, model tool and email simulation/isolation')


if __name__ == '__main__':
    main()
