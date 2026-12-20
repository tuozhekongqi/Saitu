import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import Mock,patch
from contest.incremental import apply_edits,sha,develop_increment
from contest.isolated import IsolationError,validate_cases
from contest.bench import tasks,evaluate
from contest.strategic import evidence_index,compare_options,retrieve_assets
from contest.budget_ledger import BudgetLedger,BudgetError
from contest.external_agent import commands,run_worker,prepare
from contest.store import Store,digest,FlowError
from contest.provider import Provider
from contest.p0_workflow import P0Workflow

class V05Tests(unittest.TestCase):
    def test_atomic_edits_and_stale(self):
        files={'a.py':'old','b.py':'same'}
        result=apply_edits(files,{'edits':[{'op':'write','path':'a.py','before_sha256':sha('old'),'text':'new'}]})
        self.assertEqual(result,{'a.py':'new','b.py':'same'});self.assertEqual(files['a.py'],'old')
        with self.assertRaises(IsolationError):apply_edits(result,{'edits':[{'op':'delete','path':'a.py','before_sha256':sha('old')}]})
    def test_path_and_case_collision(self):
        for name in ('../escape','B.py','.env','b.py/x'):
            with self.subTest(name=name),self.assertRaises(IsolationError):apply_edits({'b.py':'x'},{'edits':[{'op':'write','path':name,'before_sha256':None,'text':'x'}]})
    def test_read_then_edit_and_gate(self):
        p=Mock();p.chat_json.side_effect=[{'read':['a.py']},{'edits':[{'op':'write','path':'a.py','before_sha256':sha('old'),'text':'new'}]}];gate=Mock()
        f,_=develop_increment(p,'approved',{'a.py':'old'},'failed',['python','a.py'],gate)
        self.assertEqual(f,{'a.py':'new'});self.assertEqual(gate.call_count,4)
    def test_read_limit(self):
        p=Mock();p.chat_json.return_value={'read':['a.py']}
        with self.assertRaises(IsolationError):develop_increment(p,'approved',{'a.py':'old'},'',[],None)
        self.assertEqual(p.chat_json.call_count,4)
    def test_bench_catalog(self):
        ts=list(tasks());self.assertEqual(len(ts),30);self.assertEqual(len({t['id'] for t in ts}),30)
        self.assertEqual(set(Counter(t['category'] for t in ts).values()),{6})
        for t in ts:validate_cases(t['cases'])
    def test_bench_harness_exact_and_no_host(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'README.md').write_text('Read JSON from standard input.');(p/'app.py').write_text('print(1)')
            runner=Mock();runner.run.side_effect=[{'exit_code':0,'output':'6'},{'exit_code':0,'output':'0'},{'exit_code':0,'output':'4'}]
            r=evaluate('interval-union',p,'image',['python','app.py'],runner_factory=lambda _:runner)
            self.assertTrue(r['passed']);self.assertEqual(runner.run.call_count,3)
    def test_external_ledger_shared_cap(self):
        with tempfile.TemporaryDirectory() as d:
            l=BudgetLedger(Path(d)/'calls');l.price('v','m',1000000,1000000);k=l.reserve_external('p','codex',50,100,100)
            with self.assertRaises(BudgetError):l.reserve('p','v',1,1,100,100,exclusive=True)
            with self.assertRaises(BudgetError):l.settle(k,0,0)
            self.assertEqual(l.settle_external(k,60,'invoice ref')['overrun'],True)
            self.assertEqual(l.records()[0]['actual'],60)
            with self.assertRaises(BudgetError):l.reserve_external('p','claude',41,100,100)
    def test_external_cli_fail_closed(self):
        job={'id':'a'*32,'engine':'codex','cap_micro_usd':100,'proposal':{}};job['basis']=digest(job)
        with self.assertRaises(IsolationError):run_worker(job,'unused')
        self.assertIn('workspace-write',commands('codex','codex','prompt',100))
        self.assertIn('--strict-mcp-config',commands('claude','claude','prompt',100))
    def test_research_missing_evidence(self):
        report={'sources':[{'role':'official','url':'https://example.com','snapshot_hash':'a','text':'rule\nsource'}]};self.assertEqual(len(evidence_index(report)),2)
        def option(name,ref):return {'name':name,'dimensions':{k:{'score':4,'reason':'draft','evidence_ids':[ref]} for k in ('innovation','feasibility','fit','cost_efficiency')}}
        r=compare_options(report,[option('missing','invalid'),option('valid','1')]);self.assertEqual(r['options'][0]['score'],80);self.assertIsNone(r['options'][1]['score']);self.assertIn('competitor',r['missing_source_roles'])
    def test_asset_retrieval_checks_integrity(self):
        l=Mock();l.assets.return_value=[{'manifest_hash':'a','title':'表格识别'},{'manifest_hash':'b','title':'表格识别'}];l.read_asset.side_effect=[b'valid',FlowError('INTEGRITY','bad')]
        self.assertEqual([x['manifest_hash'] for x in retrieve_assets(l,'表格')],['a'])
    def test_incremental_in_p0(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);p=s.create('sample',3);p=s.approve(p['id'],p['revision'],p['spec_hash']);provider=Provider(s);provider.config=('local','http://localhost:11434/v1','local','');w=P0Workflow(s,provider)
            c={'image':'python@sha256:'+'a'*64,'argv':['python','app.py'],'cases':[{'id':'a','input':'PRIVATE_CASE','expected':78123}],'strategy':'incremental','task_type':'algorithm'}
            r=w.prepare(p['id'],p['revision'],c);w.start(p['id'],r['id'],r['basis']);owned=w.claim();runner=Mock();runner.run.side_effect=[{'exit_code':0,'output':'1'},{'exit_code':0,'output':'78123'}]
            replies=[{'edits':[{'op':'write','path':'app.py','before_sha256':None,'text':'print(1)'},{'op':'write','path':'README.md','before_sha256':None,'text':'A real usage document for the sample.'}]},{'edits':[{'op':'write','path':'app.py','before_sha256':sha('print(1)'),'text':'print(2)'}]}]
            with patch('contest.p0_workflow.DockerRunner',return_value=runner),patch('contest.multifile.DockerRunner',return_value=runner),patch.object(provider,'chat_json',side_effect=replies) as gen:
                w.execute(owned)
            run=w.get(p['id'],r['id']);self.assertEqual(run['state'],'ready',run.get('error'));self.assertEqual(run['result']['evidence']['strategy'],'incremental');self.assertNotIn('PRIVATE_CASE',str(gen.call_args_list));self.assertNotIn('78123',str(gen.call_args_list));self.assertEqual(w.task_stats(provider.config[1],'algorithm'),{'local':(2,1)})
    def test_external_candidate_in_p0(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);p=s.create('sample',3);p=s.approve(p['id'],p['revision'],p['spec_hash']);provider=Provider(s);w=P0Workflow(s,provider)
            (s.root/'model-budget.json').write_text(json.dumps({'monthly_usd':10}))
            job=prepare(s,provider.gateway.ledger,p['id'],'codex',1)
            with self.assertRaises(FlowError):s.start(p['id'],p['revision'])
            with self.assertRaises(FlowError):s.delete(p['id'])
            files={'app.py':'print(1)','README.md':'A real usage document for the sample.'};candidate={'job':job['id'],'basis':job['basis'],'files':files,'manifest':{k:sha(v) for k,v in files.items()}}
            c={'image':'python@sha256:'+'a'*64,'argv':['python','app.py'],'cases':[{'id':'a','input':0,'expected':1}],'attempts':1,'strategy':'external','candidate':candidate}
            with self.assertRaises(FlowError):w.prepare(p['id'],p['revision'],c)
            provider.gateway.ledger.settle_external(job['id'],100000,'operator billing ref')
            r=w.prepare(p['id'],p['revision'],c);w.start(p['id'],r['id'],r['basis']);owned=w.claim();runner=Mock();runner.run.return_value={'exit_code':0,'output':'1'}
            with patch('contest.p0_workflow.DockerRunner',return_value=runner),patch.object(provider,'chat_json') as gen:w.execute(owned);gen.assert_not_called()
            result=w.get(p['id'],r['id']);self.assertEqual(result['state'],'ready',result.get('error'));self.assertEqual(result['result']['evidence']['external_job'],job['id'])
            from contest.lifecycle import Lifecycle
            from contest.unified import summary,archive_release
            lifecycle=Lifecycle(s)
            with self.assertRaises(FlowError):archive_release(lifecycle,w,p['id'],r['id'])
            w.accept(p['id'],r['id'],result['result']['archive_sha256'])
            asset=archive_release(lifecycle,w,p['id'],r['id']);self.assertEqual(asset['kind'],'multifile');self.assertEqual(lifecycle.read_asset(asset['manifest_hash']),w.download(p['id'],r['id']))
            info=summary(s,w,p['id']);self.assertEqual(info['current_multifile_release']['id'],r['id']);self.assertEqual(info['budget']['gateway_settled_usd'],0.1)

    def test_external_worker_process_and_replay_guard(self):
        import os
        if os.name!='posix':self.skipTest('dedicated worker is POSIX only')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);exe=root/'fake-codex';exe.write_text('#!/usr/bin/env python3\nfrom pathlib import Path\nPath("app.py").write_text("print(1)")\nPath("README.md").write_text("Trusted synthetic process adapter test.")\nprint("{}")\n');exe.chmod(0o700)
            job={'id':'a'*32,'engine':'codex','cap_micro_usd':1000000,'proposal':{'title':'fixture'}};job['basis']=digest(job)
            with patch('contest.external_agent.shutil.which',return_value=str(exe)):
                out=run_worker(job,root/'result',confirm_isolated_worker=True,confirm_provider_cap=True,state_dir=root/'state')
                self.assertEqual(out['state'],'candidate_unverified');candidate=json.loads((root/'result'/'candidate.json').read_text())
                self.assertEqual(candidate['manifest'],{k:sha(v) for k,v in candidate['files'].items()})
                with self.assertRaises(IsolationError):run_worker(job,root/'duplicate',confirm_isolated_worker=True,confirm_provider_cap=True,state_dir=root/'state')
