import json
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from contest.isolated import write_workspace
from contest.p0_workflow import P0Workflow
from contest.provider import Provider
from contest.store import FlowError, Store, encoded


class CheckpointRecovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.provider = Provider(self.store, load_environment=False)
        self.provider.configure({'kind':'local','base':'http://127.0.0.1:4444/v1','model':'fixture'})
        self.workflow = P0Workflow(self.store, self.provider)
        p = self.store.create('Recovery fixture', 1)
        self.project = self.store.approve(p['id'],p['revision'],p['spec_hash'])
        self.pid = p['id']
        self.contract = {'image':'python@sha256:'+'a'*64, 'argv':['python','app.py'],
                         'cases':[{'id':'public','input':1,'expected':2}],
                         'holdout_cases':[{'id':'holdout','input':3,'expected':4}]}
        prepared = self.workflow.prepare(self.pid, self.project['revision'], self.contract)
        self.rid, self.basis = prepared['id'], prepared['basis']
        self.workflow.start(self.pid, self.rid, self.basis)
        owned = self.workflow.claim(run_id=self.rid)
        self.workspace = self.workflow._root(owned) / 'attempt-1'
        manifest = write_workspace(self.workspace, {'app.py':'print(2)', 'README.md':'Run the fixture with python app.py.'})
        record = {'attempt':1,'manifest':manifest,'acceptance':{'passed':True,'checks':[]},'invocations':[]}
        with self.store.tx() as db:
            db.execute('INSERT INTO p0_checkpoints VALUES (?,?,?)', (self.rid,1,encoded(record)))
            db.execute('UPDATE p0_runs SET expiry=? WHERE id=?', (time.time()-5,self.rid))
        self.assertIsNone(self.workflow.claim(run_id=self.rid))

    def test_restart_rechecks_saved_candidate_without_a_new_model_call(self):
        reopened = P0Workflow(self.store, self.provider)
        queued = reopened.recover(self.pid, self.rid, self.basis)
        self.assertEqual(queued['state'], 'queued')
        self.assertEqual(reopened.recover(self.pid, self.rid, self.basis)['state'], 'queued')
        owner = reopened.claim(run_id=self.rid)
        runner = Mock()
        runner.run.side_effect = [{'exit_code':0,'output':'2'}, {'exit_code':0,'output':'4'}]
        with patch('contest.p0_workflow.DockerRunner', return_value=runner), patch.object(self.provider,'chat_json') as call:
            reopened.execute(owner)
            call.assert_not_called()
        result = reopened.get(self.pid, self.rid)
        self.assertEqual(result['state'], 'ready', result['error'])
        self.assertEqual(runner.run.call_count, 2)
        self.assertTrue(result['result']['evidence']['holdout']['passed'])
        with self.assertRaises(FlowError):
            reopened.recover(self.pid, self.rid, self.basis)

    def test_recovery_rejects_tampered_checkpoint_before_docker_execution(self):
        (self.workspace/'app.py').write_text('print(4)', encoding='utf-8')
        self.workflow.recover(self.pid,self.rid,self.basis)
        runner = Mock()
        with patch('contest.p0_workflow.DockerRunner', return_value=runner):
            self.workflow.execute(self.workflow.claim(run_id=self.rid))
        runner.run.assert_not_called()
        self.assertEqual(self.workflow.get(self.pid,self.rid)['state'], 'blocked')

    def test_fully_generated_candidate_can_resume_before_public_results_exist(self):
        with self.store.tx() as db:
            row = db.execute('SELECT record FROM p0_checkpoints WHERE run=?', (self.rid,)).fetchone()
            record = json.loads(row['record'])
            del record['acceptance']
            db.execute('INSERT INTO p0_generated VALUES (?,?,?)', (self.rid, 1, encoded(record)))
            db.execute('DELETE FROM p0_checkpoints WHERE run=?', (self.rid,))
        self.assertTrue(self.workflow.list(self.pid)[0]['recovery_available'])
        self.workflow.recover(self.pid, self.rid, self.basis)
        owner = self.workflow.claim(run_id=self.rid)
        runner = Mock()
        runner.run.return_value = {'exit_code': 0, 'output': '1'}
        with patch('contest.p0_workflow.DockerRunner', return_value=runner), patch.object(self.provider,'chat_json') as call:
            self.workflow.execute(owner)
            call.assert_not_called()
        runner.run.assert_called_once()
        result = self.workflow.get(self.pid, self.rid)
        self.assertEqual(result['state'], 'blocked')
        self.assertEqual(result['result']['best_attempt'], 1)
        self.assertFalse(self.workflow.list(self.pid)[0]['recovery_available'])
