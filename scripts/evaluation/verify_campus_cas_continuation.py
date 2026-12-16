
"""Verify the original GUET CAS protocol adapter entirely through MockTransport."""
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch
from urllib.parse import parse_qs
import sys
import time

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'backend'))
from security import school_auth

USER = 'synthetic-student'
PASSWORD = 'fixture-primary-credential'
GOOD = '123654'
CAS = '/authserver'
PRIMARY = '<input id="pwdEncryptSalt" value="1234567890123456"><form><input value="userNameLogin"><input name="execution" value="synthetic-turn"></form>'


class TestDesktopCasContinuation(TestCase):
    def setUp(self):
        self.now, self.kind = 100, '3'
        self.complete = self.sent = False
        self.next_code_result = None
        self.typed = self.code_checks = self.sends = 0
        self.clients = []
        patches = ExitStack()
        self.addCleanup(patches.close)
        patches.enter_context(patch.object(school_auth, '_challenges', {}))
        patches.enter_context(patch.object(school_auth, 'time', SimpleNamespace(monotonic=lambda: self.now, time=time.time)))
        patches.enter_context(patch.object(school_auth, 'httpx', SimpleNamespace(Client=self.client)))
        # No durable school credentials or login state in this isolated harness.
        patches.enter_context(patch.object(school_auth.school_store, 'save', lambda *_: None))
        self.addCleanup(school_auth.clear_challenges)

    def client(self,*args,**kwargs):
        value = httpx.Client(*args, transport=httpx.MockTransport(self.upstream), **kwargs)
        self.clients.append(value)
        return value

    def upstream(self, req):
        from httpx import Response
        self.assertEqual(req.url.scheme, 'https')
        self.assertIn(req.url.host, ('cas.guet.edu.cn', 'bkjwtest.guet.edu.cn'))
        host, path, operation = req.url.host, req.url.path, req.method
        if host == 'bkjwtest.guet.edu.cn':
            self.assertTrue(self.complete)
            if path == '/student/home':
                return Response(200, headers={'set-cookie':'teststudent=fixture; Secure; HttpOnly; Path=/'})
            self.assertEqual(path, '/student/home/get-account-login-info')
            return Response(200, json={'accountAssoc':1})
        if (operation,path) == ('GET',CAS+'/login'):
            if self.complete:
                return Response(302, headers={'location':'https://bkjwtest.guet.edu.cn/student/home'})
            return Response(200,text=PRIMARY)
        if path == CAS+'/checkNeedCaptcha.htl':
            return Response(200,json={'isNeed':False})
        if path == CAS+'/reAuthCheck/reAuthLoginView.do' and operation == 'GET':
            return Response(200,text='<script>reAuthParams={"reAuthType":"'+self.kind+
                '","isMultifactor":"true","reAuthUserId":"fixture-signed-id","isSleepAccount":"0"}</script>',
                headers={'set-cookie':'mfa=synthetic-same-client; Secure; HttpOnly; Path=/'})
        self.assertEqual(operation, 'POST')
        fields = parse_qs(req.content.decode(),keep_blank_values=True)
        if path == CAS+'/login':
            self.typed += 1
            self.assertEqual(fields['username'], [USER])
            self.assertTrue(fields['password'][0] and fields['password'][0]!=PASSWORD)
            return Response(302,headers={'location':CAS+'/reAuthCheck/reAuthLoginView.do'})
        self.assertEqual(req.headers.get('Cookie'), 'mfa=synthetic-same-client')
        if path == CAS+'/dynamicCode/getDynamicCodeByReauth.do':
            self.sends += 1
            self.assertEqual(fields,{'userName':['fixture-signed-id'],'authCodeTypeName':['reAuthDynamicCodeType']})
            self.sent = True
            return Response(200,json={'res':'success'})
        self.assertEqual(path, CAS+'/reAuthCheck/reAuthSubmit.do')
        self.code_checks += 1
        self.assertEqual(fields['password'], [''])
        self.assertEqual(fields['service'], [school_auth.SERVICE])
        self.assertEqual(fields['skipTmpReAuth'], ['false'])
        self.assertEqual(fields['reAuthType'], [self.kind])
        secret, other = ('otpCode','dynamicCode') if self.kind=='10' else ('dynamicCode','otpCode')
        self.assertEqual(fields[other], [''])
        if self.next_code_result:
            return Response(200,json={'code':self.next_code_result})
        if fields[secret] != [GOOD] or (self.kind!='10' and not self.sent):
            return Response(200,json={'code':'reAuth_failed'})
        self.complete = True
        return Response(200,json={'code':'reAuth_success'})

    def stage(self):
        primary=school_auth.begin(USER)['challenge_id']
        with self.assertRaises(school_auth.ReauthChallengeExpired):
            school_auth.continue_reauth(primary,USER,GOOD)
        second=school_auth.finish(primary,USER,PASSWORD,'')
        self.assertNotEqual(second['challenge_id'],primary)
        self.assertNotIn(PASSWORD,repr(school_auth._challenges))
        self.assertEqual(self.sends,0)
        return second

    def test_same_school_cookie_correct_only_finalizes_and_wrong_keeps_original_deadline(self):
        cid=self.stage()['challenge_id']
        original=school_auth._challenges[cid]['expires']
        school_auth.send_reauth_code(cid,USER)
        self.now+=45
        with self.assertRaises(school_auth.ReauthCodeRejected):
            school_auth.continue_reauth(cid,USER,'000000')
        self.assertEqual(school_auth._challenges[cid]['expires'],original)
        self.assertEqual(len(self.clients),1)
        self.assertEqual(school_auth.continue_reauth(cid,USER,GOOD)[0],USER)
        self.assertEqual((self.typed,self.sends,self.code_checks),(1,1,2))
        self.assertTrue(self.clients[0].is_closed)
        with self.assertRaises(school_auth.ReauthChallengeExpired):
            school_auth.continue_reauth(cid,USER,GOOD)

    def test_cancel_and_cross_identity(self):
        cid=self.stage()['challenge_id']
        with self.assertRaises(school_auth.ReauthChallengeExpired):
            school_auth.continue_reauth(cid,'another-user',GOOD)
        school_auth.cancel_challenge(cid,'another-user')
        self.assertIn(cid,school_auth._challenges)
        school_auth.cancel_challenge(cid,USER)
        with self.assertRaises(school_auth.ReauthChallengeExpired):
            school_auth.send_reauth_code(cid,USER)
        self.assertTrue(self.clients[0].is_closed)
        self.assertEqual((self.sends,self.code_checks),(0,0))

    def test_absolute_expiry(self):
        cid=self.stage()['challenge_id']
        self.now+=school_auth.TTL
        with self.assertRaises(school_auth.ReauthChallengeExpired):
            school_auth.continue_reauth(cid,USER,GOOD)
        self.assertTrue(self.clients[0].is_closed)
        self.assertEqual(self.code_checks,0)

    def test_upstream_unauthorized_is_not_retryable(self):
        cid=self.stage()['challenge_id']
        self.next_code_result='reAuth_unauthorized'
        with self.assertRaises(school_auth.SchoolAuthError) as error:
            school_auth.continue_reauth(cid,USER,GOOD)
        self.assertNotIsInstance(error.exception,school_auth.ReauthCodeRejected)
        self.assertTrue(self.clients[0].is_closed)
        self.assertNotIn(cid,school_auth._challenges)

    def test_authenticator_does_not_need_explicit_send(self):
        self.kind='10'
        reply=self.stage()
        self.assertFalse(reply['can_send_code'])
        self.assertEqual(school_auth.continue_reauth(reply['challenge_id'],USER,GOOD)[0],USER)
        self.assertEqual((self.typed,self.sends,self.code_checks),(1,0,1))

    def test_legacy_web_keeps_one_shot_behavior(self):
        cid=self.stage()['challenge_id']
        school_auth.send_reauth_code(cid,USER)
        with self.assertRaises(school_auth.SchoolAuthError) as error:
            school_auth.finish(cid,USER,PASSWORD,'','000000')
        self.assertNotIsInstance(error.exception,school_auth.ReauthCodeRejected)
        self.assertTrue(self.clients[0].is_closed)
        self.assertNotIn(cid,school_auth._challenges)


if __name__=='__main__':
    main()
