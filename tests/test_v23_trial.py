"""Scripted responses exercise checkpoint persistence. No model or container is invoked."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from contest.p0_router import RoutedProvider
from contest.p0_workflow import P0Workflow
from contest.provider import Provider
from contest.store import FlowError, Store


def action(op, match='', text=''):
    return dict(op=op,path='app.py',match=match,text=text)


class TrialRecovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.provider = Provider(self.store,load_environment=False)
        self.w = P0Workflow(self.store,self.provider)
        p = self.store.create('Workspace checkpoint fixture',1)
        self.pid = p['id']
        approved = self.store.approve(self.pid,p['revision'],p['spec_hash'])
        spec = dict(image='python@sha256:'+'a'*64,argv=['python','app.py'],strategy='workspace',
                    starter={'app.py':'print(1)\n','README.md':'Read the input and print a result with python app.py.'},
                    task_type='repair',cases=[dict(id='sample',input=1,expected=3)],attempts=2)
        run = self.w.prepare(self.pid,approved['revision'],spec)
        self.rid,self.basis = run['id'],run['basis']
        self.w.start(self.pid,self.rid,self.basis)
        self.prompts = []
        self.runner = Mock()
        def run_fixture(root,argv,*args,**kwargs):
            if '-I' in argv:
                return dict(exit_code=0,output='{}')
            actual = (Path(root)/'app.py').read_text(encoding='utf-8')
            return dict(exit_code=0,output={'print(1)\n':'1','print(2)\n':'2','print(3)\n':'3'}[actual])
        self.runner.run.side_effect = run_fixture

    def run_step(self, *actions, pause=True, reject_first=False):
        owner = self.w.claim(run_id=self.rid)
        self.root = self.w._root(owner)
        if pause and not reject_first:
            self.w.pause(self.pid,self.rid)
        def respond(router,system,prompt,**options):
            self.prompts.append((json.loads(prompt),list(router.call_ids)))
            uid = 'test-%d' % len(self.prompts)
            router.on_route(dict(invocation=uid,candidate_attempt=router.candidate,stage='repair',
                                 base='fixture',model='scripted',input_bound=100,output_limit=100))
            router.call_ids.append(uid)
            router.calls += 1
            if reject_first:
                if router.candidate==1:
                    return dict(actions=[action('replace','1','2')])
                self.w.pause(self.pid,self.rid)
            return dict(actions=list(actions))
        with patch('contest.p0_workflow.DockerRunner',return_value=self.runner), \
             patch('contest.multifile.DockerRunner',return_value=self.runner), \
             patch.object(RoutedProvider,'chat_json',new=respond):
            self.w.execute(owner)
        result = self.w.list(self.pid)[0]
        if pause:
            self.assertEqual(result['state'],'blocked',result.get('error'))
            self.assertTrue(result['recovery_needs_model'],result.get('error'))
            self.assertTrue(result['recovery_available'],result.get('error'))
        return result

    def resume(self):
        self.w = P0Workflow(self.store,self.provider)
        with self.assertRaises(FlowError) as caught:
            self.w.recover(self.pid,self.rid,self.basis)
        self.assertEqual(caught.exception.code,'MODEL_CONFIRMATION')
        self.w.recover(self.pid,self.rid,self.basis,allow_model=True)

    def test_two_interruptions_keep_edits_and_call_count(self):
        self.run_step(action('replace','1','2'),action('check'))
        self.resume()
        self.run_step(action('replace','2','3'),action('check'))
        self.resume()
        result = self.run_step(action('finish'),pause=False)
        self.assertEqual(result['state'],'ready',result.get('error'))
        self.assertFalse(result.get('stage_snapshot'))
        self.assertEqual([p[1] for p in self.prompts],[[],['test-1'],['test-1','test-2']])
        self.assertEqual([len(p[0]['tools']) for p in self.prompts],[0,1,2])
        self.assertIn('print(2)',str(self.prompts[1][0]['inspected']))
        self.assertEqual((self.root/'attempt-1'/'app.py').read_text(),'print(3)\n')
        self.assertEqual((self.root/'original'/'app.py').read_text(),'print(1)\n')

    def test_tamper_blocks_before_next_call(self):
        self.run_step(action('replace','1','2'),action('check'))
        folder, = self.root.glob('generation-1-0-trial-*/app.py')
        folder.write_text('print(3)\n',encoding='utf-8')
        self.resume()
        result = self.run_step(action('finish'),pause=False)
        self.assertEqual(result['state'],'blocked')
        self.assertIn('源码已变化',result['error'])
        self.assertEqual(len(self.prompts),1)

    def test_rollback_uses_original_after_restart(self):
        self.run_step(action('replace','1','2'),action('check'))
        self.resume()
        self.run_step(action('rollback'))
        self.resume()
        result = self.run_step(action('replace','1','3'),pause=False)
        self.assertEqual(result['state'],'ready',result.get('error'))
        self.assertIn('print(1)',str(self.prompts[-1][0]['inspected']))

    def test_failed_candidate_then_resume_second_trial(self):
        blocked = self.run_step(action('replace','1','3'),action('check'),reject_first=True)
        self.assertEqual(blocked['stage_snapshot']['attempt'],2)
        self.resume()
        result = self.run_step(action('finish'),pause=False)
        self.assertEqual(result['state'],'ready',result.get('error'))
        self.assertEqual(self.prompts[-1][1],['test-2'])
        self.assertEqual((self.root/'attempt-1'/'app.py').read_text(),'print(2)\n')
        self.assertEqual((self.root/'attempt-2'/'app.py').read_text(),'print(3)\n')

    def test_recovery_uses_up_recorded_allowance(self):
        self.run_step(action('replace','1','2'),action('check'))
        with self.store.tx() as db:
            for i in range(2,7):
                self.w._event(db,self.rid,'model_route',dict(invocation='test-%d'%i,candidate_attempt=1,
                              stage='repair',base='fixture',model='scripted',input_bound=100,output_limit=100))
        self.resume()
        result = self.run_step(action('finish'),pause=False)
        self.assertEqual(result['state'],'blocked')
        self.assertEqual(len(self.prompts),1)
