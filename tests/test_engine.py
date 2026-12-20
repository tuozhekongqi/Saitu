import json
from pathlib import Path
import tempfile
import subprocess
import sys
import time
import unittest

from contest.engine import Engine, sha
from contest.executor import ClaudeExecutor, MODEL, atomic_json, extract_files
from contest.store import Store, FlowError


def response(number=1):
    return {'is_error':False,'total_cost_usd':0.12,'modelUsage':{MODEL:{}},
            'result':json.dumps({'files':{'index.html':f'<p>UNIT TEST FIXTURE {number}</p>','README.md':'Synthetic unit fixture. Not real model output.'}})}


class FakeExecutor:
    read_response=staticmethod(ClaudeExecutor.read_response)
    def __init__(self,values=None):self.calls=[];self.values=values or [response()]
    def generate(self,directory,feedback=None,previous=None):
        self.calls.append({'feedback':feedback,'previous':previous})
        r=self.values[min(len(self.calls)-1,len(self.values)-1)]
        if isinstance(r,Exception):raise r
        atomic_json(Path(directory)/'model-response.json',r)
        return r


class FakeVerifier:
    def __init__(self,results=(True,)):self.results=results;self.calls=0
    def verify(self,source,output):
        value=self.results[min(self.calls,len(self.results)-1)];self.calls+=1
        r={'passed':value,'checks':[{'name':'unit-fixture-check','passed':value,'detail':'synthetic unit assertion'}],
           'screenshots':[],'evidence_kind':'unit-test-fixture','input_hashes':{n:sha(Path(source)/n) for n in ('index.html','README.md')}}
        atomic_json(Path(output)/'validation.json',r);return r


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='contest-engine-test-');self.addCleanup(self.temp.cleanup)
        self.store=Store(self.temp.name);p=self.store.create()
        p=self.store.approve(p['id'],p['revision'],p['spec_hash']);self.pid=p['id']
        self.store.start(p['id'],p['revision'])

    def execute(self,executor=None,verifier=None):
        e=Engine(self.store,executor or FakeExecutor(),verifier or FakeVerifier())
        j=self.store.claim(e.owner);e.run_job(j)
        return e,self.store.get(self.pid)

    def test_success_requires_independent_report_and_retains_cost(self):
        e,p=self.execute()
        self.assertEqual(p['phase'],'ready');self.assertEqual(p['spent'],.12)
        self.assertEqual(p['artifact']['validation']['evidence_kind'],'unit-test-fixture')
        e.verified_artifact(self.pid)
        self.assertFalse(p['artifact']['accepted'])

    def test_failed_independent_validation_triggers_targeted_repair(self):
        model=FakeExecutor([response(1),response(2)]);verifier=FakeVerifier([False,True])
        e,p=self.execute(model,verifier)
        self.assertEqual(p['phase'],'ready');self.assertEqual(len(model.calls),2)
        self.assertFalse(model.calls[1]['feedback']['passed']);self.assertIn('FIXTURE 1',model.calls[1]['previous']['index.html'])
        self.assertEqual([a['status'] for a in p['attempts']],['failed','passed'])
        self.assertEqual(p['spent'],.24)

    def test_identical_failed_candidate_stops_loop(self):
        model=FakeExecutor();e,p=self.execute(model,FakeVerifier([False]))
        self.assertEqual(p['phase'],'blocked');self.assertEqual(len(model.calls),2)
        self.assertIn('相同',p['last_error'])

    def test_self_reported_success_does_not_override_verifier(self):
        r=response();r['passed']=True
        model=FakeExecutor([r,response(2),response(3)]);e,p=self.execute(model,FakeVerifier([False]))
        self.assertEqual(p['phase'],'blocked');self.assertIsNone(p['artifact'])
        self.assertEqual(len(model.calls),3)

    def test_wrong_model_does_not_become_deliverable(self):
        r=response();r['modelUsage']={'wrong-model':{}}
        e,p=self.execute(FakeExecutor([r]))
        self.assertEqual(p['phase'],'blocked');self.assertEqual(p['spent'],.12)
        self.assertIsNone(p['artifact'])

    def test_unknown_model_response_preserves_budget_and_stops(self):
        model=FakeExecutor([FlowError('NETWORK','transport lost')]);e,p=self.execute(model)
        self.assertEqual(p['phase'],'blocked');self.assertEqual(p['unknown'],1)
        self.assertEqual(len(model.calls),1)

    def test_late_complete_response_can_be_reconciled_without_regeneration(self):
        model=FakeExecutor([FlowError('NETWORK','transport lost')]);e,p=self.execute(model)
        aid=p['job']['attempt_id']
        atomic_json(e.attempt_dir(self.pid,aid)/'model-response.json',response())
        p=e.recover_response(self.pid)
        self.assertEqual(p['unknown'],0);self.assertEqual(p['spent'],.12)
        self.store.start(self.pid,p['revision']);e.run_job(self.store.claim(e.owner))
        self.assertEqual(len(model.calls),1)
        self.assertEqual(self.store.get(self.pid)['phase'],'ready')

    def test_reconciliation_cannot_erase_uncertain_call_without_response(self):
        e,p=self.execute(FakeExecutor([FlowError('NETWORK','transport lost')]))
        with self.assertRaises(FlowError):e.recover_response(self.pid)
        self.assertEqual(self.store.get(self.pid)['unknown'],1)

    def test_recovered_complete_response_does_not_call_model_again(self):
        e=Engine(self.store,FakeExecutor(),FakeVerifier());j=self.store.claim(e.owner)
        a=self.store.reserve(j['id'],e.owner)
        atomic_json(Path(self.temp.name)/a['response_path'],response())
        with self.store.tx() as db:db.execute('UPDATE jobs SET lease_until=0')
        resumed=Engine(Store(self.temp.name),FakeExecutor(),FakeVerifier());j=resumed.store.claim(resumed.owner)
        resumed.run_job(j)
        self.assertEqual(resumed.executor.calls,[])
        self.assertEqual(resumed.store.get(self.pid)['phase'],'ready')

    def test_hard_process_exit_after_response_recovers_without_new_charge(self):
        code='''import os,sys,json
from pathlib import Path
from contest.store import Store
from contest.executor import atomic_json
s=Store(sys.argv[1]);j=s.claim('crash-fixture',lease=.1);a=s.reserve(j['id'],'crash-fixture')
atomic_json(Path(sys.argv[1])/a['response_path'],json.loads(sys.argv[2]))
os._exit(17)
'''
        result=subprocess.run([sys.executable,'-c',code,self.temp.name,json.dumps(response())],capture_output=True,timeout=10)
        self.assertEqual(result.returncode,17,result.stderr)
        time.sleep(.12)
        model=FakeExecutor();e=Engine(Store(self.temp.name),model,FakeVerifier())
        j=e.store.claim(e.owner);self.assertIsNotNone(j);e.run_job(j)
        self.assertEqual(model.calls,[])
        p=e.store.get(self.pid);self.assertEqual(p['phase'],'ready');self.assertEqual(p['spent'],.12)

    def test_cancel_recovered_call_settles_existing_response(self):
        e=Engine(self.store,FakeExecutor(),FakeVerifier());j=self.store.claim(e.owner);a=self.store.reserve(j['id'],e.owner)
        atomic_json(Path(self.temp.name)/a['response_path'],response())
        p=self.store.get(self.pid);self.store.cancel(self.pid,p['revision'])
        e.run_job(j);p=self.store.get(self.pid)
        self.assertEqual(p['phase'],'cancelled');self.assertEqual(p['spent'],.12);self.assertEqual(p['reserved'],0)

    def test_cancel_recovered_incomplete_call_marks_unknown(self):
        e=Engine(self.store,FakeExecutor(),FakeVerifier());j=self.store.claim(e.owner);self.store.reserve(j['id'],e.owner)
        p=self.store.get(self.pid);self.store.cancel(self.pid,p['revision']);e.run_job(j);p=self.store.get(self.pid)
        self.assertEqual(p['phase'],'cancelled');self.assertEqual(p['unknown'],1)

    def test_source_tampering_invalidates_delivery(self):
        e,p=self.execute();base=e.attempt_dir(self.pid,p['artifact']['attempt_id'])
        (base/'source/index.html').write_text('changed',encoding='utf-8')
        with self.assertRaises(FlowError):e.verified_artifact(self.pid)

    def test_zip_tampering_invalidates_delivery(self):
        e,p=self.execute();base=e.attempt_dir(self.pid,p['artifact']['attempt_id'])
        (base/'delivery.zip').write_bytes(b'corrupt')
        with self.assertRaises(FlowError):e.verified_artifact(self.pid)

    def test_final_approval_is_bound_to_manifest(self):
        e,p=self.execute()
        with self.assertRaises(FlowError):self.store.accept(self.pid,p['revision'],'old')
        p=self.store.accept(self.pid,p['revision'],p['artifact']['manifest_hash'])
        self.assertEqual(p['phase'],'accepted');self.assertTrue(p['artifact']['accepted'])

    def test_report_with_wrong_source_hash_cannot_pass(self):
        class BadVerifier(FakeVerifier):
            def verify(self,source,output):
                r=super().verify(source,output);r['input_hashes']['index.html']='wrong';return r
        e,p=self.execute(verifier=BadVerifier())
        self.assertEqual(p['phase'],'blocked');self.assertIsNone(p['artifact'])

    def test_conflicting_report_cannot_pass(self):
        class BadVerifier(FakeVerifier):
            def verify(self,source,output):
                r=super().verify(source,output);r['checks'][0]['passed']=False;return r
        e,p=self.execute(verifier=BadVerifier())
        self.assertEqual(p['phase'],'blocked');self.assertIsNone(p['artifact'])

    def test_paths_outside_allowed_file_set_rejected(self):
        r=response();r['result']=json.dumps({'files':{'../secret':'bad','index.html':'x','README.md':'x'}})
        with self.assertRaises(FlowError):extract_files(r)
