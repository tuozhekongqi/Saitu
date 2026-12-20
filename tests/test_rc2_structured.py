import json
import threading
import unittest
from unittest.mock import patch

from contest.p0_router import RoutedProvider
from contest.provider import Provider
from contest.store import FlowError
import test_provider
from test_provider import _MockGatewayHandler


class StructuredResponseTests(unittest.TestCase):
    setUp = test_provider.UniversalProviderTests.setUp

    def completion(self, content, finish='stop', refusal=None):
        payload = {
            'id': 'chatcmpl-test',
            'choices': [{'message': {'content': content, 'refusal': refusal}, 'finish_reason': finish}],
            'usage': {'prompt_tokens': 40, 'completion_tokens': 22},
        }
        return lambda *_: (200, {'Content-Type': 'application/json', 'x-request-id': 'req-test'}, [json.dumps(payload)])

    def test_usage_survives_syntax_failure_before_business_parse(self):
        results, receipts, routes = [], [], []
        provider = Provider(self.store, load_environment=False)
        provider.configure({'kind': 'local', 'base': self.base, 'model': 'test-model'})
        router = RoutedProvider(provider, 'simple', lambda: {}, lambda: 1, routes.append, results.append,
                                on_receipt=receipts.append)
        _MockGatewayHandler.routes = [self.completion('{"edits":[')]
        with self.assertRaises(FlowError) as caught:
            router.chat_json('system', 'task')
        self.assertEqual(caught.exception.diagnostic, 'invalid_json')
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]['usage']['completion_tokens'], 22)
        self.assertEqual(receipts[0]['usage']['provider_id'], 'req-test')
        self.assertEqual(routes[0]['invocation'], results[0]['invocation'])
        self.assertEqual(receipts[0]['invocation'], results[0]['invocation'])
        self.assertEqual(results[0]['failure_reason'], 'invalid_json')

    def test_paid_invalid_business_output_preserves_settled_usage(self):
        provider = Provider(self.store, load_environment=False)
        provider.config = ('api', self.base, 'test-model', 'controlled-fixture')
        (self.store.root / 'model-budget.json').write_text(json.dumps({
            'monthly_usd': 1, 'research_usd': 1,
            'prices': [{'base': self.base, 'model': 'test-model', 'version': 'fixture',
                        'input_usd_per_million': 1, 'output_usd_per_million': 2,
                        'max_input_tokens': 4096, 'max_output_tokens': 4096}],
        }))
        for content, finish, refusal, reason in [
            ('{"edits":[],"edits":[]}', 'stop', None, 'duplicate_field'),
            ('{"edits":[]}', 'length', None, 'truncated'),
            (None, 'stop', 'controlled refusal', 'refusal'),
        ]:
            _MockGatewayHandler.routes = [self.completion(content, finish, refusal)]
            with self.assertRaises(FlowError) as caught:
                provider.chat_json('system', 'task')
            self.assertEqual(caught.exception.diagnostic, reason)
            self.assertEqual(caught.exception.usage['completion_tokens'], 22)
        entries = provider.gateway.ledger.records()
        self.assertEqual([e['state'] for e in entries], ['settled'] * 3)
        self.assertEqual([e['actual'] for e in entries], [84] * 3)

    def test_fences_inside_json_are_content_and_trailing_text_is_rejected(self):
        provider = Provider(self.store, load_environment=False)
        provider.configure({'kind': 'local', 'base': self.base, 'model': 'test-model'})
        content = {'files': {'README.md': 'Run it:\n```sh\npython app.py\n```'}}
        _MockGatewayHandler.routes = [self.completion(json.dumps(content)),
                                     self.completion('Unapproved prefix ' + json.dumps(content))]
        self.assertEqual(provider.chat_json('system', 'task')['files'], content['files'])
        with self.assertRaises(FlowError) as caught:
            provider.chat_json('system', 'task')
        self.assertEqual(caught.exception.diagnostic, 'invalid_json')

    def test_bounded_transport_distinguishes_first_token_idle_and_total_timeout(self):
        provider = Provider(self.store, load_environment=False)
        provider.configure({'kind': 'local', 'base': self.base, 'model': 'test-model'})
        for stream, max_seconds, first, idle, code in [
            (False, 2, 0.3, 1, 'first_token_timeout'),
            (True, 2, 1, 0.3, 'stream_stalled'),
            (True, 0.4, 1, 1, 'total_timeout'),
        ]:
            with self.subTest(code=code):
                release = threading.Event()
                def chunks():
                    if stream:
                        yield 'data: {"id":"task-1","choices":[{"delta":{"content":"{"}}]}\n\n'
                    release.wait(3)
                _MockGatewayHandler.routes = [
                    lambda *_: (200, {'Content-Type': 'text/event-stream', 'x-request-id': 'req-test'}, chunks())
                ]
                result = []
                router = RoutedProvider(provider, 'simple', lambda: {}, lambda: 1, lambda _: None,
                                        result.append, max_seconds=max_seconds)
                try:
                    with patch('contest.p0_router.capability', return_value={
                        'first_token_seconds': first, 'stream_idle_seconds': idle,
                    }), self.assertRaises(FlowError) as caught:
                        router.chat_json('system', 'task')
                finally:
                    release.set()
                self.assertEqual(caught.exception.diagnostic, code)
                self.assertEqual(result[0]['usage']['provider_id'], 'req-test')
                self.assertEqual(result[0]['usage']['source'], 'unknown')
                self.assertEqual(router.calls, 1)

    def test_local_route_does_not_read_paid_profiles(self):
        provider = Provider(self.store, load_environment=False)
        provider.configure({'kind': 'local', 'base': self.base, 'model': 'test-model'})
        router = RoutedProvider(provider, 'simple', lambda: {}, lambda: 1, lambda _: None)
        _MockGatewayHandler.routes = [self.completion('{"ok":true}')]
        with patch('contest.p0_router.cross_provider_candidates') as paid:
            self.assertTrue(router.chat_json('system', 'task')['ok'])
        paid.assert_not_called()

    def test_staged_generation_builds_docs_without_sending_source_or_allowing_code_edits(self):
        from contest.incremental import develop_increment
        from unittest.mock import Mock
        router = Mock(spec=RoutedProvider)
        router.uses_stages.return_value = True
        source = 'print("private workspace canary")'
        router.chat_json.side_effect = [
            {'edits': [{'path': 'app.py', 'op': 'write', 'before_sha256': None, 'text': source}]},
            {'readme': 'Run the service with python app.py.'},
        ]
        checkpoint = Mock()
        files, _ = develop_increment(router, 'Approved HTTP project', {}, '', ['python', 'app.py'], None,
                                     protocol='http', on_stage=checkpoint)
        checkpoint.assert_called_once_with('implementation', {'app.py': source})
        self.assertEqual(files['app.py'], source)
        self.assertIn('python app.py', files['README.md'])
        self.assertNotIn('private workspace canary', router.chat_json.call_args.args[1])

    def test_matching_json_with_nonzero_exit_is_reported_without_output_values(self):
        from contest.isolated import independent_acceptance
        from unittest.mock import Mock
        runner = Mock()
        runner.run.return_value = {'exit_code': 1, 'output': '{"error":"value withheld"}'}
        report = independent_acceptance(runner, '.', ['python', 'app.py'],
                                        [{'id': 'declared-error', 'input': {}, 'expected': {'error': 'value withheld'}}])
        self.assertFalse(report['passed'])
        self.assertEqual(report['checks'][0]['diagnostic'], 'expected_output_with_nonzero_exit')
        self.assertNotIn('value withheld', repr(report))
