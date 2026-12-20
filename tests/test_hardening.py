import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError
from contest.store import Store, FlowError
from contest.provider import Provider

class HardeningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)

    def test_credentials_not_persisted(self):
        p = Provider(self.store)
        p.configure({'kind':'api','base':'https://example.com/v1','model':'test','key':'secret-fixture'})
        with self.store.read() as db:
            self.assertEqual(db.execute('SELECT api_key FROM provider_settings').fetchone()[0], '')
        self.assertTrue(p.public()['has_key'])
        self.assertFalse(Provider(self.store).public()['has_key'])

    def test_edit_invalidates_approval(self):
        p = self.store.create()
        p = self.store.approve(p['id'], p['revision'], p['spec_hash'])
        new = self.store.update_idea(p['id'], 'new title', 'new requirements')
        self.assertEqual(new['phase'], 'draft')
        with self.assertRaises(FlowError):
            self.store.start(new['id'], new['revision'])

    def test_archive_expenses(self):
        p = self.store.create()
        p = self.store.approve(p['id'], p['revision'], p['spec_hash'])
        self.store.start(p['id'], p['revision'])
        j = self.store.claim('worker')
        a = self.store.reserve(j['id'], 'worker')
        self.store.settle(j['id'], 'worker', a['id'], .25, 'fixture')
        self.store.finish(j['id'], 'worker', 'blocked')
        self.store.delete(p['id'])
        self.assertEqual(self.store.budget()['spent'], .25)

    def test_transport_failure_not_retried_and_limit_sent(self):
        p = Provider(self.store)
        p.configure({'kind':'local','base':'http://localhost:1234/v1','model':'gpt-6-test'})
        with patch('contest.provider.build_opener') as factory:
            opener = factory.return_value
            opener.open.side_effect = URLError('ambiguous')
            with self.assertRaises(FlowError):
                p.chat_text('sys','user',max_tokens=321)
            self.assertEqual(opener.open.call_count,1)
            import json
            req = opener.open.call_args.args[0]
            self.assertEqual(json.loads(req.data)['max_completion_tokens'],321)
