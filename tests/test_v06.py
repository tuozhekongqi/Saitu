import hashlib,json,sqlite3,tempfile,threading,time,unittest,zipfile,shutil
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from unittest.mock import Mock,patch
from contest.store import Store,FlowError
from contest.provider import Provider
from contest.engineering import Plans,validate_plan,snapshot_history
from contest.dispatch import Dispatch
from contest.dispatch_http import WorkerServer
from contest.external_agent import prepare
from contest.incremental import sha
from contest.ops import backup,restore
from contest.watch import Watch
from contest.pro_evaluation import evaluate_suite,extended_tasks
from contest.p0_review import manifest
from contest.isolated import write_workspace,IsolationError
from contest.release_materials import build

class V06(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.s=Store(self.root/'data');p=self.s.create('Fixture',3);self.p=self.s.approve(p['id'],p['revision'],p['spec_hash']);self.plans=Plans(self.s)
    def plan(self):
        nodes=[{'id':k,'goal':k,'kind':'design','depends_on':deps} for k,deps in [('a',[]),('b',['a']),('c',['a']),('d',['b','c'])]]
        return self.plans.create(self.p['id'],self.p['revision'],nodes)
    def test_dag_parallel_fanout_and_join(self):
        p=self.plan();key=p['id'];a=self.plans.claim(key,'x',['design']);self.assertEqual(a['task']['id'],'a');self.assertIsNone(self.plans.claim(key,'y',['design']));self.plans.finish(key,'a',a['fence'],{'evidence':'fixture'},True)
        with ThreadPoolExecutor(4) as pool:claims=list(pool.map(lambda i:self.plans.claim(key,str(i),['design']),range(4)))
        live=[x for x in claims if x];self.assertEqual({x['task']['id'] for x in live},{'b','c'});self.assertEqual(len(live),2)
        for x in live:self.plans.finish(key,x['task']['id'],x['fence'],{'evidence':'fixture'},True)
        self.assertEqual(self.plans.claim(key,'x',['design'])['task']['id'],'d')
    def test_cycle_and_missing_dependency(self):
        for deps in [['a'],['b']]:
            with self.assertRaises(ValueError):validate_plan([{'id':'a','goal':'x','kind':'design','depends_on':deps}])
    def test_lease_expiration_no_replay(self):
        p=self.plan();key=p['id'];a=self.plans.claim(key,'x',['design']);
        with self.s.tx() as db:db.execute('UPDATE v06_tasks SET expiry=0')
        self.assertIsNone(self.plans.claim(key,'y',['design']));self.assertEqual(self.plans.get(key)['tasks'][0]['state'],'uncertain')
        with self.assertRaises(FlowError):self.plans.finish(key,'a',a['fence'],{'evidence':'late'},True)
    def test_failed_dependency_blocks(self):
        p=self.plan();a=self.plans.claim(p['id'],'x',['design']);self.plans.finish(p['id'],'a',a['fence'],{'evidence':'failed'},False);self.assertIsNone(self.plans.claim(p['id'],'y',['design']))
    def test_revision_gate(self):
        p=self.plan();a=self.plans.claim(p['id'],'x',['design']);self.s.update_idea(self.p['id'],'changed','new goal');self.assertFalse(self.plans.get(p['id'])['current'])
        with self.assertRaises(FlowError):self.plans.heartbeat(p['id'],'a',a['fence'])
    def setup_dispatch(self):
        self.provider=Provider(self.s);(self.s.root/'model-budget.json').write_text(json.dumps({'monthly_usd':10}));self.d=Dispatch(self.s,self.provider.gateway.ledger);self.job=prepare(self.s,self.provider.gateway.ledger,self.p['id'],'codex',1);self.d.enqueue(self.job['id']);self.w=self.d.register('worker','codex');return self.job,self.w
    def test_dispatch_concurrent_claim(self):
        j,w=self.setup_dispatch();w2=self.d.register('other','codex')
        with ThreadPoolExecutor(2) as pool:a=list(pool.map(lambda x:self.d.claim(x['worker'],x['token']),[w,w2]))
        self.assertEqual(sum(x is not None for x in a),1)
        with self.assertRaises(FlowError):self.d.claim('worker','invalid')
    def test_dispatch_worker_scoped_real_http(self):
        j,w=self.setup_dispatch();server=WorkerServer(0,self.d);t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        try:
            base=f'http://127.0.0.1:{server.server_port}'
            with self.assertRaises(HTTPError) as e:urlopen(base+'/api/bootstrap');self.assertEqual(e.exception.code,404)
            def call(action,data,token=w['token']):
                r=Request(base+'/api/worker/'+action,data=json.dumps(data).encode(),headers={'Content-Type':'application/json','X-Saitu-Worker':w['worker'],'X-Saitu-Worker-Token':token})
                with urlopen(r,timeout=5) as f:return json.load(f)
            with self.assertRaises(HTTPError) as e:call('claim',{},'bad');self.assertEqual(e.exception.code,403)
            a=call('claim',{})['assignment'];self.assertEqual(a['job']['id'],j['id']);self.assertNotIn('cases',a['job']);args={'id':j['id'],'fence':a['fence']};call('heartbeat',args)
            f={'README.md':'Trusted test candidate fixture.'};c={'job':j['id'],'basis':j['basis'],'files':f,'manifest':{k:sha(v) for k,v in f.items()}}
            with self.assertRaises(HTTPError):call('finish',dict(args,candidate=dict(c,manifest={})))
            call('finish',dict(args,candidate=c));self.assertEqual(self.d.candidate(j['id']),c);self.assertEqual(self.provider.gateway.ledger.records()[0]['state'],'reserved')
            with self.assertRaises(HTTPError):call('finish',dict(args,candidate=c))
        finally:server.shutdown();server.server_close();t.join(2)
    def test_dispatch_expired_no_replay(self):
        j,w=self.setup_dispatch();a=self.d.claim('worker',w['token']);
        with self.s.tx() as db:db.execute('UPDATE v06_dispatch SET expiry=0')
        w2=self.d.register('other','codex');self.assertIsNone(self.d.claim('other',w2['token']));self.assertEqual(self.d.list()[0]['state'],'uncertain')
        with self.assertRaises(FlowError):self.d.finish('worker',w['token'],j['id'],a['fence'],None)
    def test_revoked_node(self):
        j,w=self.setup_dispatch();a=self.d.claim('worker',w['token']);self.d.revoke('worker');self.assertEqual(self.d.list()[0]['state'],'uncertain')
        with self.assertRaises(FlowError):self.d.heartbeat('worker',w['token'],j['id'],a['fence'])
    @unittest.skipUnless(shutil.which('git'),'git unavailable')
    def test_actual_git_snapshot(self):
        work=self.root/'runs';work.mkdir();h=[]
        for i,text in enumerate(['first','second'],1):h.append({'attempt':i,'manifest':write_workspace(work/f'attempt-{i}',{'app.py':text,'README.md':'Test readme'})})
        r=snapshot_history(work,h);self.assertEqual(r['status'],'recorded');self.assertEqual(r['commits'][1]['changed_paths'],['app.py']);self.assertTrue((work/'git-history'/'.git').is_dir())
    def test_manifest_case_collision(self):
        work=self.root/'case';work.mkdir();(work/'a.py').write_text('a');(work/'A.py').write_text('b')
        if len(list(work.iterdir()))==2:
            with self.assertRaises(IsolationError):manifest(work)
    def test_backup_restore_and_tamper(self):
        (self.s.root/'note.txt').write_text('test');out=self.root/'backup.zip';r=backup(self.s.root,out,offline=True);dst=self.root/'restore';restore(out,dst,expected_sha256=r['sha256']);self.assertEqual(Store(dst).get(self.p['id'])['title'],'Fixture');self.assertEqual((dst/'note.txt').read_text(),'test')
        with self.assertRaises(ValueError):restore(out,self.root/'invalid',expected_sha256='bad')
        with self.assertRaises(ValueError):backup(self.s.root,self.root/'other.zip')
    def test_backup_symlink(self):
        link = self.s.root/'link'
        try:
            link.symlink_to(self.root,target_is_directory=True)
        except OSError as exc:
            if getattr(exc,'winerror',None) != 1314:
                raise
            import _winapi
            _winapi.CreateJunction(str(self.root),str(link))
            self.assertTrue(link.is_junction())
            self.addCleanup(link.rmdir)
        with self.assertRaises(ValueError):backup(self.s.root,self.root/'bad.zip',offline=True)
    def test_watch_durable_change_and_failure(self):
        reader=Mock(side_effect=[{'text':'rule v1'},{'text':'rule v1'},{'text':'rule v2'},OSError()]);w=Watch(self.s,reader);key=w.add('https://example.com/rules','official');a=w.poll();self.assertEqual(a['kind'],'first_snapshot')
        for kind in (None,'source_changed','source_unavailable'):
            with self.s.tx() as db:db.execute('UPDATE v06_watch SET next_due=0')
            self.assertEqual(w.poll()['kind'],kind)
        status=w.status();self.assertEqual(len(status['notifications']),3);self.assertEqual(w.snapshot(key,a['hash'])['text'],'rule v1');self.assertEqual(w.snapshot(key,status['watches'][0]['latest'])['text'],'rule v2')
    def test_eval_multiple_suites(self):
        work=self.root/'candidate';write_workspace(work,{'README.md':'A sufficiently detailed test README.','app.py':'print(1)'})
        suite=[{'name':'normal','cases':[{'id':'a','input':1,'expected':1}]},{'name':'boundary','cases':[{'id':'b','input':0,'expected':0}]}];runner=Mock();runner.run.side_effect=[{'exit_code':0,'output':'1'},{'exit_code':0,'output':'0'}]
        r=evaluate_suite(work,'fixture',['python','app.py'],suite,runner_factory=lambda _:runner);self.assertTrue(r['passed']);self.assertEqual(len(r['suites']),2)
        self.assertEqual(len(extended_tasks()),4)
    def test_release_materials(self):
        root=self.root/'materials';ev={'spec_hash':self.p['spec_hash'],'acceptance':{'checks':[{'id':'test1','passed':True}]},'holdout':None,'review':{'checks':[]},'limitations':['Fixture only']};r=build(self.p,'run',ev,root);self.assertIn('test1',(root/'TECHNICAL_REPORT.md').read_text());self.assertIn('evidence.json',(root/'PROPOSAL.md').read_text());self.assertTrue((root/'DEFENSE.md').exists())
        if r['office']=='editable drafts generated':
            from docx import Document
            from pptx import Presentation
            self.assertGreater(len(Document(root/'PROPOSAL.docx').paragraphs),0);self.assertGreater(len(Presentation(root/'PITCH.pptx').slides),0)

class ProtocolTests(unittest.TestCase):
    def test_real_sql_harness_trusted_fixture(self):
        import subprocess,sys
        from contest.protocol_eval import protocol_argv
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'query.sql').write_text('SELECT name FROM t ORDER BY name');cmd=protocol_argv('sql',['query.sql']);cmd[0]=sys.executable
            r=subprocess.run(cmd,cwd=p,input=json.dumps({'setup':"CREATE TABLE t(name); INSERT INTO t VALUES ('z'),('a');"}),capture_output=True,text=True,timeout=5)
            self.assertEqual(r.returncode,0,r.stderr);self.assertEqual(json.loads(r.stdout),[['a'],['z']])
            (p/'query.sql').write_text('DELETE FROM t');r=subprocess.run(cmd,cwd=p,input=json.dumps({'setup':'CREATE TABLE t(name)'}),capture_output=True,text=True,timeout=5);self.assertNotEqual(r.returncode,0)
    def test_real_http_harness_trusted_fixture(self):
        import subprocess,sys,socket
        from contest.protocol_eval import protocol_argv
        # Bind to known loopback test port only; no generated/untrusted code executed here.
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'app.py').write_text('from http.server import BaseHTTPRequestHandler,HTTPServer\nclass H(BaseHTTPRequestHandler):\n def do_GET(self):\n  self.send_response(200);self.end_headers();self.wfile.write(b\'{"ok":true}\')\nHTTPServer(("127.0.0.1",18080),H).serve_forever()\n');cmd=protocol_argv('http',[sys.executable,'app.py']);cmd[0]=sys.executable
            def run_case():
                return subprocess.run(cmd,cwd=p,input=json.dumps([{'method':'GET','path':'/health'}]),
                                      capture_output=True,text=True,timeout=12)
            with socket.create_server(('127.0.0.1', 18080)):
                blocked = run_case()
                self.assertNotEqual(blocked.returncode, 0)
                self.assertIn('SAITU_DIAGNOSTIC:server_not_ready', blocked.stderr)
            for _ in range(2):
                r = run_case()
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(json.loads(r.stdout), [{'status':200,'body':{'ok':True}}])
    def test_protocol_expected_stays_host_side(self):
        from contest.protocol_eval import evaluate_protocol
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'w';write_workspace(root,{'README.md':'A real test fixture with detailed instructions.','query.sql':'SELECT 1'});runner=Mock();runner.run.return_value={'exit_code':0,'output':'[[12345]]'}
            r=evaluate_protocol(root,'fixture','sql',['query.sql'],[{'id':'test','input':{'setup':'CREATE TABLE t(x)'},'expected':[[12345]]}],runner_factory=lambda _:runner)
            self.assertTrue(r['passed']);self.assertNotIn('12345',str(runner.run.call_args));self.assertEqual(runner.run.call_count,1)

