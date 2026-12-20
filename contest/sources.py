"""Bounded, unauthenticated public HTTPS evidence reader (no browser or LLM).

Design references, not copied implementations:
https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html
https://docs.crawl4ai.com/core/content-selection/
"""

import base64
from datetime import datetime, timezone
from email.message import Message
import hashlib
from html.parser import HTMLParser
import http.client
import ipaddress
import queue
import shutil
import re
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import json
import threading
import time
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from .store import FlowError


MAX_RAW_BYTES = 1024 * 1024
MAX_TEXT_CHARS = 50000
MAX_PASTED_CHARS = 16000
NETWORK_SECONDS = 6.0
MAX_REDIRECTS = 3
_DNS_SLOTS = threading.BoundedSemaphore(8)


def _error(code, message, status=422):
    return FlowError('SOURCE_' + code, message, status)


def _public_ip(value):
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        raise _error('ADDRESS', '来源地址无法安全解析。', 400) from None
    if (not address.is_global or address.is_multicast or address.is_reserved
            or getattr(address, 'ipv4_mapped', None) is not None
            or getattr(address, 'sixtofour', None) is not None
            or getattr(address, 'teredo', None) is not None):
        raise _error('ADDRESS', '只允许读取公开互联网地址。', 400)
    return address


def normalize_url(url: str) -> str:
    """Validate syntax/literal IPs without DNS; fetch validates DNS on every hop."""
    if (not isinstance(url, str) or not url or len(url) > 4096
            or any(ord(c) <= 32 or ord(c) == 127 for c in url)
            or '\\' in url or '#' in url):
        raise _error('URL', '请输入无空白和片段的公开 HTTPS 链接。', 400)
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if (parts.scheme.lower() != 'https' or not host or parts.username is not None
                or parts.password is not None or parts.port not in (None, 443)
                or '%' in host or parts.netloc.endswith(':')):
            raise ValueError()
        host = host.rstrip('.').encode('idna').decode('ascii').lower()
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if (len(host) > 253 or '.' not in host
                    or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', p)
                           for p in host.split('.'))
                    or host.endswith(('.localhost', '.local', '.internal', '.invalid'))):
                raise ValueError()
        else:
            _public_ip(str(address))
            host = '[' + str(address) + ']' if address.version == 6 else str(address)
        path = quote(parts.path or '/', safe="/%:@!$&'()*+,;=-._~")
        query = quote(parts.query, safe="/%?:@!$&'()*+,;=-._~")
        return urlunsplit(('https', host, path, query, ''))
    except (ValueError, UnicodeError):
        raise _error('URL', '仅支持无账号密码、标准 443 端口的公开 HTTPS 链接。', 400) from None


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise _error('TIMEOUT', '来源读取超时，请稍后重试或手动摘录。', 502)
    return remaining


def _resolve(host, deadline):
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        return [str(_public_ip(str(address)))]
    if not _DNS_SLOTS.acquire(blocking=False):
        raise _error('BUSY', '来源解析繁忙，请稍后重试。', 502)
    result = queue.Queue(maxsize=1)

    def lookup():
        try:
            result.put((socket.getaddrinfo(host, 443, socket.AF_UNSPEC, socket.SOCK_STREAM), None))
        except OSError:
            result.put((None, True))
        finally:
            _DNS_SLOTS.release()

    # OS DNS cannot be cancelled portably. Daemon workers cap at eight; timed-out
    # results never initiate a connection or keep the application alive.
    threading.Thread(target=lookup, daemon=True, name='source-dns').start()
    try:
        records, failed = result.get(timeout=_remaining(deadline))
    except queue.Empty:
        raise _error('TIMEOUT', '来源域名解析超时，请稍后重试。', 502) from None
    if failed or not records:
        raise _error('DNS', '来源域名解析失败。', 502)
    addresses = []
    for family, _, _, _, sockaddr in records:
        if family not in (socket.AF_INET, socket.AF_INET6):
            raise _error('ADDRESS', '来源地址类型不受支持。', 400)
        address = str(_public_ip(sockaddr[0]))
        if address not in addresses:
            addresses.append(address)
    return addresses


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, address, deadline):
        super().__init__(host, 443, timeout=_remaining(deadline), context=ssl.create_default_context())
        self.address, self.deadline = address, deadline
        self._active_socket = None

    def connect(self):
        # A numeric socket address avoids a second, unchecked DNS lookup.
        address = _public_ip(self.address)
        raw = socket.socket(socket.AF_INET6 if address.version == 6 else socket.AF_INET, socket.SOCK_STREAM)
        self._active_socket = raw
        try:
            raw.settimeout(_remaining(self.deadline))
            raw.connect((str(address), 443))
            raw.settimeout(_remaining(self.deadline))
            secured = self._context.wrap_socket(raw, server_hostname=self.host, do_handshake_on_connect=False)
            self._active_socket = secured
            secured.settimeout(_remaining(self.deadline))
            secured.do_handshake()
            self.sock = secured
        except BaseException:
            self.abort()
            raise

    def abort(self):
        active = self._active_socket
        if active is not None:
            try:
                active.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            active.close()


