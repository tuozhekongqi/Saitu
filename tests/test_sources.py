import base64
from email.message import Message
import hashlib
from pathlib import Path
import socket
import ssl
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from contest import sources
from contest.store import FlowError


def headers(content_type='text/html; charset=utf-8', **values):
    result = Message()
    result['Content-Type'] = content_type
    for key, value in values.items():
        result[key.replace('_', '-')] = value
    return result


def records(*addresses):
    return [(socket.AF_INET6 if ':' in address else socket.AF_INET, socket.SOCK_STREAM, 6, '',
             (address, 443)) for address in addresses]


class SourceTests(unittest.TestCase):
    def assert_error(self, code, callable_, *args):
        with self.assertRaises(FlowError) as raised:
            callable_(*args)
        self.assertEqual(raised.exception.code, 'SOURCE_' + code)
        return raised.exception

    def fetch(self, body, content_type='text/html; charset=utf-8', **extra_headers):
        raw = body.encode('utf-8') if isinstance(body, str) else body
        with patch.object(sources.socket, 'getaddrinfo', return_value=records('93.184.216.34')), \
                patch.object(sources, '_request', return_value=(200, headers(content_type, **extra_headers), raw)):
            return sources.fetch_source('https://example.com/rules')

    def test_url_canonicalization(self):
        self.assertEqual(sources.normalize_url('HTTPS://EXAMPLE.COM.:443/比赛?q=甲'),
                         'https://example.com/%E6%AF%94%E8%B5%9B?q=%E7%94%B2')
        self.assertEqual(sources.normalize_url('https://example.com'), 'https://example.com/')
        self.assertEqual(sources.normalize_url('https://[2606:4700:4700::1111]:443'),
                         'https://[2606:4700:4700::1111]/')

    def test_invalid_urls_never_reach_dns(self):
        values = ['http://example.com', 'https://a:b@example.com/', 'https://example.com:444',
                  'https://example.com/#part', 'https://example.com/#', ' https://example.com/',
                  'https://example.com/\nfoo', 'https://example.com\\@127.0.0.1',
                  'https://localhost', 'https://x.localhost', 'https://metadata.google.internal',
                  'https://example.com:', 'https://[fe80::1%25eth0]', '', None]
        with patch.object(sources.socket, 'getaddrinfo') as lookup:
            for value in values:
                with self.subTest(value=value):
                    self.assert_error('URL', sources.normalize_url, value)
            lookup.assert_not_called()

    def test_private_and_nonpublic_literal_addresses(self):
        values = ['127.0.0.1', '10.1.1.1', '169.254.169.254', '100.64.0.1', '0.0.0.0',
                  '192.0.2.1', '224.0.0.1', '[::1]', '[fc00::1]', '[::ffff:8.8.8.8]',
                  '[2002:0808:0808::1]']
        for value in values:
            with self.subTest(value=value):
                self.assert_error('ADDRESS', sources.normalize_url, 'https://' + value)

    def test_all_dns_answers_must_be_public(self):
        for values in [('93.184.216.34', '127.0.0.1'), ('93.184.216.34', '::ffff:8.8.8.8'),
                       ('93.184.216.34', '169.254.169.254')]:
            with self.subTest(values=values), \
                    patch.object(sources.socket, 'getaddrinfo', return_value=records(*values)), \
                    patch.object(sources, '_request') as transport:
                self.assert_error('ADDRESS', sources.fetch_source, 'https://example.com')
                transport.assert_not_called()

    def test_obfuscated_numeric_domain_resolving_private_is_blocked(self):
        with patch.object(sources.socket, 'getaddrinfo', return_value=records('127.0.0.1')), \
                patch.object(sources, '_request') as transport:
            self.assert_error('ADDRESS', sources.fetch_source, 'https://127.1/')
            transport.assert_not_called()

    def test_connection_pins_ip_and_preserves_tls_host(self):
        context = ssl.create_default_context()
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        raw, secured, context = MagicMock(), MagicMock(), MagicMock()
        context.wrap_socket.return_value = secured
        with patch.object(sources.ssl, 'create_default_context', return_value=context), \
                patch.object(sources.socket, 'socket', return_value=raw), \
                patch.object(sources.socket, 'getaddrinfo') as lookup:
            connection = sources._PinnedHTTPSConnection('example.com', '93.184.216.34', time.monotonic() + 1)
            connection.connect()
            raw.connect.assert_called_once_with(('93.184.216.34', 443))
            context.wrap_socket.assert_called_once_with(raw, server_hostname='example.com', do_handshake_on_connect=False)
            secured.do_handshake.assert_called_once()
            lookup.assert_not_called()
            connection.abort()

    def test_dns_rebinding_does_not_repeat_lookup_before_connection(self):
        with patch.object(sources.socket, 'getaddrinfo', side_effect=[records('93.184.216.34'), records('127.0.0.1')]) as lookup, \
                patch.object(sources, '_request', return_value=(200, headers('text/plain'), b'rules')) as transport:
            sources.fetch_source('https://example.com/')
            self.assertEqual(lookup.call_count, 1)
            self.assertEqual(transport.call_args.args[1], '93.184.216.34')

    def test_redirects_revalidate_even_same_hostname(self):
        with patch.object(sources.socket, 'getaddrinfo', side_effect=[records('93.184.216.34'), records('127.0.0.1')]) as lookup, \
                patch.object(sources, '_request', return_value=(302, headers(Location='/private'), b'')) as transport:
            self.assert_error('ADDRESS', sources.fetch_source, 'https://example.com/')
            self.assertEqual(lookup.call_count, 2)
            self.assertEqual(transport.call_count, 1)

    def test_redirect_to_private_or_plain_http_is_blocked(self):
        for location, code in [('https://127.0.0.1/', 'ADDRESS'), ('http://example.com/', 'URL')]:
            with patch.object(sources.socket, 'getaddrinfo', return_value=records('93.184.216.34')), \
                    patch.object(sources, '_request', return_value=(302, headers(Location=location), b'')) as transport:
                self.assert_error(code, sources.fetch_source, 'https://example.com/')
                self.assertEqual(transport.call_count, 1)

    def test_three_redirect_limit_and_final_url(self):
        with patch.object(sources.socket, 'getaddrinfo', return_value=records('93.184.216.34')), \
                patch.object(sources, '_request', side_effect=[
                    (301, headers(Location='/a'), b''), (302, headers(Location='/b'), b''),
                    (307, headers(Location='/c'), b''), (200, headers('text/plain'), b'rules')]):
            result = sources.fetch_source('https://example.com/')
            self.assertEqual(result['final_url'], 'https://example.com/c')
            self.assertEqual(result['url'], 'https://example.com/')
        with patch.object(sources.socket, 'getaddrinfo', return_value=records('93.184.216.34')), \
                patch.object(sources, '_request', return_value=(302, headers(Location='/loop'), b'')) as transport:
            self.assert_error('REDIRECT', sources.fetch_source, 'https://example.com/')
            self.assertEqual(transport.call_count, 4)

    def test_html_excludes_scripts_navigation_and_preserves_body(self):
        html = '''<html><head><title> 比赛   规则 </title><style>hide</style></head><body>
        <header>HEADER</header><nav><div>NAV</div></nav><main><h1>参赛说明</h1>
        <p>仅限<b>在校学生</b>。</p><p>线上提交作品，截止 2026-12-01。</p></main>
        <script>alert('bad')</script><noscript>JS_ONLY</noscript><iframe>FRAME</iframe>
        <footer>FOOTER</footer><article>全球地区开放</article><div>普通正文保留</div></body></html>'''
        result = self.fetch(html)
        self.assertEqual(result['title'], '比赛 规则')
        self.assertEqual(result['text'], 'HEADER\n参赛说明\n仅限在校学生。\n线上提交作品，截止 2026-12-01。\n全球地区开放\n普通正文保留')
        self.assertEqual(result['raw_text'], html)
        self.assertEqual(result['raw_sha256'], hashlib.sha256(html.encode()).hexdigest())
        self.assertEqual(result['origin'], 'fetched')
        self.assertTrue(result['fetched_at'].endswith('+00:00'))

    def test_header_rules_are_preserved_inside_and_outside_main(self):
        result = self.fetch('<header>赛事标题：大学生比赛<p>报名截止 2026-12-01</p></header>'
                            '<nav><header>导航</header></nav><main><article>'
                            '<header>作品提交截止 2026-12-02</header><p>线上演示</p>'
                            '</article></main>')
        self.assertEqual(result['text'], '赛事标题：大学生比赛\n报名截止 2026-12-01\n作品提交截止 2026-12-02\n线上演示')
        deadlines = [candidate for candidate in result['candidates'] if candidate['field'] == 'deadline']
        self.assertEqual([candidate['line'] for candidate in deadlines], [2, 3])
        self.assertEqual([candidate['quote'] for candidate in deadlines],
                         ['报名截止 2026-12-01', '作品提交截止 2026-12-02'])

    def test_raw_bytes_can_be_recovered_and_hash_verified(self):
        html = '<meta charset="gb18030"><p>比赛规则</p>'
        cases = [(html.encode('gb18030'), 'text/html'),
                 (b'\xef\xbb\xbf' + '<p>比赛规则</p>'.encode('utf-8'), 'text/html'),
                 ('比赛规则'.encode('utf-8'), 'text/plain')]
        for original, content_type in cases:
            with self.subTest(content_type=content_type, original=original[:16]):
                result = self.fetch(original, content_type)
                recovered = base64.b64decode(result['raw_base64'], validate=True)
                self.assertEqual(recovered, original)
                self.assertEqual(hashlib.sha256(recovered).hexdigest(), result['raw_sha256'])
        original = '\ufeff 手动原文\r\n截止时间待定 '
        result = sources.from_text(original, 'https://example.com')
        recovered = base64.b64decode(result['raw_base64'], validate=True)
        self.assertEqual(recovered, original.encode('utf-8'))
        self.assertEqual(hashlib.sha256(recovered).hexdigest(), result['raw_sha256'])

    def test_candidates_quote_exact_stable_lines_without_rule_inference(self):
        result = self.fetch('<p>非学生也可报名</p><p>不支持线上参赛</p><p>截止日期尚未确定</p>')
        self.assertEqual({c['field'] for c in result['candidates']}, {'student_only', 'online', 'deadline'})
        for candidate in result['candidates']:
            self.assertEqual(set(candidate), {'field', 'label', 'line', 'quote'})
            self.assertEqual(candidate['quote'], result['lines'][candidate['line'] - 1]['text'])
            self.assertNotIn('核验', candidate['label'])

    def test_normalized_hash_ignores_formatting_whitespace(self):
        first = self.fetch('<main><p>Deadline  soon</p><p>学生作品</p></main>')
        second = self.fetch('<main>\n   <p> Deadline\n\t soon </p>\n <p>学生作品</p></main>')
        self.assertEqual(first['text_sha256'], second['text_sha256'])
        self.assertEqual(first['lines'], second['lines'])
        self.assertNotEqual(first['raw_sha256'], second['raw_sha256'])
        self.assertEqual(sources.from_text(' A  B\n\n C ', 'https://example.com')['text_sha256'],
                         sources.from_text('A\tB\r\nC', 'https://example.com')['text_sha256'])

    def test_pasted_is_not_network_verification(self):
        with patch.object(sources.socket, 'getaddrinfo') as lookup:
            result = sources.from_text('  规则原文\n截止时间待定 ', 'https://example.com')
            lookup.assert_not_called()
        self.assertEqual(result['origin'], 'pasted')
        self.assertIn('未远程核实', result['title'])
        self.assertEqual(result['raw_text'], '  规则原文\n截止时间待定 ')
        self.assertEqual(result['text'], '规则原文\n截止时间待定')
        self.assert_error('TOO_LARGE', sources.from_text, 'a' * 16001, 'https://example.com')
        self.assert_error('TEXT', sources.from_text, ' ', 'https://example.com')

    def test_body_limits_reject_instead_of_truncating(self):
        self.assertEqual(len(self.fetch('a' * 16000, 'text/plain')['text']), 16000)
        self.assert_error('TOO_LARGE', self.fetch, 'a' * 16001, 'text/plain')
        self.assertEqual(len(self.fetch('<p>' + 'a' * 50000 + '</p>')['text']), 50000)
        self.assert_error('TOO_LARGE', self.fetch, '<p>' + 'a' * 50001 + '</p>')
        self.assert_error('TOO_LARGE', self.fetch, b'x' * (sources.MAX_RAW_BYTES + 1))

    def test_unsupported_types_encodings_and_login_or_dynamic_pages(self):
        self.assert_error('CONTENT_TYPE', self.fetch, b'%PDF-1.7', 'application/pdf')
        self.assert_error('ENCODING', self.fetch, b'bad', 'text/plain; charset=unknown-charset')
        self.assert_error('ENCODING', self.fetch, b'\xff', 'text/plain; charset=utf-8')
        self.assert_error('ENCODING', lambda: self.fetch('abc', Content_Encoding='gzip'))
        self.assert_error('ACCESS', self.fetch, '<p>登录</p><input type="password">')
        self.assert_error('EMPTY', self.fetch, '<div id="app"></div><script>render()</script>')
        self.assert_error('EMPTY', self.fetch, '<script>unclosed malicious code')
        self.assert_error('DYNAMIC', self.fetch, '<div>Please enable JavaScript to continue.</div>')

    def test_text_pdf_preserves_original_bytes_and_page_citations(self):
        raw = Path(__file__).with_name('fixtures').joinpath('synthetic-rules.pdf').read_bytes()
        result = self.fetch(raw, 'application/pdf')
        self.assertEqual(base64.b64decode(result['raw_base64']), raw)
        self.assertEqual(result['content_type'], 'application/pdf')
        self.assertEqual([line['page'] for line in result['lines']], [1,2])
        self.assertIn('源码', result['lines'][0]['text'])
        self.assertIn('演示视频', result['lines'][1]['text'])

    def test_dynamic_source_uses_captured_script_and_persists_provenance(self):
        url = 'https://example.com/rules'
        script = b"document.querySelector('main').textContent='Submission: source code';"
        html = b'<title>Rules</title><main></main><script src="/rule.js"></script>'
        def public(resource, allowed_host=None):
            if resource == url:
                return url, headers(), html
            self.assertEqual((resource,allowed_host),('https://example.com/rule.js','example.com'))
            return resource, headers('application/javascript'), script
        with patch.object(sources,'_public_bytes',side_effect=public):
            doc = sources.fetch_source(url,render=True)
        self.assertEqual((doc['origin'],doc['lines'][0]['text']),('rendered','Submission: source code'))
        self.assertEqual(base64.b64decode(doc['script_assets']['https://example.com/rule.js']),script)

    def test_charset_and_malformed_html(self):
        html = '<meta charset="gb18030"><div>中文规则<p>截止时间</div></stray><p>最后一行'
        result = self.fetch(html.encode('gb18030'), 'text/html')
        self.assertEqual(result['text'], '中文规则\n截止时间\n最后一行')
        self.assertEqual(self.fetch('<div>提交 &amp; 演示<br/>线上</div>')['text'], '提交 & 演示\n线上')

    def test_dns_wait_is_bounded_and_no_late_connection(self):
        release = threading.Event()
        def slow_dns(*args):
            release.wait(1)
            return records('93.184.216.34')
        started = time.monotonic()
        try:
            with patch.object(sources, 'NETWORK_SECONDS', 0.03), \
                    patch.object(sources.socket, 'getaddrinfo', side_effect=slow_dns), \
                    patch.object(sources, '_request') as transport:
                self.assert_error('TIMEOUT', sources.fetch_source, 'https://example.com')
                transport.assert_not_called()
        finally:
            release.set()
        self.assertLess(time.monotonic() - started, 0.5)

    def test_dns_failure_and_sanitized_transport_error(self):
        with patch.object(sources.socket, 'getaddrinfo', side_effect=socket.gaierror('private diagnostic')):
            error = self.assert_error('DNS', sources.fetch_source, 'https://example.com')
            self.assertNotIn('private diagnostic', str(error))
        for exception, code in [(OSError('secret response'), 'NETWORK'), (TimeoutError(), 'TIMEOUT')]:
            with patch.object(sources.socket, 'getaddrinfo', return_value=records('93.184.216.34')), \
                    patch.object(sources, '_request', side_effect=exception):
                error = self.assert_error(code, sources.fetch_source, 'https://example.com')
                self.assertNotIn('secret response', str(error))

    def test_http_statuses_are_not_success(self):
        for status, code in [(403, 'ACCESS'), (401, 'ACCESS'), (404, 'HTTP'), (500, 'HTTP')]:
            with patch.object(sources.socket, 'getaddrinfo', return_value=records('93.184.216.34')), \
                    patch.object(sources, '_request', return_value=(status, headers(), b'secret')):
                self.assert_error(code, sources.fetch_source, 'https://example.com')

    def test_transport_size_and_incomplete_response_guards(self):
        for response_headers, chunks, code in [
            (headers(Content_Length=str(sources.MAX_RAW_BYTES + 1)), [], 'TOO_LARGE'),
            (headers(), [b'x' * 8, b'x' * 8], 'TOO_LARGE'),
            (headers(Content_Length='8'), [b'short', b''], 'RESPONSE'),
        ]:
            connection = MagicMock()
            response = connection.getresponse.return_value
            response.status, response.headers = 200, response_headers
            response.read1.side_effect = chunks
            with patch.object(sources, '_PinnedHTTPSConnection', return_value=connection), \
                    patch.object(sources, 'MAX_RAW_BYTES', 10):
                self.assert_error(code, sources._request, 'https://example.com/', '93.184.216.34', time.monotonic() + 1)
            connection.abort.assert_called_once()

    def test_total_deadline_interrupts_slow_response_headers(self):
        interrupted = threading.Event()
        connection = MagicMock()
        connection.abort.side_effect = interrupted.set
        def waiting_headers():
            interrupted.wait(1)
            raise OSError('closed by deadline')
        connection.getresponse.side_effect = waiting_headers
        started = time.monotonic()
        with patch.object(sources, 'NETWORK_SECONDS', 0.03), \
                patch.object(sources.socket, 'getaddrinfo', return_value=records('93.184.216.34')), \
                patch.object(sources, '_PinnedHTTPSConnection', return_value=connection):
            self.assert_error('TIMEOUT', sources.fetch_source, 'https://example.com')
        self.assertLess(time.monotonic() - started, 0.5)


if __name__ == '__main__':
    unittest.main()
