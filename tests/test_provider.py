from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import tempfile
import threading
import unittest
from unittest.mock import patch

from contest.provider import Provider, _headers, _is_native_anthropic, recommend
from contest.store import Store


class _MockGatewayHandler(BaseHTTPRequestHandler):
    routes = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        self._handle('GET', b'')

    def do_POST(self):
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length) if length else b''
        self._handle('POST', body)

    def _handle(self, method, raw_body):
        parsed = json.loads(raw_body.decode('utf-8')) if raw_body else None
        fn = self.__class__.routes.pop(0)
        status, headers, chunks = fn(method, self.path, dict(self.headers), parsed)
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(chunk if isinstance(chunk, bytes) else chunk.encode('utf-8'))
            self.wfile.flush()


class UniversalProviderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='saitu-provider-test-')
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)
        _MockGatewayHandler.routes = []
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), _MockGatewayHandler)
        self.port = self.httpd.server_address[1]
        self.base = f'http://127.0.0.1:{self.port}/v1'
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.thread.join, 2)
        self.addCleanup(self.httpd.shutdown)

    def test_identification_without_provider_keeps_key_local(self):
        provider = Provider(self.store, load_environment=False)
        with patch('contest.provider.list_models') as models:
            response = provider.detect({'key': 'controlled-key-for-fixture'})
            self.assertFalse(response['verified'])
            models.assert_not_called()
            models.return_value = ['fixture-model']
            response = provider.detect({'key': 'controlled-key-for-fixture', 'preset': 'deepseek'})
            self.assertTrue(response['verified'])
            models.assert_called_once()

    def test_sse_streaming_isolates_reasoning_content_and_parses_json(self):
        seen_payloads = []

        def step1(method, path, headers, body):
            seen_payloads.append(body)
            sse = [
                'data: {"choices":[{"delta":{"reasoning_content":"先深度思考赛题痛点与评分权重..."}}]}\n\n',
                'data: {"choices":[{"delta":{"content":"```json\\n{\\"winner\\": \\"表界洞察\\""}}]}\n\n',
                'data: {"choices":[{"delta":{"content":", \\"score\\": 98}\\n```"},"finish_reason":"stop"}]}\n\n',
                'data: {"choices":[],"usage":{"prompt_tokens":120,"completion_tokens":450}}\n\n',
                'data: [DONE]\n\n',
            ]
            return 200, {'Content-Type': 'text/event-stream'}, sse

        _MockGatewayHandler.routes = [step1]
        p = Provider(self.store)
        p.configure({'kind': 'local', 'base': self.base, 'model': 'deepseek-flash'})
        res = p.chat_json('sys', 'usr')
        self.assertEqual(res['winner'], '表界洞察')
        self.assertEqual(res['score'], 98)
        self.assertEqual(res['_usage']['completion_tokens'], 450)
        # Verify rigid max_tokens is omitted by default so thinking models are never starved
        self.assertNotIn('max_tokens', seen_payloads[0])
        self.assertTrue(seen_payloads[0]['stream'])

    def test_http_400_self_heals_stream_options_and_max_completion_tokens(self):
        calls = []

        def reject_stream_opts(method, path, headers, body):
            calls.append(dict(body))
            return 400, {'Content-Type': 'application/json'}, [
                json.dumps({'error': {'message': 'Unrecognized request argument supplied: stream_options'}})
            ]

        def require_max_comp(method, path, headers, body):
            calls.append(dict(body))
            return 400, {'Content-Type': 'application/json'}, [
                json.dumps({'error': {'message': "Missing parameter: use 'max_completion_tokens' for gpt-6 models"}})
            ]

        def ok_plain_json(method, path, headers, body):
            calls.append(dict(body))
            return 200, {'Content-Type': 'application/json'}, [
                json.dumps({
                    'choices': [{'message': {'content': 'HELLO_GPT6'}, 'finish_reason': 'stop'}],
                    'usage': {'prompt_tokens': 50, 'completion_tokens': 20},
                })
            ]

        _MockGatewayHandler.routes = [reject_stream_opts, require_max_comp, ok_plain_json]
        p = Provider(self.store)
        p.configure({'kind': 'local', 'base': self.base, 'model': 'gpt-6.2-astra'})
        res = p.chat_text('sys', 'usr')
        self.assertEqual(res['content'], 'HELLO_GPT6')
        self.assertEqual(len(calls), 3)
        self.assertNotIn('stream_options', calls[1])
        self.assertEqual(calls[2].get('max_completion_tokens'), 16384)

    def test_transient_429_retries_and_auto_continues_without_leaking_reasoning(self):
        histories = []

        def rate_limited(method, path, headers, body):
            return 429, {'Content-Type': 'application/json', 'Retry-After': '0.05'}, [
                json.dumps({'error': {'message': 'Rate limit exceeded'}})
            ]

        def part_one(method, path, headers, body):
            histories.append(body['messages'])
            return 200, {'Content-Type': 'text/event-stream'}, [
                'data: {"choices":[{"delta":{"reasoning_content":"内部思考轨迹绝不能回传历史"}}]}\n\n',
                'data: {"choices":[{"delta":{"content":"<<<FILE: a.js>>>\\nconst x = "},"finish_reason":"length"}]}\n\n',
                'data: [DONE]\n\n',
            ]

        def part_two(method, path, headers, body):
            histories.append(body['messages'])
            return 200, {'Content-Type': 'text/event-stream'}, [
                'data: {"choices":[{"delta":{"content":"42;\\n<<<END_FILE>>>"},"finish_reason":"stop"}]}\n\n',
                'data: [DONE]\n\n',
            ]

        _MockGatewayHandler.routes = [rate_limited, part_one, part_two]
        p = Provider(self.store)
        p.configure({'kind': 'local', 'base': self.base, 'model': 'deepseek-flash'})
        with patch('contest.provider.time.sleep'):
            res = p.chat_text('sys', 'usr')
        self.assertIn('const x = 42;', res['content'])
        # Continuation assistant message must contain ONLY raw_content, never reasoning_content
        assistant_turn = histories[1][2]
        self.assertEqual(assistant_turn['role'], 'assistant')
        self.assertNotIn('内部思考轨迹', assistant_turn['content'])

    def test_native_anthropic_messages_sse_and_headers(self):
        hdrs = _headers('anthropic', 'https://api.anthropic.com/v1', 'sk-ant-test')
        self.assertTrue(_is_native_anthropic('anthropic', 'https://api.anthropic.com/v1'))
        self.assertEqual(hdrs.get('x-api-key'), 'sk-ant-test')
        self.assertNotIn('Authorization', hdrs)

        seen = []

        def anthropic_sse(method, path, headers, body):
            seen.append((path, body))
            events = [
                'data: {"type":"message_start","message":{"usage":{"input_tokens":80,"output_tokens":1}}}\n\n',
                'data: {"type":"content_block_delta","delta":{"type":"thinking_delta","thinking":"Claude thinking..."}}\n\n',
                'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"{\\"ok\\": 1}"}}\n\n',
                'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":95}}\n\n',
            ]
            return 200, {'Content-Type': 'text/event-stream'}, events

        _MockGatewayHandler.routes = [anthropic_sse]
        p = Provider(self.store)
        p.config = ('api', self.base, 'claude-sonnet-5.5', 'sk-ant-key')
        p.preset = 'anthropic'
        (self.store.root / 'model-budget.json').write_text(json.dumps({'monthly_usd':10,'research_usd':10,'prices':[{'base':self.base,'model':'claude-sonnet-5.5','version':'mock-only','input_usd_per_million':1,'output_usd_per_million':2,'max_input_tokens':4096,'max_output_tokens':4096}]}))
        out = p.chat_json('system rules', 'hello claude')
        self.assertEqual(out['ok'], 1)
        self.assertEqual(seen[0][0], '/v1/messages')
        self.assertEqual(seen[0][1]['system'], 'system rules')

    def test_live_models_detect_and_sqlite_cache_persistence(self):
        def models_endpoint(method, path, headers, body):
            return 200, {'Content-Type': 'application/json'}, [
                json.dumps({'data': [{'id': 'deepseek-flash'}, {'id': 'deepseek-v4-pro'}, {'id': 'text-embedding-3'}]})
            ]

        _MockGatewayHandler.routes = [models_endpoint]
        p = Provider(self.store)
        p.configure({'kind': 'local', 'base': self.base, 'model': 'deepseek-flash'})
        det = p.detect({'base': self.base})
        self.assertEqual(det['models'], ['deepseek-flash', 'deepseek-v4-pro'])
        reopened = Provider(self.store)
        self.assertEqual(reopened.public()['cached_models'], ['deepseek-flash', 'deepseek-v4-pro'])

    def test_version_aware_recommendation_prefers_newer_generation(self):
        self.assertEqual(recommend('deepseek', ['deepseek-chat', 'deepseek-flash', 'deepseek-v4-pro']), 'deepseek-flash')
        self.assertEqual(recommend('zhipu', ['glm-4-flash', 'glm-5.3-flash', 'glm-5']), 'glm-5.3-flash')
        self.assertEqual(recommend('moonshot', ['moonshot-v1-8k', 'kimi-k2.5', 'kimi-k3.1-pro']), 'kimi-k3.1-pro')


if __name__ == '__main__':
    unittest.main()