def _request(url, address, deadline, body=None):
    parts = urlsplit(url)
    connection = _PinnedHTTPSConnection(parts.hostname, address, deadline)
    # Socket per-read timeouts alone do not bound slow response headers/bodies.
    expired = threading.Event()

    def expire():
        expired.set()
        connection.abort()

    timer = threading.Timer(_remaining(deadline), expire)
    timer.daemon = True
    timer.start()
    try:
        headers = {
            'User-Agent': 'ContestWorkbench/1.0',
            'Accept': 'text/html, text/plain, application/json, application/pdf', 'Accept-Encoding': 'identity',
            'Connection': 'close',
        }
        if body is not None:
            headers['Content-Type'] = 'application/json'
        connection.request('POST' if body is not None else 'GET',
                           parts.path + ('?' + parts.query if parts.query else ''), body, headers)
        response = connection.getresponse()
        headers = response.headers
        if expired.is_set():
            raise _error('TIMEOUT', '来源读取超时，请稍后重试或手动摘录。', 502)
        if response.status != 200:
            return response.status, headers, b''
        length = headers.get('Content-Length')
        if length is not None:
            try:
                size = int(length)
            except ValueError:
                raise _error('RESPONSE', '来源响应长度无效。', 502) from None
            if size < 0:
                raise _error('RESPONSE', '来源响应长度无效。', 502)
            if size > MAX_RAW_BYTES:
                raise _error('TOO_LARGE', '原始网页超过 1 MiB，未保存截断内容。')
        content = bytearray()
        while True:
            _remaining(deadline)
            chunk = response.read1(min(65536, MAX_RAW_BYTES + 1 - len(content)))
            if not chunk:
                break
            content.extend(chunk)
            if len(content) > MAX_RAW_BYTES:
                raise _error('TOO_LARGE', '原始网页超过 1 MiB，未保存截断内容。')
        if length is not None and not headers.get('Transfer-Encoding') and len(content) != int(length):
            raise _error('RESPONSE', '来源响应未完整接收，请重试。', 502)
        if expired.is_set():
            raise _error('TIMEOUT', '来源读取超时，请稍后重试或手动摘录。', 502)
        _remaining(deadline)
        return response.status, headers, bytes(content)
    except (OSError, http.client.HTTPException):
        if expired.is_set():
            raise _error('TIMEOUT', '来源读取超时，请稍后重试或手动摘录。', 502) from None
        raise
    finally:
        timer.cancel()
        connection.abort()
        connection.close()


_BLOCK = {'p', 'div', 'section', 'main', 'article', 'header', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
          'li', 'ul', 'ol', 'dl', 'dt', 'dd', 'blockquote', 'pre', 'tr', 'br', 'hr'}
# Headers can contain the event title/deadline even outside main/article.
_EXCLUDE = {'script', 'style', 'nav', 'footer', 'iframe', 'noscript', 'svg',
            'canvas', 'template', 'object', 'embed'}
_VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}


