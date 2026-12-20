import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from contest.budget_ledger import BudgetLedger, BudgetError

class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/'ledger.db'
        self.ledger = BudgetLedger(self.path)
        self.ledger.price('v1','test',1000000,2000000)

    def reserve(self):
        return self.ledger.reserve('p','v1',10,20,50,50)

    def test_concurrent_limit(self):
        def attempt(_):
            try: return self.reserve()
            except BudgetError: return None
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(x is not None for x in pool.map(attempt, range(8))),1)

    def test_unknown_restart(self):
        key = self.reserve()
        self.ledger.unknown(key)
        self.ledger = BudgetLedger(self.path)
        with self.assertRaises(BudgetError): self.reserve()
        self.assertEqual(self.ledger.settle(key,0,0),0)
        self.reserve()
        with self.assertRaises(BudgetError): self.ledger.settle(key,0,0)

    def test_actual_overrun(self):
        self.assertEqual(self.ledger.settle(self.reserve(),100,20),140)
        with self.assertRaises(BudgetError): self.reserve()

    def test_restart_reconcile_persists_usage_and_freezes_other_calls_after_overrun(self):
        key = self.reserve()
        self.ledger.unknown(key)
        reopened = BudgetLedger(self.path)
        with self.assertRaisesRegex(BudgetError, 'Unreconciled'):
            reopened.reserve('another', 'v1', 1, 1, 1000, 1000)
        self.assertEqual(reopened.settle(key, 11, 0), 11)  # Token overrun even below the sum reserved.
        row, = reopened.records()
        self.assertEqual((row['input_tokens'], row['output_tokens'], row['actual'], row['overrun']), (11, 0, 11, 1))
        self.assertEqual((row['max_input_tokens'], row['max_output_tokens']), (10, 20))
        with self.assertRaisesRegex(BudgetError, 'overrun'):
            reopened.reserve_external('another', 'codex', 10, 1000, 1000)
        with self.assertRaises(BudgetError):
            reopened.settle(key, 11, 0)
        reopened.acknowledge_overrun(key, 'verified provider receipt, test fixture')
        self.assertTrue(reopened.reserve('another', 'v1', 1, 1, 1000, 1000))
        self.assertEqual(reopened.records()[0]['actual'], 11)

    def test_legacy_reserved_call_can_be_reconciled(self):
        key = self.reserve()
        with self.ledger.transaction() as db:
            db.execute('DELETE FROM call_limits WHERE id=?', (key,))
        self.assertEqual(BudgetLedger(self.path).settle(key, 3, 4), 11)
        self.assertEqual(self.ledger.records()[0]['input_tokens'], 3)

    def test_invalid(self):
        with self.assertRaises(ValueError): self.ledger.reserve('p','v1',-1,1,50,50)
        with self.assertRaises(BudgetError): self.ledger.reserve('p','missing',1,1,50,50)
