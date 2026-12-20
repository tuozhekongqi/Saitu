"""V0.7 regression: real state/HTTP/SQL processes; model and Docker are test doubles."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from unittest.mock import Mock,patch
import zipfile
from contest.store import Store,FlowError
from contest.provider import Provider
from contest.p0_workflow import P0Workflow,contract
from contest.engineering import Plans
from contest.plan_execution import PlanExecution
from contest.isolated import IsolationError
from contest.external_agent import prepare
from contest.dispatch import Dispatch

IMAGE='python@sha256:'+'a'*64
BASE={'image':IMAGE,'argv':['python','app.py'],'cases':[{'id':'one','input':1,'expected':2}],'attempts':1}
FILES={'README.md':'Trusted test fixture usage instructions.','app.py':'print(2)'}

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.store=Store(tmp.name);self.provider=Provider(self.store);self.w=P0Workflow(self.store,self.provider);self.plans=Plans(self.store);self.bridge=PlanExecution(self.plans,self.w)
        p=self.store.create('V07 fixture',3);self.p=self.store.approve(p['id'],p['revision'],p['spec_hash']);self.pid=p['id']
    def plan(self, deps=True):
        nodes=[{'id':'design','goal':'Design','kind':'design','depends_on':[]}] if deps else []
        nodes.append({'id':'build','goal':'Build and verify','kind':'development','depends_on':['design'] if deps else []})
        return self.plans.create(self.pid,self.p['revision'],nodes)
    def run_contract(self,c=BASE):return self.w.prepare(self.pid,self.p['revision'],c)
    def bind(self,p,r):return self.bridge.bind(self.pid,p['id'],'build',r['id'],r['basis'])
    def execute_fixture(self,r,files=FILES,outputs=(2,)):
        self.provider.config=('api','https://example.com/v1','fixture','fake')
        (self.store.root/'model-budget.json').write_text(json.dumps({'monthly_usd':10,'research_usd':1,'prices':[{'base':'https://example.com/v1','model':'fixture','version':'test','input_usd_per_million':1,'output_usd_per_million':1,'max_input_tokens':16384,'max_output_tokens':1000}]}))
        owned=self.w.claim(run_id=r['id']);self.assertIsNotNone(owned)
        runner=Mock();runner.run.side_effect=[{'exit_code':0,'output':json.dumps(x)} for x in outputs]
        with patch('contest.p0_workflow.DockerRunner',return_value=runner),patch('contest.multifile.DockerRunner',return_value=runner),patch.object(self.provider,'chat_json',return_value={'files':files}) as model:
            self.w.execute(owned)
        return self.w.get(self.pid,r['id']),runner,model
    def test_plan_auto_dispatch_dependency_and_approval(self):
        p=self.plan();r=self.run_contract();self.bind(p,r);self.bind(p,r)
        self.assertEqual(self.bridge.tick(),[]);self.assertIsNone(self.plans.claim(p['id'],'manual',['development']))
        with self.assertRaises(FlowError):self.w.start(self.pid,r['id'],r['basis'])
        a=self.plans.claim(p['id'],'manual',['design']);self.plans.finish(p['id'],'design',a['fence'],{'evidence':'operator design'},True)
        with ThreadPoolExecutor(5) as pool:changes=list(pool.map(lambda _:self.bridge.tick(),range(5)))
        self.assertEqual(sum(len(x) for x in changes),1);self.assertEqual(self.w.get(self.pid,r['id'])['state'],'queued')
        with self.assertRaises(FlowError):self.plans.finish(p['id'],'build',None,{'evidence':'fake'},True)
        result,_,_=self.execute_fixture(r);self.assertEqual(result['state'],'ready',result.get('error'));self.bridge.tick();task=self.plans.get(p['id'])['tasks'][-1];self.assertEqual(task['state'],'reported');self.assertEqual(task['result']['archive_sha256'],result['result']['archive_sha256']);self.assertRaises(FlowError,self.w.download,self.pid,r['id'])
    def test_plan_failure_dependency(self):
        p=self.plan();r=self.run_contract();self.bind(p,r);a=self.plans.claim(p['id'],'manual',['design']);self.plans.finish(p['id'],'design',a['fence'],{'evidence':'failed'},False);self.bridge.tick();self.assertEqual(self.plans.get(p['id'])['tasks'][-1]['state'],'failed');self.assertEqual(self.w.get(self.pid,r['id'])['state'],'prepared')
    def test_plan_expiry_and_cancel(self):
        p=self.plan();r=self.run_contract();self.bind(p,r);self.plans.claim(p['id'],'manual',['design']);
        with self.store.tx() as db:db.execute("UPDATE v06_tasks SET expiry=0 WHERE id='design'")
        self.bridge.tick();self.assertEqual(self.plans.get(p['id'])['tasks'][0]['state'],'uncertain');self.assertEqual(self.plans.get(p['id'])['tasks'][-1]['state'],'failed')
    def test_stale_plan_never_starts(self):
        p=self.plan(False);r=self.run_contract();self.bind(p,r);self.store.update_idea(self.pid,'other','changed');self.bridge.tick();self.assertEqual(self.plans.get(p['id'])['tasks'][0]['state'],'uncertain');self.assertEqual(self.w.get(self.pid,r['id'])['state'],'prepared')
    def test_managed_candidate_tampering(self):
        p=self.plan(False);r=self.run_contract();self.bind(p,r);self.bridge.tick();result,_,_=self.execute_fixture(r);self.assertEqual(result['state'],'ready',result.get('error'));(self.store.root/'p0-workspaces'/r['id']/'delivery.zip').write_bytes(b'bad');self.bridge.tick();self.assertEqual(self.plans.get(p['id'])['tasks'][0]['state'],'failed')
    def test_http_contract_holdout_and_private_inputs(self):
        c=dict(BASE,protocol='http',cases=[{'id':'normal','input':[{'method':'GET','path':'/PRIVATE_ROUTE'}],'expected':[{'status':200,'body':{'value':'PRIVATE_EXPECTED'}}]}],holdout_cases=[{'id':'final','input':[{'method':'GET','path':'/FINAL_PRIVATE'}],'expected':[{'status':404,'body':None}]}]);r=self.run_contract(c);self.w.start(self.pid,r['id'],r['basis']);result,runner,model=self.execute_fixture(r,outputs=([{'status':200,'body':{'value':'PRIVATE_EXPECTED'}}],[{'status':404,'body':None}]))
        self.assertEqual(result['state'],'ready',result.get('error'));self.assertEqual(result['result']['evidence']['protocol'],'http');self.assertIn('18080',str(model.call_args));self.assertNotIn('PRIVATE',str(model.call_args));self.assertEqual(runner.run.call_count,2);self.assertIn('http.client',runner.run.call_args.args[1][3]);self.assertNotIn('PRIVATE_EXPECTED',str(runner.run.call_args_list))
    def test_sql_holdout_failure_blocks_release(self):
        c=dict(BASE,protocol='sql',argv=['query.sql'],cases=[{'id':'a','input':{'setup':'CREATE TABLE t(n); INSERT INTO t VALUES(1)'},'expected':[[1]]}],holdout_cases=[{'id':'b','input':{'setup':'CREATE TABLE t(n); INSERT INTO t VALUES(2)'},'expected':[[2]]}]);r=self.run_contract(c);self.w.start(self.pid,r['id'],r['basis']);result,runner,model=self.execute_fixture(r,{'README.md':FILES['README.md'],'query.sql':'SELECT n FROM t'},([[1]],[[0]]));self.assertEqual(result['state'],'blocked');self.assertIn('read-only SQLite query',str(model.call_args));self.assertNotIn('CREATE TABLE',str(model.call_args));self.assertFalse(result['result']['holdout']['passed'])
    def test_reject_invalid_protocol_and_holdout(self):
        for c in [dict(BASE,protocol='bad'),dict(BASE,protocol='sql',argv=['../query.sql']),dict(BASE,protocol='http',cases=[{'id':'x','input':[{'method':'GET','path':'//bad'}],'expected':[]}]),dict(BASE,protocol='sql',argv=['query.sql'],cases=[{'id':'x','input':{'setup':'CREATE TABLE t(x)'},'expected':[]}],holdout_cases=[{'id':'y','input':1,'expected':2}])]:
            with self.assertRaises(FlowError):contract(c)
    def test_external_uncertain_reconciliation(self):
        (self.store.root/'model-budget.json').write_text(json.dumps({'monthly_usd':10}));d=Dispatch(self.store,self.provider.gateway.ledger);j=prepare(self.store,d.ledger,self.pid,'codex',1);d.enqueue(j['id']);w=d.register('worker','codex');a=d.claim('worker',w['token']);d.finish('worker',w['token'],j['id'],a['fence'],None)
        with self.assertRaises(FlowError):d.reconcile(j['id'],'process stopped',confirm_stopped=True)
        d.ledger.settle_external(j['id'],10000,'verified invoice fixture');self.assertEqual(d.reconcile(j['id'],'checked process stopped',confirm_stopped=True)['state'],'reconciled');self.assertIsNone(d.claim('worker',w['token']));self.assertRaises(FlowError,d.candidate,j['id'])
    def test_watch_diff_and_evidence_export(self):
        from contest.watch import Watch
        from contest.strategic import evidence_index
        reader=Mock(side_effect=[{'text':'Deadline: 1 December','title':'fixture'},{'text':'Deadline: 2 December','title':'fixture'},OSError('offline'),{'text':'Deadline: 2 December','title':'fixture'}]);w=Watch(self.store,reader);key=w.add('https://example.com/rules','official');a=w.poll()
        with self.store.tx() as db:db.execute('UPDATE v06_watch SET next_due=0')
        b=w.poll();d=w.compare(key,a['hash'],b['hash']);self.assertIn('-Deadline: 1 December',d['diff']);self.assertIn('+Deadline: 2 December',d['diff']);self.assertEqual(evidence_index(w.research_packet([key]))[0]['excerpt'],'Deadline: 2 December')
        with self.store.tx() as db:db.execute('UPDATE v06_watch SET next_due=0')
        w.poll();self.assertIn('failed',w.research_packet([key])['sources'][0]['status'])
        with self.store.tx() as db:db.execute('UPDATE v06_watch SET next_due=0')
        w.poll();self.assertNotIn('failed',w.research_packet([key])['sources'][0]['status'])
    def test_external_worker_cancellation(self):
        import os
        from contest.external_agent import run_worker
        from contest.store import digest
        if os.name!='posix':self.skipTest('POSIX worker only')
        root=self.store.root;job={'id':'f'*32,'engine':'codex','cap_micro_usd':100000,'proposal':{'title':'fixture'}};job['basis']=digest(job)
        exe=root/'fixture-agent';exe.write_text('#!/bin/sh\nsleep 60\n');exe.chmod(0o700);stop=Mock(side_effect=[False,True]);start=time.monotonic()
        with patch('contest.external_agent.shutil.which',return_value=str(exe)):
            with self.assertRaises(IsolationError):run_worker(job,root/'result',confirm_isolated_worker=True,confirm_provider_cap=True,state_dir=root/'worker-state',cancelled=stop)
        self.assertLess(time.monotonic()-start,10);self.assertTrue((root/'worker-state'/(job['id']+'.intent')).exists())
    def test_real_api_rejects_cyclic_plan_with_client_error(self):
        from contest.server import WorkbenchServer

        with tempfile.TemporaryDirectory() as directory:
            server = WorkbenchServer(('127.0.0.1', 0), directory, start_worker=False)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                project = server.store.create('Plan validation fixture', 3)
                project = server.store.approve(project['id'], project['revision'], project['spec_hash'])
                base = f"http://127.0.0.1:{server.server_port}/api/projects/{project['id']}/plans"
                tasks = [
                    {'id': 'design', 'goal': 'Design', 'kind': 'design', 'depends_on': ['build']},
                    {'id': 'build', 'goal': 'Build', 'kind': 'development', 'depends_on': ['design']},
                ]
                request = Request(base, data=json.dumps({'revision': project['revision'], 'tasks': tasks}).encode(),
                                  headers={'Content-Type': 'application/json', 'X-Contest-Token': server.token})
                with self.assertRaises(HTTPError) as caught:
                    urlopen(request, timeout=5)
                with caught.exception as response:
                    self.assertEqual(response.code, 400)
                    failure = json.load(response)['error']
                    self.assertEqual(failure['code'], 'PLAN_INVALID')
                    self.assertIn('循环依赖', failure['message'])
                self.assertEqual(server.plans.list(project['id']), [])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(2)

    def test_real_api_bind_auth(self):
        from contest.server import WorkbenchServer
        with tempfile.TemporaryDirectory() as d:
            s=WorkbenchServer(('127.0.0.1',0),d,start_worker=False);t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
            try:
                p=s.store.create('HTTP fixture',3);p=s.store.approve(p['id'],p['revision'],p['spec_hash']);r=s.p0.prepare(p['id'],p['revision'],BASE);plan=s.plans.create(p['id'],p['revision'],[{'id':'build','goal':'Build','kind':'development','depends_on':[]}]);path=f'http://127.0.0.1:{s.server_port}/api/projects/{p["id"]}/plans/{plan["id"]}/bind'
                def post(token):
                    req=Request(path,data=json.dumps({'task':'build','run':r['id'],'basis':r['basis']}).encode(),headers={'Content-Type':'application/json','X-Contest-Token':token});return json.load(urlopen(req,timeout=5))
                with self.assertRaises(HTTPError) as e:post('invalid')
                self.assertEqual(e.exception.code,403);self.assertEqual(post(s.token)['tasks'][0]['managed_run'],r['id']);s.plan_execution.tick();self.assertEqual(s.p0.get(p['id'],r['id'])['state'],'queued')
            finally:s.shutdown();s.server_close();t.join(2)

if __name__=='__main__':unittest.main()