class _ReadableHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.fragments, self.title_parts, self.stack = [], [], []
        self.excluded = 0
        self.in_head = False
        self.in_title = False
        self.login = False
        self.script_urls = []
        self.pdf_urls = []
        self.has_script = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'a':
            href = (attributes.get('href') or '').strip()
            if href and re.search(r'\.pdf(?:$|\?)', href, re.I):
                self.pdf_urls.append(href)
        if tag == 'script' and attributes.get('type','') in ('','text/javascript','application/javascript','module'):
            self.has_script = True
            if attributes.get('src'):
                self.script_urls.append(attributes['src'])
        if tag == 'input' and attributes.get('type', '').lower() == 'password':
            self.login = True
        blocked = tag in _EXCLUDE
        if tag not in _VOID:
            self.stack.append((tag, blocked))
            self.excluded += int(blocked)
        if tag == 'head':
            self.in_head = True
        if tag == 'title':
            self.in_title = True
        if not self.excluded and not self.in_head:
            if tag in _BLOCK:
                self.fragments.append('\n')
            elif tag in ('td', 'th'):
                self.fragments.append(' ')

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        # Ignore stray closing tags; unwind malformed nesting conservatively.
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                removed = self.stack[index:]
                del self.stack[index:]
                self.excluded -= sum(blocked for _, blocked in removed)
                if any(name == 'head' for name, _ in removed):
                    self.in_head = False
                if any(name == 'title' for name, _ in removed):
                    self.in_title = False
                break
        if tag in _BLOCK and not self.excluded and not self.in_head:
            self.fragments.append('\n')

    def handle_data(self, data):
        if self.excluded:
            return
        if self.in_title:
            self.title_parts.append(data)
        elif not self.in_head:
            # Source formatting/newlines inside a block do not change line IDs.
            self.fragments.append(re.sub(r'\s+', ' ', data))


def _normalize_text(value):
    return '\n'.join(line for raw in value.splitlines() if (line := ' '.join(raw.split())))


_KEYWORDS = {
    'deadline': ('截止', '报名时间', '提交时间', '赛程', 'deadline', 'closing date'),
    'student_only': ('学生', '在校', '高校', '大学生', 'student', 'university'),
    'online': ('线上', '线下', '现场', '远程', '答辩', 'online', 'offline', 'on-site'),
    'region': ('地区', '地域', '国籍', '不限地区', '面向全国', '中国', '国内', '全球', 'country', 'region', 'worldwide'),
    'deliverables': ('提交', '作品', '材料', '源码', '视频', '演示', '报告', '论文', '方案', 'deliverable', 'submission', 'demo'),
}
_LABELS = {'deadline': '时间线索', 'student_only': '参赛身份线索', 'online': '参赛方式线索',
           'region': '地区线索', 'deliverables': '交付材料线索'}

_DEEP_PATTERNS = (
    ('评审标准', re.compile(r'评分|评审(?:标准|维度|规则|指标)|权重|占\s*\d+\s*%|创新性|技术实现|商业价值|实用性')),
    ('组队红线', re.compile(r'每队|团队人数|\d+\s*[-~～至]\s*\d+\s*[人名]|跨校|同校|指导(?:教师|老师)')),
    ('合规与AI', re.compile(r'开源|知识产权|原创|往届|既有作品|一稿多投|AI\s*(?:工具|辅助|生成)|人工智能(?:工具|声明|披露)|查重')),
)


def extract_deep_insights(lines):
    insights = []
    seen = set()
    for ln in lines or ():
        txt = ln.get('text', '').strip()
        if len(txt) < 6 or len(txt) > 220:
            continue
        for cat, pat in _DEEP_PATTERNS:
            if pat.search(txt):
                key = (cat, txt[:40])
                if key not in seen:
                    seen.add(key)
                    insights.append({'category': cat, 'line': ln['number'], 'quote': txt})
                break
        if len(insights) >= 8:
            break
    return insights


def _snapshot(url, final_url, raw, raw_text, text, title, content_type, origin):
    text = _normalize_text(text)
    if not text:
        raise _error('EMPTY', '未找到可读正文；登录或需要 JavaScript 的网页请手动摘录。')
    if len(text) > MAX_TEXT_CHARS:
        raise _error('TOO_LARGE', '规范化正文超过 50000 字符，未保存截断内容。')
    lines = [{'number': index, 'text': line} for index, line in enumerate(text.split('\n'), 1)]
    candidates = []
    for line in lines:
        txt = line['text']
        lowered = txt.lower()
        for field, words in _KEYWORDS.items():
            if not any(word in lowered for word in words):
                continue
            label = _LABELS[field]
            if field == 'online':
                has_off = bool(re.search(r'线下|现场|到场|on-site|offline', lowered))
                has_full_on = bool(re.search(r'全程线上|所有环节线上|纯线上', lowered))
                label = '含线下环节线索' if (has_off and not has_full_on) else '线上参赛线索'
            elif field == 'deliverables':
                if re.match(r'^\d{2}[｜|]\s*低门槛', txt):
                    continue
            candidates.append({'field': field, 'label': label, 'line': line['number'], 'quote': txt})
    return {'url': url, 'final_url': final_url, 'origin': origin,
            'fetched_at': datetime.now(timezone.utc).isoformat(), 'content_type': content_type,
            'raw_sha256': hashlib.sha256(raw).hexdigest(), 'raw_text': raw_text,
            'raw_base64': base64.b64encode(raw).decode('ascii'),
            'text_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
            'title': title, 'text': text, 'lines': lines, 'candidates': candidates,
            'deep_insights': extract_deep_insights(lines)}