class IntegrationTests(unittest.TestCase):
    def test_workbench_plan_and_watch_real_http(self):
        from contest.server import WorkbenchServer
        with tempfile.TemporaryDirectory() as d:
            s=WorkbenchServer(('127.0.0.1',0),d,start_worker=False);t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
            try:
                p=s.store.create('UI fixture',3);p=s.store.approve(p['id'],p['revision'],p['spec_hash']);base=f'http://127.0.0.1:{s.server_port}'
                def get(path):
                    with urlopen(base+path,timeout=5) as r:return r.read()
                def post(path,body,token):
                    req=Request(base+path,data=json.dumps(body).encode(),headers={'Content-Type':'application/json','X-Contest-Token':token})
                    with urlopen(req,timeout=5) as r:return json.load(r)
                self.assertIn('engineering.js',get('/engineering').decode());path='/api/projects/'+p['id']+'/plans';b={'revision':p['revision'],'tasks':[{'id':'a','goal':'test','kind':'design','depends_on':[]}]}
                with self.assertRaises(HTTPError):post(path,b,'wrong')
                plan=post(path,b,s.token);self.assertEqual(json.loads(get(path))['plans'][0]['id'],plan['id']);post('/api/v06/watch',{'url':'https://example.com/rules','role':'official'},s.token);self.assertEqual(len(json.loads(get('/api/v06/watch'))['watches']),1);self.assertEqual(json.loads(get('/api/projects/'+p['id']+'/unified'))['lifecycle']['stage'],'approved')
            finally:s.shutdown();s.server_close();t.join(2)
    def test_model_plan_is_only_draft(self):
        from contest.engineering import draft_plan
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);p=s.create('Plan',3);p=s.approve(p['id'],p['revision'],p['spec_hash']);m=Mock();m.chat_json.return_value={'tasks':[{'id':'eval','goal':'Verify','kind':'evaluation','depends_on':[]}]};r=draft_plan(s,m,p['id']);self.assertEqual(len(r['tasks']),1);self.assertEqual(Plans(s).list(p['id']),[])
    def test_best_candidate_retained_after_regression(self):
        from contest.multifile import develop
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'dev';provider=Mock();a={'README.md':'Trusted fixture instructions for use.','app.py':'print(1)'};b=dict(a,**{'app.py':'print(0)'});c=dict(a,**{'app.py':'print(2)'})
            provider.chat_json.side_effect=[{'files':a},{'files':b},{'files':c}];runner=Mock();runner.run.side_effect=[{'exit_code':0,'output':str(x)} for x in (1,0,0,0,1,2)]
            with patch('contest.multifile.DockerRunner',return_value=runner):r=develop(provider,'approved',root,'test',['python','app.py'],[{'id':'a','input':1,'expected':1},{'id':'b','input':2,'expected':2}],attempts=3)
            self.assertTrue(r['passed']);request=json.loads(provider.chat_json.call_args_list[2].args[1]);self.assertEqual(request['previous_files'],a)
