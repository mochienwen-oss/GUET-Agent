"""Offline tool contract and privacy acceptance. It never starts a provider or requests GUET."""
from argparse import Namespace
from datetime import date
from importlib.util import spec_from_file_location, module_from_spec
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch
import json
import os
import socket


SOURCE = Path(__file__).resolve().parents[2]
for key in tuple(os.environ):
    if key.upper() not in {'SYSTEMROOT','WINDIR','SYSTEMDRIVE','TEMP','TMP','PATH'}:
        os.environ.pop(key,None)
spec = spec_from_file_location('tool_test_configuration', SOURCE/'scripts/runtime/campus_real_local.py')
startup = module_from_spec(spec)
spec.loader.exec_module(startup)
startup.isolated_app('https://127.0.0.1:49385',
                     Namespace(synthetic_test=True, audit=False, challenge_seconds=120, session_seconds=60))

from application.campus_chat_tool import (FixtureModel, TOOL_NAME, run_turn, strict_room_selection, _fixture_rooms)
from core.errors import ApiError

TODAY = date(2026, 12, 16)
GOOD={'start_date':'2026-12-17','end_date':'2026-12-21','campus':'花江校区',
      'weekdays':[4,7],'units':[1,3],'building':'11教','room':'A101','seats':40}


def text(value='只是一句回复'):
    return {'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':value}}]}


def call(args=None, name=TOOL_NAME, call_id='call_synthetic', additional=None):
    raw = json.dumps(GOOD if args is None else args,ensure_ascii=False) if not isinstance(args,str) else args
    first={'type':'function','id':call_id,'function':{'name':name,'arguments':raw}}
    calls=[first]+(additional or [])
    return {'choices':[{'finish_reason':'tool_calls','message':{'role':'assistant','content':'untrusted model claim',
                                                            'tool_calls':calls}}]}


class Model:
    def __init__(self, response):
        self.response=response
        self.received=[]
    def complete(self, **kwargs):
        self.received.append(kwargs)
        return self.response


