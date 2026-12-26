"""Synthetic checks for the actual desktop tool registry; no providers or campus network."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'backend'), str(Path(sys.executable).parent.parent / 'rag-deps')]
os.environ.update(DATABASE_URL='sqlite:///:memory:', LLM_API_CONFIG_PATH='fixture-unconfigured',
                  REDIS_URL='', REGULATIONS_SNAPSHOT_PATH='', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
from core import platform_boot
from agent.orchestration.tools import catalog
from campus.classrooms import FreeClassroomRequest
from campus.schemas import CourseTableArgs
from knowledge.retrieval.schemas import SearchRegulationsArgs
from notifications.campus import CampusAlertArgs
from application import campus_memory, campus_artifacts, campus_parity

class Registry(unittest.TestCase):
    def setUp(self):
        self.hits = []
    def dispatch(self, name, args, *, known=None, user=7):
        def invoke(n, a):
            self.hits.append((n, a))
            return {'source': 'existing-service', 'items': [1,2]}
        return catalog.call_scoped(name, args, available=({name} if known is None else known),
                                   runtime_context=SimpleNamespace(user_id=user), invoke=invoke)
    def test_wire_exact_source_fields(self):
        cases={'get_course_table':CourseTableArgs, 'free_classrooms':FreeClassroomRequest,
               'search_regulations':SearchRegulationsArgs, 'read_campus_alerts':CampusAlertArgs,
               'set_campus_preference':campus_memory.Change,'forget_campus_preference':campus_memory.MemoryKey,
               'email_preview':campus_parity.Sources, 'create_document':campus_artifacts.Document,
               'compute_table':campus_artifacts.TableCompute,'describe_table':campus_artifacts.TableDescribe}
        for n,source in cases.items():
            with self.subTest(n=n):
                [f]=catalog.campus_schemas([n]); shape=f['function']['parameters']
                self.assertIs(catalog.REGISTRY[n].args_schema,source)
                self.assertEqual(shape.get('properties'),source.model_json_schema().get('properties'))
                self.assertEqual(shape.get('required'),source.model_json_schema().get('required'))
                self.assertFalse(shape['additionalProperties'])
    def test_original_long_term_memory_and_result_refs(self):
        cases={'list_memories':{'offset'},'forget_memories':{'ids','all_memories'},'read_tool_result':{'ref','offset','limit'}}
        for name,fields in cases.items():
            with self.subTest(name=name):
                [definition]=catalog.campus_schemas([name])
                self.assertEqual(set(definition['function']['parameters']['properties']),fields)
                self.assertEqual(self.dispatch(name,{},user=None)['error']['code'],'missing_context')
        self.assertEqual(self.hits,[])

    def test_paging_contract_matches_real_http_openapi(self):
        from fastapi import FastAPI
        app=FastAPI()
        campus_parity.register(app, None, synthetic=True, school_token=None, text=lambda x,limit: str(x)[:limit])
        paths=app.openapi()['paths']
        for name, endpoint in [('read_todos','todos'),('read_notifications','notifications'),('read_bulletins','bulletins')]:
            [spec]=catalog.campus_schemas([name])
            http={p['name']:p['schema'] for p in paths['/api/portal/'+endpoint]['get'].get('parameters',[])
                  if p['in']=='query'}
            self.assertEqual(spec['function']['parameters']['properties'],http)

    def test_actual_result_and_optional_defaults(self):
        r=self.dispatch('get_course_table', {'refresh':True,'semester_id':17,'start_date':'2027-01-02','end_date':'2027-01-03'})
        self.assertEqual(r,{'source':'existing-service','items':[1,2]})
        self.assertEqual(self.hits,[('get_course_table',dict(refresh=True,semester_id=17,start_date='2027-01-02',end_date='2027-01-03'))])
        self.dispatch('get_course_table',{})
        self.assertEqual(self.hits[-1][1],dict(refresh=False,semester_id=None,start_date=None,end_date=None))
    def test_scoped_args_and_access(self):
        for n,a in [('get_course_table',{'semester_id':'17'}),('get_course_table',{'start_date':'2026-02-30'}),
                   ('get_course_table',{'when':'complete'}),('read_campus_alerts',{'sources':['exam']}),
                   ('read_notifications',{'limit':0}),('read_bulletins',{'page_size':51})]:
            self.assertEqual(self.dispatch(n,a)['error']['code'],'invalid_args')
        self.assertEqual(self.dispatch('get_course_table',{'user_id':8})['error']['code'],'identity_in_args')
        self.assertEqual(self.dispatch('get_course_table',{},user=None)['error']['code'],'missing_context')
        self.assertEqual(self.dispatch('read_bulletins',{},known={'read_todos'})['error']['code'],'unknown_tool')
        self.assertFalse(self.hits)
    def test_existing_schemas_and_phase_out(self):
        names=['exams','read_todos','email_status','read_campus_preferences','read_notifications','read_bulletins']
        fields={t['function']['name']:t['function']['parameters']['properties'] for t in catalog.campus_schemas(names)}
        self.assertEqual(set(fields),set(names))
        for n in names[:4]:self.assertEqual(fields[n],{})
        self.assertEqual(fields['read_notifications']['limit']['default'],20)
        self.assertEqual(set(fields['read_bulletins']),{'page','page_size'})
        self.assertEqual(catalog.campus_schemas(['choose_campus_step','read_scenario_examples','start_campus_service','local_shell']),[])
        self.assertEqual(self.dispatch('search_regulations',{'query':'政策来源是什么'},user=None)['items'],[1,2])

    def test_classroom_contract_exposed_and_enforced(self):
        from campus.classrooms import PERIOD_UNITS, ROOM_TYPES
        schema=catalog.campus_schemas(['free_classrooms'])[0]['function']['parameters']
        p=schema['properties']
        self.assertEqual(schema['required'], ['date'])
        self.assertEqual(set(p), {'date','end_date','weekdays','units','period','buildingId','campusId',
                                  'roomId','seats','building','room','room_type'})
        for key, allowed in [('period',PERIOD_UNITS), ('room_type',ROOM_TYPES)]:
            enum=next((t.get('enum') for t in p[key]['anyOf'] if 'enum' in t), [])
            self.assertEqual(set(enum),set(allowed))
        for k,item,maximum in [('weekdays',p['weekdays'],7),
                               ('units',next(x for x in p['units']['anyOf'] if x['type']=='array'),12)]:
            self.assertEqual((item['items']['minimum'],item['items']['maximum']), (1,maximum), k)
        date={'date':'2027-01-02'}
        for extra in [{'units':[13]},{'units':[0]},{'weekdays':[8]},{'weekdays':[0]},
                      {'period':'第七节'},{'room_type':'未知类别'},{'end_date':'2027-01-01'},
                      {'room':'A210'},{'roomId':'435'}]:
            with self.subTest(extra=extra):
                self.assertEqual(self.dispatch('free_classrooms',date|extra)['error']['code'],'invalid_args')
        self.assertFalse(self.hits)
        for extra in [{'period':x} for x in PERIOD_UNITS]+[{'room_type':x} for x in ROOM_TYPES]+[
                {'units':[],'weekdays':[]},{'period':'morning','units':[7]},
                {'period':'','room_type':''},{'room':'A210','building':'A'},
                {'units':[1,12],'weekdays':[1,7],'end_date':date['date']}]:
            with self.subTest(extra=extra):
                self.assertIn('source',self.dispatch('free_classrooms',date|extra))

    def test_semantic_limits_already_required_by_services(self):
        for name,args in [('get_course_table',{'end_date':'2027-02-02'}),
                          ('get_course_table',{'start_date':'2027-02-03','end_date':'2027-02-02'}),
                          ('set_campus_preference',{'key':'timetable_view','value':'brief'}),
                          ('forget_campus_preference',{'key':'unregistered'}),
                          ('compute_table',{'file_id':'0'*32,'operation':'weighted','weights':{'a':0.4}})]:
            with self.subTest(name=name,args=args):
                self.assertEqual(self.dispatch(name,args)['error']['code'],'invalid_args')
        self.assertFalse(self.hits)
        for key,values in campus_memory.OPTIONS.items():
            schema=catalog.campus_schemas(['set_campus_preference'])[0]['function']['parameters']['properties']
            self.assertIn(key,schema['key']['enum'])
            for v in values:
                self.assertIn(v,schema['value']['description'])
                self.assertIn('source', self.dispatch('set_campus_preference',{'key':key,'value':v}))
        self.assertIn('source',self.dispatch('compute_table',{'file_id':'0'*32,'operation':'weighted',
                                                              'weights':{'a':0.4,'b':0.6}}))
        self.assertIn('source',self.dispatch('get_course_table',{'start_date':'2027-02-03'}))

    def test_schema_loading_only_materializes_selected_visible_tool(self):
        selected = Mock()
        selected.schema.return_value = {'function': {'parameters': {}}}
        other = Mock()
        server = Mock()
        with patch.dict(catalog.REGISTRY, {'describe_table': selected, 'compute_table': other,
                                            'start_campus_service': server}):
            [schema] = catalog.campus_schemas(['describe_table', 'describe_table', 'start_campus_service', 'not_registered'])
        self.assertIs(schema, selected.schema.return_value)
        self.assertFalse(schema['function']['parameters']['additionalProperties'])
        selected.schema.assert_called_once_with()
        other.schema.assert_not_called()
        server.schema.assert_not_called()

if __name__=='__main__': unittest.main()
