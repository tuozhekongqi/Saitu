import json
import hashlib
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch, Mock
from contest.store import Store, FlowError
from contest.model_gateway import ModelGateway, project_scope
from contest.isolated import DockerRunner, IsolationError, write_workspace, independent_acceptance
from contest.lifecycle import Lifecycle
from contest.research_compare import compare_sources
from contest.office_materials import export_office
from contest.multifile import develop

class AdvancedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.store=Store(self.root);self.g=ModelGateway(self.store)
        self.config=('api','https://example.com/v1','test','fake-secret')
        self.policy={'monthly_usd':1,'research_usd':1,'prices':[{'base':self.config[1],'model':'test','version':'fixture','input_usd_per_million':1,'output_usd_per_million':2,'max_input_tokens':4096,'max_output_tokens':100}]}
        self.msg=[{'role':'user','content':'test'}]
    def configure(self):
        (self.root/'model-budget.json').write_text(json.dumps(self.policy))
    def invoke(self,limit):
        self.assertEqual(limit,100);return {'reported_usage':{'prompt_tokens':40,'completion_tokens':20}}
    def test_policy_missing_blocks_before_call(self):
        fn=Mock();self.assertRaises(FlowError,self.g.call,self.config,self.msg,None,fn);fn.assert_not_called()
    def test_reported_zero_is_not_estimated(self):
        self.configure();r=self.g.call(self.config,self.msg,None,lambda limit:{'reported_usage':{'prompt_tokens':0,'completion_tokens':0}});self.assertEqual(r['cost_usd'],0)
    def test_settled_actual_and_limit(self):
        self.configure();r=self.g.call(self.config,self.msg,None,self.invoke);self.assertEqual(r['cost_usd'],.00008);self.assertEqual(self.g.ledger.records()[0]['actual'],80)
    def test_missing_usage_blocks_restart(self):
        self.configure();self.assertRaises(FlowError,self.g.call,self.config,self.msg,None,lambda n:{'prompt_tokens':1})
        fn=Mock();self.assertRaises(FlowError,ModelGateway(self.store).call,self.config,self.msg,None,fn);fn.assert_not_called()
    def test_transport_error_is_unknown(self):
        self.configure();self.assertRaises(TimeoutError,self.g.call,self.config,self.msg,None,Mock(side_effect=TimeoutError));self.assertEqual(self.g.ledger.records()[0]['state'],'unknown')
    def test_crash_reserved_blocks(self):
        self.g.ledger.price('x','x',1,1);self.g.ledger.reserve('p','x',1,1,100,100);self.configure();fn=Mock();self.assertRaises(FlowError,self.g.call,self.config,self.msg,None,fn);fn.assert_not_called()
    def test_project_budget(self):
        self.policy['monthly_usd']=100;self.policy['prices'][0]['input_usd_per_million']=1000;self.configure();p=self.store.create('sample',1);fn=Mock()
        with project_scope(p):self.assertRaises(FlowError,self.g.call,self.config,self.msg,None,fn)
        fn.assert_not_called()
    def test_sandbox_flags_and_no_fallback(self):
        r=DockerRunner('python@sha256:'+'a'*64);cmd=r.command('docker',self.root,'safe',['python','app.py']);self.assertIn('--network=none',cmd);self.assertIn('--cap-drop=ALL',cmd);self.assertIn('--read-only',cmd);self.assertIn('--pull=never',cmd)
        with patch('contest.isolated.shutil.which',return_value=None):self.assertRaises(IsolationError,r.run,self.root,['python'])
    def test_workspace_path_rejection(self):
        for name in ('../secret','/abs','a/../x','a\\b','.env','C:/x','a//b'):
            with self.subTest(name=name):self.assertRaises(IsolationError,write_workspace,self.root/'bad',{name:'x'})
        manifest=write_workspace(self.root/'ok',{'src/app.py':'x','README.md':'ok'});self.assertEqual(len(manifest),2)
    def test_windows_names_and_case_collisions(self):
        for files in ({'CON.txt':'x'},{'app.py.':'x'},{'Src/a.py':'x','src/A.py':'y'},{'Foo':'x','foo/bar.py':'y'}):
            with self.subTest(files=files):self.assertRaises(IsolationError,write_workspace,self.root/'bad',files)
        self.assertFalse((self.root/'bad').exists())
    def test_asset_restore_detects_corruption(self):
        l=Lifecycle(self.store);payload=b'fixture'
        with self.store.tx() as db:
            db.execute('INSERT INTO experience VALUES (?,?,?,?)',('m','p',json.dumps({'archive_hash':hashlib.sha256(payload).hexdigest()}),payload))
        self.assertEqual(l.read_asset('m'),payload)
        with self.store.tx() as db:db.execute('UPDATE experience SET archive=? WHERE manifest=?',(b'bad','m'))
        self.assertRaises(FlowError,l.read_asset,'m')
    def test_provider_actual_paid_entry_uses_gateway(self):
        from contest.provider import Provider
        self.configure();p=Provider(self.store);p.config=self.config
        with patch.object(p,'_post_chat_raw',return_value={'reported_usage':{'prompt_tokens':40,'completion_tokens':20}}) as raw:
            r=p._post_chat(self.msg,max_tokens=100);self.assertEqual(r['cost_usd'],.00008);raw.assert_called_once_with(self.msg,100,180,None,guarded=True)
        self.assertEqual(len(p.gateway.ledger.records()),1)
    def test_independent_exact_check(self):
        runner=Mock();runner.run.return_value={'exit_code':0,'output':'true'};cases=[{'id':'a','input':0,'expected':1}]
        self.assertFalse(independent_acceptance(runner,self.root,['x'],cases)['passed']);runner.run.return_value['output']='1';self.assertTrue(independent_acceptance(runner,self.root,['x'],cases)['passed'])
    def test_multifile_repair_does_not_expose_hidden_values(self):
        p=Mock();p.chat_json.side_effect=[{'files':{'app.py':'bad'}},{'files':{'app.py':'good','README.md':'ok'}}]
        runner=Mock();runner.run.side_effect=[{'exit_code':0,'output':'0'},{'exit_code':0,'output':'12345'}]
        with patch('contest.multifile.DockerRunner',return_value=runner):
            r=develop(p,'approved',self.root/'dev','image',['python','app.py'],[{'id':'a','input':'hidden-secret','expected':12345}]);self.assertTrue(r['passed']);self.assertEqual(r['attempt'],2)
        self.assertNotIn('hidden-secret',str(p.chat_json.call_args_list));self.assertNotIn('12345',str(p.chat_json.call_args_list))
    def test_lifecycle_fenced_followup(self):
        l=Lifecycle(self.store)
        with self.store.tx() as db:db.execute('INSERT INTO handoffs VALUES (?,?,?,?,?,?,?)',('h','p','m','url','prepared',None,'now'))
        k=l.schedule('h','check',time.time()-1);a=l.claim('worker');self.assertEqual(a['id'],k);self.assertIsNone(l.claim('other'))
        with self.store.tx() as db:db.execute('UPDATE followups SET expiry=0 WHERE id=?',(k,))
        b=Lifecycle(self.store).claim('worker');self.assertNotEqual(a['owner'],b['owner']);self.assertRaises(FlowError,l.finish,k,a['owner'],'stale');l.finish(k,b['owner'],'checked');self.assertEqual(l.followups()[0]['state'],'done')
    def test_manual_receipt_no_success_claim(self):
        l=Lifecycle(self.store)
        with self.store.tx() as db:db.execute('INSERT INTO handoffs VALUES (?,?,?,?,?,?,?)',('h','p','m','url','prepared',None,'now'))
        self.assertRaises(FlowError,l.mark_manual,'h','submitted','fake');self.assertEqual(l.mark_manual('h','receipt_reported','user report')['state'],'receipt_reported')
    def test_research_evidence_and_unavailable(self):
        reader=Mock(side_effect=[{'text':'rule','title':'title'},OSError()]);r=compare_sources([{'role':'official','url':'https://example.com/r'},{'role':'competitor','url':'https://example.com/c'}],reader)
        self.assertIn('authority not yet confirmed',r['sources'][0]['status']);self.assertEqual(r['sources'][1]['status'],'unavailable')
    def test_real_office_files_open(self):
        try:from docx import Document;from pptx import Presentation
        except ImportError:self.skipTest('optional office libraries missing')
        p={'title':'样本','spec_hash':'hash','proposal':{'description':'目标','requirements':['功能']},'attempts':[]};r={'checks':[{'name':'domain:x','detail':'真实样本','passed':True}]};out=self.root/'materials'
        export_office(p,'attempt',r,out);self.assertIn('样本',Document(out/'PROPOSAL.docx').paragraphs[0].text);self.assertEqual(len(Presentation(out/'PITCH.pptx').slides),7)
