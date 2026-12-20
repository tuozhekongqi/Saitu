import concurrent.futures
import tempfile
import time
import unittest

from contest.store import Store, FlowError


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='contest-unit-')
        self.addCleanup(self.temp.cleanup)
        self.store=Store(self.temp.name)

    def approved(self,budget=3):
        p=self.store.create(budget_limit=budget)
        return self.store.approve(p['id'],p['revision'],p['spec_hash'])

    def running(self,budget=3):
        p=self.approved(budget);self.store.start(p['id'],p['revision'])
        return self.store.claim('owner')

    def test_approval_requires_exact_version(self):
        p=self.store.create()
        for rev,hash_ in [(0,p['spec_hash']),(p['revision'],'wrong')]:
            with self.assertRaises(FlowError):self.store.approve(p['id'],rev,hash_)
        self.assertEqual(self.store.get(p['id'])['phase'],'draft')

    def test_unapproved_cannot_run(self):
        p=self.store.create()
        with self.assertRaises(FlowError):self.store.start(p['id'],p['revision'])

    def test_budget_is_finite_and_bounded(self):
        self.assertEqual(self.store.create()['budget_limit'], 1_000)
        self.assertEqual(self.store.create(budget_limit=11)['budget_limit'], 11)
        self.assertEqual(self.store.create(budget_limit=1_000_000)['budget_limit'], 1_000_000)
        for value in [float('nan'),float('inf'),True,0,1_000_001,'bad',{},[]]:
            with self.subTest(value=value),self.assertRaises(FlowError):self.store.create(budget_limit=value)

    def test_duplicate_start_reuses_job_with_stale_revision(self):
        p=self.approved();first=self.store.start(p['id'],p['revision'])
        duplicate=self.store.start(p['id'],p['revision'])
        self.assertEqual(first['job']['id'],duplicate['job']['id'])
        self.assertEqual(len(duplicate['events']),len(first['events']))

    def test_two_claimants_have_one_owner(self):
        p=self.approved();self.store.start(p['id'],p['revision'])
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            claims=list(pool.map(self.store.claim,['one','two']))
        self.assertEqual(sum(c is not None for c in claims),1)

    def test_stale_owner_cannot_commit_or_renew(self):
        j=self.running();a=self.store.reserve(j['id'],'owner')
        with self.store.tx() as db:db.execute('UPDATE jobs SET lease_until=?',(time.time()-1,))
        other=self.store.claim('new')
        self.assertEqual(other['id'],j['id'])
        for action in [lambda:self.store.settle(j['id'],'owner',a['id'],0.1,'fixture'),
                       lambda:self.store.finish(j['id'],'owner','ready'),lambda:self.store.heartbeat(j['id'],'owner')]:
            with self.assertRaises(FlowError) as cm:action()
            self.assertEqual(cm.exception.code,'LEASE_LOST')

    def test_budget_reservation_and_spend_survive_reopening(self):
        j=self.running();a=self.store.reserve(j['id'],'owner')
        self.assertEqual(Store(self.temp.name).get(j['project_id'])['reserved'],1)
        self.store.settle(j['id'],'owner',a['id'],0.25,'fixture')
        p=Store(self.temp.name).get(j['project_id'])
        self.assertEqual((p['spent'],p['reserved']),(0.25,0))
        self.store.settle(j['id'],'owner',a['id'],0.25,'fixture')
        self.assertEqual(self.store.get(j['project_id'])['spent'],0.25)

    def test_unknown_cost_stops_new_calls(self):
        j=self.running();a=self.store.reserve(j['id'],'owner')
        self.store.unknown(j['id'],'owner',a['id'])
        self.store.finish(j['id'],'owner','blocked','unknown')
        p=self.store.get(j['project_id'])
        self.assertEqual((p['unknown'],p['spent'],p['reserved']),(1,0,0))
        with self.assertRaises(FlowError) as cm:self.store.start(p['id'],p['revision'])
        self.assertEqual(cm.exception.code,'COST_UNKNOWN')

    def test_actual_spend_prevents_next_reservation(self):
        j=self.running(1);a=self.store.reserve(j['id'],'owner')
        self.store.settle(j['id'],'owner',a['id'],.01,'fixture')
        with self.assertRaises(FlowError) as cm:self.store.reserve(j['id'],'owner')
        self.assertEqual(cm.exception.code,'BUDGET_EXHAUSTED')

    def test_three_attempt_limit_survives_reopening(self):
        j=self.running(10)
        for _ in range(3):
            a=self.store.reserve(j['id'],'owner');self.store.settle(j['id'],'owner',a['id'],.01,'fixture')
        with self.assertRaises(FlowError) as cm:Store(self.temp.name).reserve(j['id'],'owner')
        self.assertEqual(cm.exception.code,'REPAIR_LIMIT')

    def test_queued_cancel_is_terminal_and_not_claimed(self):
        p=self.approved();p=self.store.start(p['id'],p['revision']);p=self.store.cancel(p['id'],p['revision'])
        self.assertEqual(p['phase'],'cancelled')
        self.assertIsNone(self.store.claim('another'))

    def test_running_cancel_records_request_not_false_completion(self):
        j=self.running();p=self.store.get(j['project_id']);p=self.store.cancel(p['id'],p['revision'])
        self.assertEqual(p['job']['status'],'running')
        self.assertTrue(p['job']['cancel_requested'])

    def test_cancel_between_packaging_and_commit_wins(self):
        j=self.running();p=self.store.get(j['project_id']);self.store.cancel(p['id'],p['revision'])
        self.store.finish(j['id'],'owner','ready',artifact={'fake':'unit fixture'})
        p=self.store.get(p['id']);self.assertEqual(p['phase'],'cancelled');self.assertIsNone(p['artifact'])

    def test_spec_change_invalidates_old_approval(self):
        p=self.approved()
        with self.store.tx() as db:db.execute('UPDATE projects SET spec_hash=? WHERE id=?',('changed',p['id']))
        with self.assertRaises(FlowError):self.store.start(p['id'],p['revision'])
