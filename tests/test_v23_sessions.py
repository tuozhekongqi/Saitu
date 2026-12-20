"""Loopback integration uses only our own reviewed kit. Never run candidate code here."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from contest.component_library import archive
from contest.contract_draft import validate_draft
from contest.http_components import component_issue
from contest.http_session import Bindings, validate_http
from contest.isolated import DockerRunner, IsolationError, independent_acceptance
from contest.p0_workflow import contract
from contest.protocol_eval import protocol_argv
from contest.store import FlowError, Store

OBJECTIVE = '多用户任务管理。任务包含标题（必填）、数量、手机号。注册角色为学生。学生可创建、查询、编辑自己的任务。'
IMAGE = 'python@sha256:' + 'a'*64


def kit(root):
    return archive(Store(root).create('个人事项', objective=OBJECTIVE, custom=True))


def scenario():
    steps, expected = [], []
    def add(op, body, status, result, **options):
        steps.append(dict(method='POST', path='/api/'+op, body=body, **options))
        expected.append(dict(status=status, body=result))
    for user in ('alice','bob'):
        account = dict(username=user,password={'$password':user})
        add('register',account,201,dict(id={'$id':user}),save_id=user)
        add('login',account,200,dict(token={'$session':user}),save_session=user)
    row = dict(id='t1',state='已创建',version=1)
    denied = dict(code='DENIED',error='账号、会话或操作权限无效')
    data = dict(title='alpha',quantity=1,phone='private')
    add('create',dict(entity='任务',id='t1',data=data,request_id='c1'),201,row,session='alice')
    add('query',dict(entity='任务'),200,dict(total=0,items=[],offset=0),session='bob')
    edit = dict(entity='任务',id='t1',version=1,data=dict(title='beta'))
    add('edit',dict(edit,request_id='c2'),403,denied,session='bob')
    add('edit',dict(edit,request_id='c3'),200,dict(row,version=2),session='alice')
    add('edit',dict(edit,request_id='c4'),409,dict(code='CONFLICT',error='编号、唯一值、请求号或版本冲突'),session='alice')
    found = dict(row,version=2,title='beta',quantity=1)
    add('query',dict(entity='任务'),200,dict(total=1,items=[found],offset=0),session='alice')
    add('logout',{},200,dict(ok=True),session='alice')
    add('query',dict(entity='任务'),403,denied,session='alice')
    return dict(id='two-users',input=steps,expected=expected)


def trusted_case(tmp):
    root = Path(tmp)/'app'
    with zipfile.ZipFile(io.BytesIO(kit(Path(tmp)/'wb'))) as z:
        z.extractall(root)
    case = scenario()
    contract(dict(image=IMAGE,protocol='http',argv=['python','saitu_app.py'],cases=[case]))
    argv = protocol_argv('http',[sys.executable,'-B','saitu_app.py'])
    argv[0] = sys.executable
    class ReviewedKit:
        def run(self, cwd, command, payload):
            env = {k:v for k,v in os.environ.items() if k.upper() in ('WINDIR','SYSTEMROOT','TEMP','TMP','PATH')}
            proc = subprocess.run(command, cwd=cwd, input=payload, capture_output=True, encoding='utf-8',
                                  timeout=30, env=dict(env,PYTHONUTF8='1'))
            if proc.returncode:
                raise AssertionError(proc.stderr[-350:])
            self.rows = json.loads(proc.stdout)
            return dict(exit_code=proc.returncode, output=proc.stdout)
    runner = ReviewedKit()
    report = independent_acceptance(runner, root, argv, [case])
    return report, runner.rows


class HttpSessions(unittest.TestCase):
    def test_draft_freezes_a_session_flow_without_exposing_the_cases(self):
        case = scenario()
        operations = {}
        for step,res in zip(case['input'],case['expected']):
            row = operations.setdefault(step['path'],dict(source_quote=OBJECTIVE,method='POST',
                                        path=step['path'],request_keys=list(step['body']),responses=[]))
            item = dict(status=res['status'],keys=list(res['body']))
            if item not in row['responses']:
                row['responses'].append(item)
        def export(steps,expected):
            return dict(source_quote=OBJECTIVE,input_json=json.dumps(steps),expected_json=json.dumps(expected))
        draft = dict(protocol='http',criteria=[dict(source_quote=OBJECTIVE,verify='check isolation')],
                     defaults=[],open_questions=[],development_steps=['Implement service.'],
                     public=[export(case['input'],case['expected'])],
                     held=[export([dict(method='POST',path='/api/query',body={'entity':'任务'})],
                                  [case['expected'][-1]])],api=list(operations.values()))
        checked,analysis = validate_draft(draft,[OBJECTIVE],IMAGE,web=True)
        self.assertEqual(checked['cases'][0]['input'],case['input'])
        self.assertNotIn('alice',json.dumps(analysis['api']))
        self.assertNotIn('$session',json.dumps(analysis['api']))
        self.assertEqual(checked['task_type'],'fullstack')
        operations['/api/query']['responses'][0]['keys']=['total']
        with self.assertRaises(ValueError):
            validate_draft(draft,[OBJECTIVE],IMAGE,web=True)

    def test_compiled_dispatch_checks_keyword_auth_at_generation(self):
        plain = 'def dispatch(method,path,payload): return (200,{})'
        self.assertIsNone(component_issue('business.py',plain))
        self.assertIn('token',component_issue('business.py',plain,compiled=True)['error'])
        correct = plain.replace('payload)', 'payload,*,token=None)')
        self.assertIsNone(component_issue('business.py',correct,compiled=True))
    def test_two_accounts_and_revocation(self):
        with tempfile.TemporaryDirectory() as t:
            report, rows = trusted_case(t)
            self.assertEqual(rows,scenario()['expected'])
            self.assertTrue(report['passed'],report)
            self.assertFalse((Path(t)/'app'/'business.sqlite3').exists())

    def test_alias_rename_not_a_holdout(self):
        case = scenario()
        other = json.loads(json.dumps(case).replace('"alice"', '"other"'))
        for step in other['input'][:2]:
            step['body']['username']='alice'
        other['id']='held'
        with self.assertRaises(FlowError):
            contract(dict(image=IMAGE,protocol='http',argv=['python','app.py'],cases=[case],holdout_cases=[other]))

    def test_match_exact_capture_and_reject_raw_secrets(self):
        case = scenario()
        steps = case['input']
        for bad in ([steps[4]], [steps[1],steps[1]], [dict(steps[0],body={'password':'raw'})],
                    [dict(steps[0],method='GET')], [dict(method='POST',path='/',body={'a':[{'$id':'unknown'}]})],
                    [dict(steps[1],headers={'Authorization':'raw'})]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_http(bad)
        case['expected'][1]['body']['token']={'$session':'bob'}
        with self.assertRaises(ValueError):
            validate_http(steps,case['expected'])

    def test_ids_are_typed_and_scoped(self):
        a = dict(method='POST',path='/new',save_id='n')
        b = dict(method='PATCH',path='/item',body=dict(item={'$id':'n'}))
        env = Bindings([a,b])
        self.assertEqual(env.response(a,201,dict(id=14)),dict(id={'$id':'n'}))
        self.assertEqual(json.loads(env.request(b)[0]),{'item':14})
        with self.assertRaises(ValueError):
            Bindings([b])

    def test_bad_captures_and_echoes(self):
        steps = scenario()['input']
        env = Bindings(steps)
        auth = steps[1]
        generated = json.loads(env.request(auth)[0])['password']
        for token in (None,'short',generated,{'$session':'alice'},'a'*18+'\r\n'):
            with self.assertRaises(ValueError):
                env.response(auth,200,dict(token=token))
        fixed = 'repeated-token-for-both'
        env.response(auth,200,dict(token=fixed))
        with self.assertRaises(ValueError):
            env.response(steps[3],200,dict(token=fixed))
        for leak in ([dict(text=generated)],[dict(text=fixed)]):
            with self.assertRaises(ValueError):
                env.check_output(leak)
        for invalid in (dict(authorization='x'),{'values':[{'$id':'alice'}]},dict(token='raw')):
            with self.assertRaises(ValueError):
                env.response(steps[5],200,invalid)
            case=scenario()
            case['expected'][5]['body']=invalid
            with self.assertRaises(ValueError):
                validate_http(steps,case['expected'])

    def test_only_trusted_harness_can_exceed_argument_limit(self):
        runner = DockerRunner(IMAGE)
        args = protocol_argv('http',['python','app.py'])
        self.assertIn('--network=none', runner.command('docker','.','test',args))
        args[3] += ' '
        with self.assertRaises(IsolationError):
            runner.command('docker','.','test',args)