def from_text(text: str, source_url: str) -> dict:
    """Record a manual excerpt. fetched_at is entry time, not remote verification."""
    url = normalize_url(source_url)
    if not isinstance(text, str) or not text.strip():
        raise _error('TEXT', '请提供手动摘录的原文。', 400)
    if len(text) > MAX_PASTED_CHARS:
        raise _error('TOO_LARGE', '手动摘录最多 16000 字符，未保存截断内容。', 400)
    try:
        raw = text.encode('utf-8')
    except UnicodeError:
        raise _error('TEXT', '摘录含无效字符。', 400) from None
    return _snapshot(url, url, raw, text, text, '手动摘录（未远程核实）', 'text/plain', 'pasted')


def _decode(raw, content_type):
    message = Message()
    message['Content-Type'] = content_type
    media_type = message.get_content_type()
    if media_type not in ('text/html', 'text/plain'):
        raise _error('CONTENT_TYPE', '仅支持公开 HTML 或纯文本；PDF 等格式请手动摘录。')
    charset = message.get_content_charset()
    if charset is None and media_type == 'text/html':
        match = re.search(br'<meta\b[^>]*\bcharset\s*=\s*[\x22\x27\s]*([a-zA-Z0-9_-]+)', raw[:8192], re.I)
        if match:
            charset = match.group(1).decode('ascii')
    try:
        decoded = raw.decode(charset or 'utf-8-sig')
    except (LookupError, UnicodeError):
        raise _error('ENCODING', '网页字符编码不受支持或内容损坏，请手动摘录。') from None
    if '\x00' in decoded:
        raise _error('CONTENT_TYPE', '来源不是可读取的文本。')
    return media_type, decoded


def _pdf_snapshot(url, final_url, raw):
    if not raw.startswith(b'%PDF-') or b'%%EOF' not in raw[-1024:]:
        raise _error('CONTENT_TYPE', 'PDF 文件不完整或格式无效。')
    worker = Path(__file__).with_name('pdf_text.py')
    root = worker.parent.parent
    interpreter = root / '.venv' / ('Scripts/python.exe' if sys.platform=='win32' else 'bin/python')
    try:
        run = subprocess.run([str(interpreter) if interpreter.is_file() else sys.executable,
                              '-I', str(worker)], input=raw, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=10, check=False)
    except subprocess.TimeoutExpired:
        raise _error('TIMEOUT', 'PDF 解析超时，可导入原文摘录。') from None
    if run.returncode == 2:
        raise _error('DEPENDENCY', 'PDF 读取依赖未安装，请按项目说明安装 pypdf。', 503)
    if run.returncode == 3:
        raise _error('ACCESS', 'PDF 受密码保护，请提供可公开阅读的规则文本。')
    if run.returncode == 4:
        raise _error('TOO_LARGE', 'PDF 超过 100 页或 50000 字符。')
    if run.returncode:
        raise _error('PDF', 'PDF 解析失败，可导入原文摘录。')
    pages = json.loads(run.stdout)
    page_lines = [(number,line) for number,page in enumerate(pages,1)
                  for line in _normalize_text(page).splitlines()]
    if not page_lines:
        raise _error('PDF_TEXT', 'PDF 未提取到文字层，请核对扫描件后导入摘录。')
    text = '\n'.join(line for _,line in page_lines)
    result = _snapshot(url, final_url, raw, '\f'.join(pages), text, '', 'application/pdf', 'fetched')
    for record,(number,_) in zip(result['lines'],page_lines):
        record['page'] = number
    return result


