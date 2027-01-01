"""Run the exported, deterministic kit in a fresh directory. No model or candidate source."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, closing
from copy import deepcopy
from importlib import import_module
from io import BytesIO
import json
from pathlib import Path
import secrets
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from contest.component_library import archive, modules
from contest.store import Store, FlowError, encoded
from contest.business_spec import validate_design
from contest.http_components import generate_components
from contest.intent_plan import plan_intent

OBJECTIVE = ('多用户设备借用系统。设备包含名称（必填）、库存（默认0）、编号（唯一）。申请单包含数量（必填）、手机号。'
             '设备对应多个申请单，关联必填。管理员审核通过后申请单从待审核变为已通过。注册角色为学生。'
             '学生可查询全部设备。学生可创建、查询自己的申请单。管理员可创建、查询全部设备。管理员可查询、流转全部申请单。'
             '申请单审核通过时，要求申请单.数量 > 0，要求设备.库存 >= 申请单.数量，设备.库存 -= 申请单.数量。')


@contextmanager
def exported(project):
    with TemporaryDirectory() as path, ZipFile(BytesIO(archive(project))) as z:
        assert z.testzip() is None
        z.extractall(path)
        names = [n[:-3] for n in z.namelist() if n.endswith('.py')]
        prior = {k:sys.modules.pop(k) for k in names if k in sys.modules}
        sys.path.insert(0,path)
        try:
            yield import_module('saitu_domain'), Path(path)
        finally:
            sys.path.remove(path)
            for n in names:
                sys.modules.pop(n,None)
            sys.modules.update(prior)


class CompiledBusiness(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name))
        self.project = self.store.create('设备借用',objective=OBJECTIVE,custom=True)
        self.design = self.project['proposal']['business']['design']

    def test_generated_and_staged_use_identical_engine(self):
        from unittest.mock import Mock
        proposal = encoded(dict(proposal=self.project['proposal'],spec_hash=self.project['spec_hash']))
        provider = Mock()
        provider.plans_modules.return_value = False
        provider.chat_json.side_effect = [
            dict(text='from saitu_domain import application\ndef dispatch(method,path,payload): return 404, {}'),
            dict(text='from saitu_domain import application\ndef dispatch(method,path,payload,*,token=None): return 404, {}'),
            dict(text='def render_page(path): return None'),
            dict(text='from business import dispatch'), dict(readme='Run via python main.py in this directory.')]
        files,_ = generate_components(provider,proposal,None,'',['python','main.py'],None,None,None,{})
        with ZipFile(BytesIO(archive(self.project))) as z:
            self.assertIn(b'Apache License', z.read('LICENSE'))
            self.assertIn(b'tuozhekongqi/Saitu', z.read('NOTICE'))
            for name in ('saitu_domain.py','saitu_auth.py','saitu_engine.py','saitu_sql.py','saitu_contract.py'):
                self.assertEqual(z.read(name).decode(),files[name])
            self.assertEqual(len(json.loads(z.read('openapi.json'))['paths']),8)
        self.assertNotIn('saitu_tx.py',files)
        self.assertIn('compiled_domain',json.loads(provider.chat_json.call_args_list[0].args[1]))
        correction = json.loads(provider.chat_json.call_args_list[1].args[1])
        self.assertIn('token=None',correction['diagnostic']['error'])
        self.assertIn('token=None',correction['responsibility'])
        self.assertIn('Bearer',json.loads(provider.chat_json.call_args_list[3].args[1])['responsibility'])
        bad = deepcopy(self.design)
        bad['execution']['programs'][0]['steps'][0][1][1][2]='missing'
        with self.assertRaises(FlowError):
            validate_design(bad,OBJECTIVE)
        old = deepcopy(self.design)
        old.pop('execution')
        for rel in old['relations']:
            rel.pop('required',None)
        for e in old['entities']:
            for f in e['fields']:
                f.pop('default',None)
                f.pop('unique',None)
        validate_design(old,OBJECTIVE)
        self.assertIn('saitu_tx.py',modules(dict(version=1,design=old),'a'*64))

    def test_export_keeps_declared_roles_and_scopes(self):
        cases = [
            ('多用户任务管理。任务包含标题（必填）、数量、手机号。注册角色为学生。学生可创建、查询、编辑自己的任务。',
             '学生', '任务', ['create', 'query', 'edit'], 'own', '学生'),
            ('稿件包含标题。编辑可查询全部稿件。',
             '编辑', '稿件', ['query'], 'all', ''),
            ('稿件包含标题。注册角色为编辑。编辑可编辑自己的稿件。',
             '编辑', '稿件', ['edit'], 'own', '编辑'),
            ('申请单包含标题。普通用户可创建自己的申请单。',
             '普通用户', '申请单', ['create'], 'own', ''),
            ('多用户任务管理。任务包含标题。用户可编辑、查询自己的任务。',
             '用户', '任务', ['edit', 'query'], 'own', ''),
        ]
        for text, role, entity, actions, scope, registration in cases:
            with self.subTest(text=text):
                project = self.store.create('角色核对', objective=text, custom=True)
                with ZipFile(BytesIO(archive(project))) as z:
                    design = json.loads(z.read('business.json'))['design']
                self.assertEqual(plan_intent(text)['roles'], [role])
                self.assertEqual(design['actors'], [role])
                execution = design['execution']
                self.assertEqual(execution['registration'], registration)
                self.assertEqual([(g['role'], g['entity'], g['actions'], g['scope'])
                                  for g in execution['grants']], [(role, entity, actions, scope)])

    def test_scenario_and_unscoped_actions_do_not_grant_access(self):
        self.assertEqual(plan_intent('只允许编辑和管理员登录。')['roles'], ['编辑', '管理员'])
        for clause, actors in [('编辑自己的任务', []), ('学生可查询、编辑任务', ['学生'])]:
            with self.subTest(clause=clause):
                text = '多用户任务管理。任务包含标题。' + clause + '。'
                self.assertEqual(plan_intent(text)['route'], 'http')
                project = self.store.create('角色核对', objective=text, custom=True)
                design = project['proposal']['business']['design']
                self.assertEqual(design['actors'], actors)
                self.assertEqual(design['execution']['grants'], [])
                self.assertEqual(design['execution']['registration'], '')

    def test_partial_rules_do_not_grant_state_changes(self):
        bad = OBJECTIVE.replace('设备.库存 -= 申请单.数量','未知动作')
        bad = bad.replace('库存（默认0）','库存（索引，默认0）')
        design = self.store.create('待核对',objective=bad,custom=True)['proposal']['business']['design']
        self.assertFalse(design['execution']['programs'])
        self.assertEqual(design['entities'][1]['transitions'][0]['role'],'')
        self.assertTrue(design['entities'][0]['fields'][1]['index'])
        self.assertEqual(design['entities'][0]['fields'][1]['default'],0)

    def test_competing_changes_and_role_revocation(self):
        with exported(self.project) as (mod,root):
            dbfile = root/'data.db'
            app = mod.application(dbfile)
            def call(op,token=None,expect=200,**data):
                status,body = app.dispatch(op,data,token)
                self.assertEqual(status,expect,body.get('code'))
                return body
            password = secrets.token_urlsafe(20)
            app.provision('manager','管理员',password)
            call('register',expect=422,username='a',password=password,role='管理员')
            for u in ('a','b'):
                call('register',expect=201,username=u,password=password)
            admin,a,b = [call('login',username=u,password=password)['token'] for u in ('manager','a','b')]
            call('create',admin,201,entity='设备',id='A',request_id='0',data=dict(title='相机',stock=5,code='c'))
            call('create',admin,409,entity='设备',id='B',request_id='1',data=dict(title='相机',code='c'))
            call('create',a,403,entity='设备',id='C',request_id='2',data=dict(title='相机'))
            for i,who in enumerate((a,b)):
                args = dict(entity='申请单',id=str(i),request_id='3',data={'quantity':4,'phone':'private'},links={'设备':'A'})
                call('create',who,201,**args)
                call('create',who,201,**args)
                call('create',who,409,**dict(args,id='diff'))
            own = call('query',a,entity='申请单',related={'设备':'A'})
            self.assertEqual(own['total'],1)
            self.assertEqual(own['items'][0]['_links'],{'设备':'A'})
            self.assertNotIn('phone',own['items'][0])
            call('query',a,422,entity='申请单',filters={'phone':'private'})
            call('query',a,422,entity='设备',sort='title DESC')
            call('change',a,403,entity='申请单',id='0',event='审核通过',version=1,request_id='4')
            def change(i):
                return app.dispatch('change',dict(entity='申请单',id=str(i),event='审核通过',
                                                  version=1,request_id='approve'+str(i)),admin)
            with ThreadPoolExecutor(2) as pool:
                statuses = [r[0] for r in pool.map(change,range(2))]
            self.assertEqual(sorted(statuses),[200,422])
            self.assertEqual(change(statuses.index(200))[0],200)
            app = mod.application(dbfile)
            device = call('query',admin,entity='设备',search='相',sort='stock',limit=1)['items'][0]
            self.assertEqual((device['stock'],device['version']),(1,2))
            self.assertEqual(sorted(x['version'] for x in call('query',admin,entity='申请单')['items']),[1,2])
            app.provision('manager','学生')
            call('meta',admin,403)
            call('logout',a)
            call('meta',a,403)
            with closing(sqlite3.connect(dbfile)) as db:
                self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())
                self.assertEqual(db.execute('SELECT count(*) FROM ir_audit WHERE status=409').fetchone()[0],3)
                dump = '\n'.join(db.iterdump())
                self.assertNotIn(password,dump)
                self.assertNotIn(admin,dump)
                self.assertNotIn(b,dump)

    def test_associations_permissions_and_late_rollback(self):
        design = self.design
        access = design['execution']
        access['grants'][0].update(scope='own',actions=['create','query'],write=['title'])
        access['grants'][1]['write'] = ['quantity']
        access['programs'] = []
        run = self.project
        for kind in ('N:M','1:1'):
            design['relations'][0].update(cardinality=kind)
            if kind=='1:1':
                access['programs'].append(dict(entity='设备',event='@create',quote='设备包含名称',
                    steps=[['when',['==',['count','申请单'],0],[['set','设备','stock',['+',1,['sum','申请单','quantity']]]]]]))
            run = self.store.save_business(run['id'],run['revision'],design,'manual')
            with exported(run) as (mod,root):
                app = mod.application(root/'links.db')
                pw = secrets.token_urlsafe(20)
                def account(name):
                    app.provision(name,'学生',pw)
                    return app.dispatch('login',dict(username=name,password=pw))[1]['token']
                a,b = account('A'),account('B')
                data = dict(entity='设备',id='a',request_id='1',data={'title':'设备'})
                self.assertEqual(app.dispatch('create',data,a)[0],201)
                self.assertEqual(app.dispatch('query',{'entity':'设备'},a)[1]['items'][0]['stock'],int(kind=='1:1'))
                args = dict(entity='申请单',id='req',request_id='2',data=dict(quantity=2))
                self.assertEqual(app.dispatch('create',args,a)[0],422)
                args['links'] = {'设备':['a','a'] if kind=='N:M' else 'a'}
                self.assertEqual(app.dispatch('create',args,b)[0],403)
                if kind=='N:M':
                    self.assertEqual(app.dispatch('create',args,a)[0],409)
                    self.assertEqual(app.dispatch('query',dict(entity='申请单'),a)[1]['total'],0)
                    args['links'] = {'设备':['a']}
                self.assertEqual(app.dispatch('create',dict(args,data=dict(phone='hidden')),a)[0],403)
                self.assertEqual(app.dispatch('create',args,a)[0],201)
                result = app.dispatch('query',dict(entity='申请单',related={'设备':'a'}),a)
                self.assertEqual(result[1]['items'][0]['_links'],args['links'])
                if kind=='1:1':
                    self.assertEqual(app.dispatch('create',dict(args,id='req2',request_id='3'),a)[0],409)

    def test_preserved_legacy_and_additive_migration(self):
        with exported(self.project) as (mod,root):
            filename = root/'migration.db'
            rows = {'设备':{'d':dict(id='d',owner_id='legacy',version=3,state='已创建',title='相机',stock=6)}}
            with closing(sqlite3.connect(filename)) as db:
                db.execute('CREATE TABLE documents (id INTEGER PRIMARY KEY, value TEXT)')
                db.execute('INSERT INTO documents VALUES(1,?)',(encoded(rows),))
                db.commit()
            with self.assertRaises(ValueError):
                mod.application(filename)
            app = mod.application(filename,migrate=True)
            table = mod.TABLES['设备']['table']
            with app.store.transaction() as db:
                self.assertEqual(app.store.fetch(db,'设备','d')['version'],3)
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("UPDATE documents SET value='{}'")
            run = self.project
            self.design['entities'][0]['fields'].append(dict(name='extra',label='扩展',required=False,
                                                          private=False,choices=[],type='text'))
            new = self.store.save_business(run['id'],run['revision'],self.design,'manual')
            with exported(new) as (updated,_):
                migrated = updated.application(filename,migrate=True)
                self.assertEqual(updated.TABLES['设备']['table'],table)
                with migrated.store.transaction() as db:
                    self.assertEqual(migrated.store.fetch(db,'设备','d')['stock'],6)
                self.assertEqual(app.dispatch('meta',{})[0],503)
