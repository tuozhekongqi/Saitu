import json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from contest.collaboration import merge,scopes,develop_scoped
from contest.incremental import sha
from contest.isolated import IsolationError
from contest.store import Store,digest,FlowError
from contest.provider import Provider
from contest.p0_router import RoutedProvider,cross_provider_candidates
from contest.p0_workflow import P0Workflow,contract

S=[{'id':'logic','goal':'sum function','paths':['logic.py']},{'id':'entry','goal':'entrypoint and README','paths':['app.py','README.md']}]
BASE={'logic.py':'old','app.py':'old','README.md':'Trusted example documentation.'}
IMAGE='python@sha256:'+'a'*64

def proposal(base,edits):return {'base':digest({k:sha(v) for k,v in base.items()}),'edits':edits}
def write(base,path,text):return {'op':'write','path':path,'before_sha256':sha(base[path]) if path in base else None,'text':text}

class CollaborationTests(unittest.TestCase):
    def test_disjoint_merge(self):
        result,receipt=merge(BASE,S,{'logic':proposal(BASE,[write(BASE,'logic.py','new')]),'entry':proposal(BASE,[write(BASE,'app.py','new')])})
        self.assertEqual(result['README.md'],BASE['README.md']);self.assertEqual(len(receipt['changes']),2);self.assertEqual(BASE['app.py'],'old')
    def test_cross_scope_stale_and_overlap(self):
        for p in ({'logic':proposal(BASE,[write(BASE,'app.py','bad')]),'entry':proposal(BASE,[])},{'logic':{'base':'bad','edits':[]},'entry':proposal(BASE,[])}):
            with self.assertRaises(IsolationError):merge(BASE,S,p)
        with self.assertRaises(IsolationError):scopes([S[0],dict(S[1],paths=['LOGIC.py'])])
        with self.assertRaises(IsolationError):scopes([dict(S[0],paths=['lib/A.py']),dict(S[1],paths=['LIB/B.py'])])
    def test_stale_file_hash_rejected(self):
        e=write(BASE,'logic.py','new');e['before_sha256']=None
        with self.assertRaises(IsolationError):merge(BASE,S,{'logic':proposal(BASE,[e]),'entry':proposal(BASE,[])})
    def test_p0_scoped_integration(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(d);p=store.create('collab test',3);p=store.approve(p['id'],p['revision'],p['spec_hash']);provider=Provider(store);w=P0Workflow(store,provider)
            provider.config=('api','https://example.com/v1','m','test')
            (store.root/'model-budget.json').write_text(json.dumps({'monthly_usd':5,'research_usd':1,'prices':[{'base':provider.config[1],'model':'m','version':'test','max_input_tokens':65536,'max_output_tokens':1000,'input_usd_per_million':1,'output_usd_per_million':1}]}))
            c={'image':IMAGE,'argv':['python','app.py'],'strategy':'collaborative','scopes':S,'attempts':1,'cases':[{'id':'a','input':'PRIVATE_INPUT','expected':3}],'holdout_cases':[{'id':'b','input':'PRIVATE_HOLDOUT','expected':4}]}
            r=w.prepare(p['id'],p['revision'],c);w.start(p['id'],r['id'],r['basis']);owned=w.claim();runner=Mock();runner.run.side_effect=[{'exit_code':0,'output':'3'},{'exit_code':0,'output':'4'}]
            with patch('contest.p0_workflow.DockerRunner',return_value=runner),patch('contest.multifile.DockerRunner',return_value=runner),patch.object(provider,'chat_json',side_effect=[{'edits':[write({},'logic.py','def solve(x): return x')]},{'edits':[write({},'app.py','print(3)'),write({},'README.md','Trusted usage documentation.')]}]) as m:
                w.execute(owned)
            result=w.get(p['id'],r['id']);self.assertEqual(result['state'],'ready',result['error']);self.assertEqual(len(result['result']['evidence']['iterations'][0]['collaboration']['proposals']),2);self.assertNotIn('PRIVATE_INPUT',str(m.call_args_list));self.assertNotIn('PRIVATE_HOLDOUT',str(m.call_args_list))
            from contest.unified import summary
            w.accept(p['id'],r['id'],result['result']['archive_sha256']);self.assertEqual(summary(store,w,p['id'])['selected_release']['run'],r['id'])
            with self.assertRaises(FlowError) as err:store.start(p['id'],p['revision'])
            self.assertEqual(err.exception.code,'RELEASE_SELECTED');store.update_idea(p['id'],'new revision','new requirement');self.assertFalse(w.get(p['id'],r['id'])['active_release']);self.assertIsNone(summary(store,w,p['id'])['selected_release'])
    def test_contract_requires_holdout(self):
        with self.assertRaises(FlowError):contract({'image':IMAGE,'argv':['python','app.py'],'strategy':'collaborative','scopes':S,'cases':[{'id':'a','input':1,'expected':1}]})

class RoutingTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.store=Store(t.name);self.p=Provider(self.store);self.p.config=('api','https://old.example/v1','original','original-key');self.profiles=[{'base':'https://a.example/v1','model':'m','key_env':'SAITU_PROVIDER_A'},{'base':'https://b.example/v1','model':'m','key_env':'SAITU_PROVIDER_B'}];self.save()
    def save(self):
        (self.store.root/'model-budget.json').write_text(json.dumps({'monthly_usd':5,'research_usd':1,'routing':{'profiles':self.profiles},'prices':[dict(base=x['base'],model=x['model'],version='test',max_input_tokens=4096,max_output_tokens=100,input_usd_per_million=1,output_usd_per_million=1) for x in self.profiles]}))
    def test_credentials_stats_and_shared_gateway(self):
        with patch.dict(os.environ,{'SAITU_PROVIDER_A':'key-a','SAITU_PROVIDER_B':'key-b'}):
            client,r=cross_provider_candidates(self.p,'complex',lambda base:{'m':(10,10 if 'b.example' in base else 0)},100,1)
        self.assertEqual(client.config,('api','https://b.example/v1','m','key-b'));self.assertIs(client.gateway,self.p.gateway);self.assertEqual(self.p.config[3],'original-key');self.assertNotIn('key-b',str(r))
    def test_shared_env_and_missing_keys_fail_closed(self):
        self.profiles[1]['key_env']='SAITU_PROVIDER_A';self.save()
        with patch.dict(os.environ,{'SAITU_PROVIDER_A':'key-a'}),self.assertRaises(FlowError):cross_provider_candidates(self.p,'complex',lambda _: {},100,1)
    def test_real_gateway_settlement_with_stub_transport(self):
        observed=[]
        def transport(client,messages,limit,timeout,thinking,guarded=False):
            observed.append((client.config,limit,guarded));return {'content':'{"ok":true}','reported_usage':{'prompt_tokens':4,'completion_tokens':2},'model':client.config[2]}
        with patch.dict(os.environ,{'SAITU_PROVIDER_A':'key-a','SAITU_PROVIDER_B':'key-b'}),patch.object(Provider,'_post_chat_raw',autospec=True,side_effect=transport):
            route=RoutedProvider(self.p,'complex',lambda base=None:{'m':(10,10 if base and 'b.example' in base else 0)},lambda:1,lambda _:None);r=route.chat_json('sys','user')
        self.assertTrue(r['ok']);self.assertEqual(observed,[(('api','https://b.example/v1','m','key-b'),100,True)]);ledger=self.p.gateway.ledger.records();self.assertEqual(len(ledger),1);self.assertEqual(ledger[0]['state'],'settled');self.assertEqual(ledger[0]['actual'],6)
    def test_no_fallback_after_failure(self):
        with patch.dict(os.environ,{'SAITU_PROVIDER_A':'key-a','SAITU_PROVIDER_B':'key-b'}),patch.object(Provider,'chat_json',side_effect=FlowError('COST_UNKNOWN','unknown')) as call:
            router=RoutedProvider(self.p,'complex',lambda base=None:{},lambda:1,lambda _:None)
            with self.assertRaises(FlowError):router.chat_json('sys','user')
            self.assertEqual(call.call_count,1)

class ResearchTests(unittest.TestCase):
    def fixture(self):
        texts=[('official','Official rule: use permitted data.'),('competitor','Existing solution: fast import.')]
        return {'sources':[{'role':role,'url':'https://example.com/'+role,'snapshot_hash':digest(text),'text':text,'status':'snapshot retrieved; authority not confirmed'} for role,text in texts]}
    def response(self):
        def option(name,fit):return {'name':name,'dimensions':{k:{'score':3,'reason':'draft inference','evidence_ids':[fit if k=='fit' else '2']} for k in ('innovation','feasibility','fit','cost_efficiency')}}
        return {'claims':[{'statement':'Data must be permitted','evidence_id':'1','quote':'use permitted data'}],'options':[option('a','1'),option('b','2')],'gaps':[]}
    def test_exact_quote_and_official_role(self):
        from contest.research_draft import draft
        p=Mock();p.chat_json.return_value=self.response();r=draft(p,self.fixture(),'contest goal');self.assertEqual(r['claims'][0]['source']['line'],1);self.assertIsNotNone(r['comparison']['options'][0]['score']);self.assertIsNone(r['comparison']['options'][1]['score'])
    def test_fake_quote_and_stale_source(self):
        from contest.research_draft import draft
        p=Mock();bad=self.response();bad['claims'][0]['quote']='invented';p.chat_json.return_value=bad
        with self.assertRaises(ValueError):draft(p,self.fixture(),'goal')
        report=self.fixture();report['sources'][0]['status']='snapshot retrieved; latest check failed'
        with self.assertRaises(FlowError):draft(p,report,'goal')
        self.assertEqual(p.chat_json.call_count,1)

class ProvenanceTests(unittest.TestCase):
    def test_dispatched_candidate_cannot_be_swapped(self):
        from contest.external_agent import prepare
        from contest.dispatch import Dispatch
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);p=s.create('candidate',3);p=s.approve(p['id'],p['revision'],p['spec_hash']);provider=Provider(s);w=P0Workflow(s,provider);dispatch=Dispatch(s,provider.gateway.ledger)
            (s.root/'model-budget.json').write_text(json.dumps({'monthly_usd':10}));job=prepare(s,dispatch.ledger,p['id'],'codex',1);dispatch.enqueue(job['id']);node=dispatch.register('node','codex');a=dispatch.claim('node',node['token'])
            files={'app.py':'print(1)','README.md':'Trusted candidate documentation.'};candidate={'job':job['id'],'basis':job['basis'],'files':files,'manifest':{k:sha(v) for k,v in files.items()}}
            dispatch.finish('node',node['token'],job['id'],a['fence'],candidate);dispatch.ledger.settle_external(job['id'],1000,'verified invoice fixture')
            c={'image':IMAGE,'argv':['python','app.py'],'strategy':'external','attempts':1,'cases':[{'id':'a','input':0,'expected':1}],'candidate':candidate};w.prepare(p['id'],p['revision'],c)
            changed=dict(files,**{'app.py':'print(2)'});other=dict(candidate,files=changed,manifest={k:sha(v) for k,v in changed.items()})
            with self.assertRaises(FlowError):w.prepare(p['id'],p['revision'],dict(c,candidate=other))
    def test_live_bench_docker_required_before_project_creation(self):
        from scripts.live_bench import run,ROOT
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);p=Provider(s)
            with patch('scripts.live_bench.DockerRunner') as r:
                r.return_value.preflight.side_effect=IsolationError('no docker')
                with self.assertRaises(IsolationError):run(s,p,ROOT/'examples/bench_projects/score-audit.json',IMAGE,2)
            self.assertEqual(s.list(),[])
    def test_live_bench_full_workflow_fixture(self):
        from scripts.live_bench import run,ROOT
        with tempfile.TemporaryDirectory() as d:
            s=Store(d);p=Provider(s);p.config=('api','https://api.deepseek.com/v1','deepseek-flash','test')
            (s.root/'model-budget.json').write_text(json.dumps({'monthly_usd':5,'research_usd':1,'prices':[{'base':p.config[1],'model':p.config[2],'version':'test','max_input_tokens':65536,'max_output_tokens':1000,'input_usd_per_million':1,'output_usd_per_million':1}]}))
            runner=Mock();runner.run.side_effect=[{'exit_code':0,'output':json.dumps(x)} for x in [[['A',5],['B',5]],[],[['B',4]],[['B',4],['A',3]]]]
            with patch('scripts.live_bench.DockerRunner',return_value=runner),patch('contest.p0_workflow.DockerRunner',return_value=runner),patch('contest.multifile.DockerRunner',return_value=runner),patch.object(p,'chat_json',return_value={'edits':[write({},'query.sql','SELECT team FROM submissions'),write({},'README.md','Trusted benchmark fixture README.')]}):
                result=run(s,p,ROOT/'examples/bench_projects/score-audit.json',IMAGE,2)
            self.assertTrue(result['candidate_ready'],result);self.assertTrue(result['first_pass']);self.assertTrue(result['holdout_pass']);self.assertEqual(result['attempts'],1);self.assertEqual(len(result['routes']),1)

if __name__=='__main__':unittest.main()