def _public_bytes(url, allowed_host=None, *, body=None):
    url = normalize_url(url)
    current = url
    deadline = time.monotonic() + NETWORK_SECONDS
    try:
        for hop in range(MAX_REDIRECTS + 1):
            host = urlsplit(current).hostname
            if allowed_host is not None and host != allowed_host:
                raise _error('ORIGIN', '动态资源跳转到其他站点。')
            addresses = _resolve(host, deadline)
            status, headers, raw = (_request(current, addresses[0], deadline)
                                    if body is None else _request(current, addresses[0], deadline, body))
            _remaining(deadline)
            if status in (301, 302, 303, 307, 308):
                if body is not None:
                    raise _error('REDIRECT', '目录查询发生跳转，请检查来源。', 502)
                if hop == MAX_REDIRECTS:
                    raise _error('REDIRECT', '来源跳转超过 3 次，请提供最终公开链接。')
                location = headers.get('Location')
                if not location or any(ord(c) <= 32 or ord(c) == 127 for c in location):
                    raise _error('REDIRECT', '来源返回了无效的跳转链接。', 502)
                current = normalize_url(urljoin(current, location))
                continue
            if status in (401, 403):
                raise _error('ACCESS', '网页要求登录或拒绝公开读取，请手动摘录。')
            if status != 200:
                raise _error('HTTP', '来源未返回可读取的成功响应。', 502)
            if len(raw) > MAX_RAW_BYTES:
                raise _error('TOO_LARGE', '原始网页超过 1 MiB，未保存截断内容。')
            if headers.get('Content-Encoding', 'identity').lower() not in ('', 'identity'):
                raise _error('ENCODING', '网页返回了不支持的压缩编码，请手动摘录。')
            return current, headers, raw
    except FlowError:
        raise
    except (TimeoutError, socket.timeout):
        raise _error('TIMEOUT', '来源读取超时，请稍后重试或手动摘录。', 502) from None
    except (OSError, http.client.HTTPException, ValueError):
        if time.monotonic() >= deadline:
            raise _error('TIMEOUT', '来源读取超时，请稍后重试或手动摘录。', 502) from None
        raise _error('NETWORK', '无法安全读取来源；请检查公开链接或手动摘录。', 502) from None


def _render_snapshot(url, current, raw, html, parser, media_type):
    node = shutil.which('node')
    if not node:
        raise _error('DEPENDENCY','动态网页读取需要本地 Node 和 Chromium。',503)
    assets = {}
    total = 0
    host = urlsplit(current).hostname
    for src in dict.fromkeys(parser.script_urls):
        if len(assets) >= 8:
            raise _error('DYNAMIC','动态页面的脚本过多，请提供可核验的静态规则或摘录。')
        resource = normalize_url(urljoin(current,src))
        if urlsplit(resource).hostname != host:
            raise _error('DYNAMIC','页面依赖外部脚本，请导入公开规则摘录。')
        final, headers, content = _public_bytes(resource, allowed_host=host)
        if resource != final or headers.get('Content-Type','').partition(';')[0].strip().lower() not in (
            'text/javascript','application/javascript','application/ecmascript','text/ecmascript'):
            raise _error('DYNAMIC','外部脚本格式或地址发生变化，请核对来源。')
        total += len(content)
        if total > MAX_RAW_BYTES*2:
            raise _error('TOO_LARGE','动态资源超过 2 MiB。')
        assets[resource] = base64.b64encode(content).decode('ascii')
    worker = Path(__file__).resolve().parents[1]/'tools'/'render-source.mjs'
    if not worker.is_file():
        raise _error('DEPENDENCY','动态网页渲染脚本缺失，请核对安装包。',503)
    try:
        run = subprocess.run([node,str(worker)],input=json.dumps(dict(url=current,html=html,assets=assets)).encode(),
                             stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=25)
    except subprocess.TimeoutExpired:
        raise _error('TIMEOUT','动态来源渲染超时。',502) from None
    except OSError:
        raise _error('DEPENDENCY','无法启动本地 Node 渲染进程。',503) from None
    if run.returncode:
        if run.stderr == b'PLAYWRIGHT_UNAVAILABLE':
            raise _error('DEPENDENCY','缺少 Playwright，请在赛途目录运行 npm ci。',503)
        if run.stderr == b'CHROMIUM_UNAVAILABLE':
            raise _error('DEPENDENCY','无法在沙箱中启动 Chromium，请检查浏览器安装及系统沙箱权限。',503)
        raise _error('DYNAMIC','未能完整读取动态正文，请核对公开静态规则或导入摘录。')
    try:
        view = json.loads(run.stdout)
        if not isinstance(view['title'], str) or not isinstance(view['text'], str):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        raise _error('DYNAMIC','动态来源渲染结果格式无效。',502) from None
    result = _snapshot(url,current,raw,html,view['text'],view['title'],media_type,'rendered')
    result['script_assets'] = assets
    result['assets_sha256'] = hashlib.sha256(json.dumps(assets,sort_keys=True).encode()).hexdigest()
    return result


