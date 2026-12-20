import hashlib
import http.client
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import zipfile

from contest.store import Store, FlowError
from contest.provider import Provider
from contest.p0_workflow import P0Workflow
from contest.p0_review import review, manifest
from contest.p0_router import select_model
from contest.isolated import IsolationError
from contest.server import WorkbenchServer

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=Store(self.tmp.name);self.provider=Provider(self.store);self.w=P0Workflow(self.store,self.provider)
        self.p=self.store.create('workflow',3);self.p=self.store.approve(self.p['id'],self.p['revision'],self.p['spec_hash']);self.pid=self.p['id']
        self.c={'image':'python@sha256:'+'a'*64,'argv':['python','app.py'],'cases':[{'id':'a','input':'PRIVATE_INPUT','expected':987654321}],'attempts':2}
    def prepare(self):return self.w.prepare(self.pid,self.p['revision'],self.c)
    def queued(self):
        r=self.prepare();self.w.start(self.pid,r['id'],r['basis']);return r
    def configure(self):
        self.provider.config=('api','https://example.com/v1','cheap','fake')
        rates=[{'base':self.provider.config[1],'model':m,'version':'test','input_usd_per_million':x,'output_usd_per_million':x,'max_input_tokens':16384,'max_output_tokens':1000} for m,x in [('cheap',1),('strong',4)]]
        (self.store.root/'model-budget.json').write_text(json.dumps({'monthly_usd':10,'research_usd':1,'prices':rates,'routing':{'models':['cheap','strong']}}))
    def fixture_run(self,outputs=(987654321,),files=None):
        self.configure();r=self.queued();owned=self.w.claim();runner=Mock();runner.run.side_effect=[{'exit_code':0,'output':json.dumps(x)} for x in outputs]
        default={'app.py':'print(1)','README.md':'Usage: run python app.py with JSON input.'}
        responses=files or [{'files':default,'_usage':{'model':'cheap','cost_usd':0}} for _ in outputs]
        with patch('contest.p0_workflow.DockerRunner',return_value=runner),patch('contest.multifile.DockerRunner',return_value=runner),patch.object(self.provider,'chat_json',side_effect=responses) as model:
            self.w.execute(owned);prompts=str(model.call_args_list)
        self.assertNotIn('PRIVATE_INPUT',prompts);self.assertNotIn('987654321',prompts)
        return self.w.get(self.pid,r['id']),runner
    def test_contract_binding_and_hidden_cases(self):
        r=self.prepare();self.assertNotIn('PRIVATE_INPUT',json.dumps(r));self.assertNotIn('987654321',json.dumps(r));self.assertRaises(FlowError,self.w.start,self.pid,r['id'],'wrong')
        self.store.update_idea(self.pid,'changed','new objective');self.assertRaises(FlowError,self.w.start,self.pid,r['id'],r['basis'])
    def test_repeat_start_and_legacy_lock(self):
        r=self.queued();self.assertEqual(self.w.start(self.pid,r['id'],r['basis'])['id'],r['id']);self.assertRaises(FlowError,self.store.start,self.pid,self.p['revision']);self.assertRaises(FlowError,self.store.delete,self.pid);self.assertRaises(FlowError,self.store.update_idea,self.pid,'other','objective')
        self.w.cancel(self.pid,r['id']);self.assertEqual(self.store.get(self.pid)['phase'],'approved')
    def test_cancel_before_call(self):
        r=self.queued();owned=self.w.claim();self.w.cancel(self.pid,r['id']);self.assertRaises(FlowError,self.w.gate,owned);self.w.execute(owned);self.assertEqual(self.w.get(self.pid,r['id'])['state'],'cancelled')
    def test_expired_lease_not_replayed(self):
        r=self.queued();owned=self.w.claim();self.assertIsNone(self.w.claim());
        with self.store.tx() as db:db.execute('UPDATE p0_runs SET expiry=0 WHERE id=?',(r['id'],))
        w2=P0Workflow(self.store,self.provider);self.assertIsNone(w2.claim());self.assertEqual(w2.get(self.pid,r['id'])['state'],'blocked');self.assertRaises(FlowError,self.w._finish,owned,'ready')
    def test_queued_survives_restart(self):
        r=self.queued();w2=P0Workflow(self.store,self.provider);self.assertEqual(w2.claim()['id'],r['id'])
    def test_no_docker_means_no_paid_model(self):
        r=self.queued();owned=self.w.claim()
        with patch('contest.isolated.shutil.which',return_value=None),patch.object(self.provider,'chat_json') as call:self.w.execute(owned);call.assert_not_called()
        self.assertEqual(self.w.get(self.pid,r['id'])['state'],'blocked')
    def test_delivery_gate_and_tampering(self):
        r,runner=self.fixture_run();self.assertEqual(r['state'],'ready',r['error']);self.assertTrue(r['result']['evidence']['review']['passed']);self.assertRaises(FlowError,self.w.download,self.pid,r['id']);payload=self.w.download(self.pid,r['id'],candidate=True)
        with zipfile.ZipFile(io.BytesIO(payload)) as z:
            self.assertIsNone(z.testzip());self.assertIn('source/app.py',z.namelist());self.assertNotIn('PRIVATE_INPUT',z.read('evidence.json').decode());self.assertNotIn('987654321',z.read('evidence.json').decode())
        self.assertRaises(FlowError,self.w.accept,self.pid,r['id'],'wrong');self.w.accept(self.pid,r['id'],r['result']['archive_sha256']);self.assertEqual(payload,self.w.download(self.pid,r['id']))
        (self.store.root/'p0-workspaces'/r['id']/'delivery.zip').write_bytes(b'tampered');self.assertRaises(FlowError,self.w.download,self.pid,r['id'])
    def test_repair_and_observed_history(self):
        r,_=self.fixture_run((0,987654321),[{'files':{'app.py':'print(0)','README.md':'Usage: run python app.py with JSON input.'}},{'files':{'app.py':'print(1)','README.md':'Usage: run python app.py with JSON input.'}}]);self.assertEqual(r['state'],'ready',r['error']);self.assertEqual(r['result']['evidence']['attempt'],2);self.assertEqual(sum(x[0] for x in self.w.stats(self.provider.config[1]).values()),2)
    def test_static_policy_prevents_execution(self):
        r,runner=self.fixture_run((0,),[{'files':{'app.py':'eval("1")','README.md':'Usage: run python app.py with JSON input.'}}]*2);self.assertEqual(r['state'],'blocked');runner.run.assert_not_called();self.assertTrue(r['result']['attempts'][0]['acceptance']['review']['findings'])
    def test_failed_runtime_checks_never_package(self):
        r,_=self.fixture_run((0,0));self.assertEqual(r['state'],'blocked');self.assertFalse((self.store.root/'p0-workspaces'/r['id']/'delivery.zip').exists());self.assertRaises(FlowError,self.w.accept,self.pid,r['id'],'x')
    def test_holdout_never_feeds_repair(self):
        self.c['holdout_cases']=[{'id':'final','input':'NEW_PRIVATE','expected':100}]
        r,_=self.fixture_run((987654321,0));self.assertEqual(r['state'],'blocked');self.assertFalse(r['result']['holdout']['passed']);self.assertEqual(len(r['result']['attempts']),1)
    def test_release_rollback_and_hash_binding(self):
        a,_=self.fixture_run();self.w.accept(self.pid,a['id'],a['result']['archive_sha256']);b,_=self.fixture_run();self.w.accept(self.pid,b['id'],b['result']['archive_sha256']);self.assertTrue(self.w.get(self.pid,b['id'])['active_release']);self.w.accept(self.pid,a['id'],a['result']['archive_sha256']);self.assertTrue(self.w.get(self.pid,a['id'])['active_release']);self.assertFalse(self.w.get(self.pid,b['id'])['active_release'])
    def test_holdout_overlap_rejected(self):
        self.c['holdout_cases']=[{'id':'different','input':'PRIVATE_INPUT','expected':0}];self.assertRaises(FlowError,self.prepare)
    def test_model_routing_budget_quality_and_provider(self):
        self.configure()
        stats = {'cheap': (10, 0), 'strong': (10, 10)}
        self.assertEqual(select_model(self.provider, 'complex', stats, 100, 1)['model'], 'strong')
        # Both quotes fit $0.02. Only the $0.002124 quote fits below $0.008496.
        self.assertEqual(select_model(self.provider, 'simple', stats, 100, .02)['model'], 'strong')
        self.assertEqual(select_model(self.provider, 'simple', {}, 100, .02)['model'], 'cheap')
        self.assertEqual(select_model(self.provider, 'simple', stats, 100, .008495)['model'], 'cheap')
        self.assertEqual(select_model(self.provider, 'simple', stats, 100, .002124)['model'], 'cheap')
        with self.assertRaises(FlowError) as blocked:
            select_model(self.provider, 'simple', stats, 100, .002123)
        self.assertEqual(blocked.exception.code, 'MODEL_BUDGET')
        self.assertRaises(FlowError, select_model, self.provider, 'simple', stats, 100, 0)
    def test_audit_symlink_and_integrity(self):
        root = self.store.root/'src'
        root.mkdir()
        (root/'README.md').write_text('Usage instructions for the program.')
        (root/'app.py').write_text('print(1)')
        original = manifest(root)
        self.assertTrue(review(root,original)['passed'])
        (root/'app.py').write_text('print(2)')
        self.assertFalse(review(root,original)['passed'])
        try:
            (root/'link').symlink_to(root/'app.py')
        except OSError as exc:
            if getattr(exc, 'winerror', None) != 1314:
                raise
            (root/'link').hardlink_to(root/'app.py')
            self.assertEqual((root/'link').stat().st_nlink, 2)
        self.assertRaises(IsolationError,manifest,root)
    def test_parallel_claim_only_one_owner(self):
        self.queued();results=[];threads=[threading.Thread(target=lambda:results.append(self.w.claim())) for _ in range(6)];[t.start() for t in threads];[t.join() for t in threads];self.assertEqual(sum(x is not None for x in results),1)