class Contract(TestCase):
    def setUp(self):
        self.queries=[]
        def forbid(*_args,**_kwargs):raise AssertionError('test attempted an outgoing socket')
        for method in ('connect','connect_ex'):
            guard=patch.object(socket.socket,method,forbid)
            guard.start()
            self.addCleanup(guard.stop)
    def school(self, form):
        self.queries.append(form)
        return {'units':['1','3'],'summary':{'total':1,'buildings':[{'name':'11教','rooms':[
            {'code':'A101','name':'101室','type':'普通','seats':60,'rawSchoolId':'discard'}]}]}}
    def turn(self, prompt, model):
        return run_turn(prompt,model=model,query_school=self.school,now=TODAY,synthetic=True)
    def refused(self, model, code):
        with self.assertRaises(ApiError) as captured:
            self.turn('测试输入',model)
        self.assertEqual(captured.exception.message,code)
        self.assertEqual(self.queries,[])
    def test_plain_reply_does_not_use_ui_keyword_routing(self):
        model=Model(text())
        result=self.turn('包含空教室字样，但不要查询',model)
        self.assertEqual(result['kind'],'message')
        self.assertEqual(self.queries,[])
        self.assertEqual(model.received[0]['messages'][-1]['content'],'包含空教室字样，但不要查询')
    def test_native_tool_goes_to_school_callable_with_only_verified_parameters(self):
        model=Model(call())
        result=self.turn('我需要学校官方教室情况',model)
        self.assertEqual(result['kind'],'tool')
        self.assertEqual(result['result']['summary']['total'],1)
        self.assertEqual(result['result']['summary']['buildings'][0]['rooms'][0]['code'],'A101')
        self.assertNotIn('rawSchoolId',json.dumps(result))
        self.assertNotIn('untrusted model claim',json.dumps(result))
        self.assertEqual(len(self.queries),1)
        self.assertEqual(self.queries[0].campusId,3)
        self.assertEqual(self.queries[0].weekdays,[4,7])
        self.assertEqual(self.queries[0].units,[1,3])
        self.assertEqual(self.queries[0].building,'11教')
        self.assertEqual(self.queries[0].room,'A101')
        provider_call=model.received[0]
        self.assertEqual(set(provider_call),{'messages','tools'})
        self.assertEqual([row['role'] for row in provider_call['messages']],['system','user'])
        self.assertEqual(len(provider_call['tools']),1)
        self.assertEqual(provider_call['tools'][0]['function']['name'],TOOL_NAME)
        self.assertEqual(len(model.received),1,'school data must not be sent to a subsequent model round')
    def test_fixture_clock_and_verified_empty_state(self):
        fake=FixtureModel(TODAY)
        r=run_turn('查一下明天上午的空教室',model=fake,query_school=_fixture_rooms,now=TODAY,synthetic=True)
        self.assertEqual(r['result']['date'],'2026-12-17')
        self.assertEqual(r['result']['units'],['1','2','3','4'])
        self.assertIs(r['simulation'],True)
        empty=run_turn('合成验收：无结果',model=fake,query_school=_fixture_rooms,now=TODAY,synthetic=True)
        self.assertEqual(empty['result']['summary'],{'total':0,'buildings':[]})
    def test_real_preview_configured_with_no_provider(self):
        with self.assertRaises(ApiError) as caught:
            run_turn('查询',model=None,query_school=self.school,now=TODAY,synthetic=False)
        self.assertEqual(caught.exception.status_code,503)
        self.assertEqual(caught.exception.message,'campus_model_unavailable')
        self.assertEqual(self.queries,[])
    def test_reject_unregistered_tool_and_concurrent_calls(self):
        self.refused(Model(call(name='arbitrary_other_tool')),'invalid_campus_tool_call')
        other={'id':'call_other','type':'function','function':{'name':TOOL_NAME,'arguments':json.dumps(GOOD)}}
        self.refused(Model(call(additional=[other])),'invalid_campus_tool_call')
        self.refused(Model(call(call_id='not a tool id')),'invalid_campus_tool_call')
    def test_reject_legacy_function_and_model_provided_spoofing(self):
        old=text()
        old['choices'][0]['message']['function_call']={'name':TOOL_NAME,'arguments':json.dumps(GOOD)}
        self.refused(Model(old),'invalid_campus_tool_call')
        multi=call()
        multi['choices'].append(multi['choices'][0])
        self.refused(Model(multi),'invalid_campus_tool_call')
    def test_reject_user_supplied_campus_id_url_tampered_classrooms(self):
        variants=[{**GOOD,'campus':'其他校区'},{**GOOD,'campusId':4},{**GOOD,'building':'https://example.invalid'},
                  {**GOOD,'room':'101','building':None},{**GOOD,'tool':'lookalike'},
                  '{"start_date":"2026-12-17","start_date":"2026-12-18"}']
        for args in variants:
            with self.subTest(args=args):
                self.refused(Model(call(args)),'invalid_classroom_tool_arguments')
    def test_official_room_catalogue_does_not_guess_from_partial_name_or_id(self):
        resolve=strict_room_selection(lambda _items,_name,_kind:'original building resolver')
        items=[{'nameZh':'A105教室','code':'A105','id':'811'}]
        for value in ('A1','811','A105教'):
            with self.assertRaises(ApiError): resolve(items,value,'教室')
        self.assertEqual(resolve(items,'A105','教室'),'811')
        self.assertEqual(resolve(items,'A105教室','教室'),'811')
        self.assertEqual(resolve([], '11教', '教学楼'),'original building resolver')

    def test_reject_invalid_date_or_period_before_execution(self):
        variants=[{**GOOD,'start_date':'2026-02-30'},{**GOOD,'end_date':'2026-12-24'},
                  {**GOOD,'end_date':'2026-12-16'},{**GOOD,'period':'morning'},
                  {**GOOD,'weekdays':[3]},{**GOOD,'weekdays':[4,4]}, {**GOOD,'units':[99]},
                  {**GOOD,'units':['1']},{**GOOD,'seats':True}]
        for args in variants:
            with self.subTest(args=args):
                self.refused(Model(call(args)),'invalid_classroom_tool_arguments')


if __name__ == '__main__':
    main(verbosity=2)