def fetch_source(url: str, *, render=False) -> dict:
    url = normalize_url(url)
    from . import organizers
    event_id = organizers.modelscope_id(url)
    if event_id:
        endpoint = f'https://modelscope.cn/api/v1/competitions/{event_id}/detail'
        final, _, raw = _public_bytes(endpoint, allowed_host='modelscope.cn')
        title, text, gaps = organizers.modelscope_article(raw, event_id)
        result = _snapshot(url, url, raw, raw.decode('utf-8'), text, title, 'application/json', 'fetched')
        result.update(evidence_url=final, gaps=gaps)
        return result
    tc_id = organizers.tianchi_id(url)
    if tc_id:
        raw, record = _lookup_tianchi_record(tc_id)
        title, text, gaps = organizers.tianchi_article(record, tc_id)
        result = _snapshot(url, url, raw, raw.decode('utf-8', errors='replace'), text, title, 'application/json', 'fetched')
        result.update(gaps=gaps)
        return result
    df_id = organizers.datafountain_id(url)
    if df_id:
        endpoint = f'https://www.datafountain.cn/api/competitions/{df_id}'
        final, _, raw = _public_bytes(endpoint, allowed_host='www.datafountain.cn')
        title, text, gaps = organizers.datafountain_article(raw, df_id)
        result = _snapshot(url, url, raw, raw.decode('utf-8', errors='replace'), text, title, 'application/json', 'fetched')
        result.update(evidence_url=final, gaps=gaps)
        return result
    bd_id = organizers.aistudio_id(url)
    if bd_id:
        endpoint = f'https://aistudio.baidu.com/studio/match/detail?matchId={bd_id}'
        final, _, raw = _public_bytes(endpoint, allowed_host='aistudio.baidu.com')
        title, text, gaps = organizers.aistudio_article(raw, bd_id)
        result = _snapshot(url, url, raw, raw.decode('utf-8', errors='replace'), text, title, 'application/json', 'fetched')
        result.update(evidence_url=final, gaps=gaps)
        return result
    current, headers, raw = _public_bytes(url)
    content_type = headers.get('Content-Type', 'application/octet-stream')
    media_type = content_type.partition(';')[0].strip().lower()
    if media_type == 'application/pdf' or (media_type == 'application/octet-stream' and raw.startswith(b'%PDF-')):
        return _pdf_snapshot(url, current, raw)
    media_type, decoded = _decode(raw, content_type)
    if media_type == 'text/plain':
        if len(decoded) > MAX_PASTED_CHARS:
            raise _error('TOO_LARGE', '纯文本来源最多 16000 字符，未保存截断内容。')
        text, title = decoded, ''
    else:
        parser = _ReadableHTML()
        parser.feed(decoded)
        parser.close()
        if parser.login:
            raise _error('ACCESS', '网页含登录表单，无法确认公开正文，请手动摘录。')
        if render and parser.has_script:
            return _render_snapshot(url,current,raw,decoded,parser,media_type)
        text, title = ''.join(parser.fragments), ' '.join(''.join(parser.title_parts).split())
        if len(_normalize_text(text)) < 1200 and parser.pdf_urls:
            page_host = urlsplit(current).hostname
            for pdf_href in dict.fromkeys(parser.pdf_urls):
                try:
                    pdf_url = normalize_url(urljoin(current, pdf_href))
                    if urlsplit(pdf_url).hostname != page_host:
                        continue
                    p_final, p_headers, p_raw = _public_bytes(pdf_url, allowed_host=page_host)
                    if p_raw.startswith(b'%PDF-'):
                        pdf_snap = _pdf_snapshot(pdf_url, p_final, p_raw)
                        if pdf_snap.get('text'):
                            text = (text.strip() + '\n【附件章程正文】\n' + pdf_snap['text'])[:MAX_TEXT_CHARS - 200]
                            break
                except Exception:
                    continue
        if len(_normalize_text(text)) < 500 and re.search(
                r'enable\s+javascript|javascript\s+(?:is\s+)?required|(?:启用|开启)\s*javascript', text, re.I):
            raise _error('DYNAMIC', '网页需要 JavaScript 才能显示正文，请手动摘录。')
    result = _snapshot(url, current, raw, decoded, text, title, media_type, 'fetched')
    if media_type == 'text/html':
        host = urlsplit(current).hostname or ''
        if host.endswith('pan.baidu.com') or '请输入提取码' in title:
            result.update(title='', quality='insufficient', gaps=['通知附件位于网盘（需提取码），请打开官方链接查看。'])
        elif len(result['text']) < 200 and '环境异常' in result['text']:
            result.update(title='', quality='insufficient', gaps=['公众号页面需在浏览器完成访问验证后查看。'])
        elif len(result['text']) < 120 and parser.has_script and not result['candidates']:
            result.update(quality='insufficient', gaps=['页面只有导航或加载提示，待补赛事规则正文。'])
    return result