class HTTPTests(unittest.TestCase):
    def test_api_and_csrf(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=WorkbenchServer(('127.0.0.1',0),tmp,start_worker=False);t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
            try:
                def req(method,path,body=None,token=True):
                    c=http.client.HTTPConnection('127.0.0.1',s.server_address[1]);headers={'Content-Type':'application/json'}
                    if token:headers['X-Contest-Token']=s.token
                    c.request(method,path,json.dumps(body) if body is not None else None,headers);r=c.getresponse();status=r.status;data=r.read();c.close();return status,data
                p=s.store.create('HTTP P0',3);p=s.store.approve(p['id'],p['revision'],p['spec_hash']);base='/api/projects/'+p['id']+'/multifile';body={'revision':p['revision'],'contract':{'image':'python@sha256:'+'a'*64,'argv':['python','app.py'],'cases':[{'id':'one','input':1,'expected':2}]}}
                self.assertEqual(req('POST',base,body,False)[0],403);status,raw=req('POST',base,body);self.assertEqual(status,201);r=json.loads(raw);self.assertEqual(req('POST',base+'/'+r['id']+'/start',{'basis':r['basis']})[0],200);self.assertEqual(json.loads(req('GET',base)[1])['runs'][0]['state'],'queued');self.assertEqual(req('GET','/multifile?project='+p['id'])[0],200);self.assertEqual(req('POST',base+'/'+r['id']+'/cancel',{})[0],200)
            finally:s.shutdown();s.server_close();t.join()