def fetch_modelscope_listing():
    from .organizers import modelscope_listing
    endpoint = 'https://modelscope.cn/api/v1/dolphin/races'
    payload = {'PageSize': 8, 'PageNumber': 1, 'Sort': 'Default', 'Query': '',
               'Criterion': [{'Category': 'EventType', 'Predicate': 'contains', 'StringValues': ['competition']}]}
    entries = {}
    for page in (1, 2):
        payload['PageNumber'] = page
        _, _, raw = _public_bytes(endpoint, allowed_host='modelscope.cn', body=json.dumps(payload).encode())
        rows, total = modelscope_listing(raw)
        previous = len(entries)
        for url, entry in rows:
            entries.setdefault(url, dict(entry, listing_rank=len(entries) + 1))
        if len(entries) >= total or not rows or previous == len(entries):
            break
    return entries


_TIANCHI_LOCK = threading.Lock()
_TIANCHI_RECORDS = {}


def _lookup_tianchi_record(race_id):
    with _TIANCHI_LOCK:
        hit = _TIANCHI_RECORDS.get(str(race_id))
    if hit:
        return json.dumps(hit, ensure_ascii=False).encode('utf-8'), hit
    fetch_tianchi_listing()
    with _TIANCHI_LOCK:
        hit = _TIANCHI_RECORDS.get(str(race_id))
    if hit:
        return json.dumps(hit, ensure_ascii=False).encode('utf-8'), hit
    raise _error('NOT_FOUND', '未在天池当前活跃赛事列表中找到该赛题，请直接打开原链接查看。', 422)


def fetch_tianchi_listing():
    from .organizers import tianchi_listing
    endpoint = 'https://tianchi.aliyun.com/competition/proxy/api/competition/api/race/listBrief?pageNum=1&pageSize=16&state=1'
    _, _, raw = _public_bytes(endpoint, allowed_host='tianchi.aliyun.com')
    rows = tianchi_listing(raw)
    entries = {}
    with _TIANCHI_LOCK:
        for url, item in rows:
            rec = item.pop('record', None)
            if isinstance(rec, dict) and rec.get('raceId') is not None:
                _TIANCHI_RECORDS[str(rec['raceId'])] = rec
            entries.setdefault(url, dict(item, listing_rank=len(entries) + 1))
    return entries


def fetch_datafountain_listing():
    from .organizers import datafountain_listing
    endpoint = 'https://www.datafountain.cn/api/competitions?search=&state=in_service&page=1&per_page=15&sort=latest'
    _, _, raw = _public_bytes(endpoint, allowed_host='www.datafountain.cn')
    entries = {}
    for url, item in datafountain_listing(raw):
        entries.setdefault(url, dict(item, listing_rank=len(entries) + 1))
    return entries


def fetch_aistudio_listing():
    from .organizers import aistudio_listing
    endpoint = 'https://aistudio.baidu.com/studio/match/list?pageNo=1&pageSize=16&matchStatus=1'
    _, _, raw = _public_bytes(endpoint, allowed_host='aistudio.baidu.com')
    entries = {}
    for url, item in aistudio_listing(raw):
        entries.setdefault(url, dict(item, listing_rank=len(entries) + 1))
    return entries
