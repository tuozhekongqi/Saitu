import hmac
import os
import shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import secrets
import threading
from urllib.parse import urlsplit

from .discovery import Discovery
from .engine import Engine
from .executor import ROOT, UnifiedExecutor, capabilities
from .ideation import critique_idea, suggest_topics
from .materials import build_submission_materials
from .preferences import PRESET_TOPICS, PROVINCES, save_merged_preferences
from .provider import Provider
from .radar import Radar
from .research import ResearchStore, suggest_fields_from_snapshot
from .store import DEFAULT_PROJECT_BUDGET, FlowError, Store
from .workflows import BUILTIN_FEED_META, recheck, run

DEFAULT_SOURCES = (
    ('中国大学生计算机设计大赛', 'https://jsjds.blcu.edu.cn/dsdt.htm'),
    ('挑战杯', 'https://www.tiaozhanbei.net/tzb/notice'),
    ('蓝桥杯全国软件和信息技术大赛', 'https://dasai.lanqiao.cn/notices/'),
    ('全国大学生数学建模竞赛', 'https://www.mcm.edu.cn/'),
    ('魔搭开发者赛事', 'https://modelscope.cn/events'),
    ('计算机设计大赛省级赛通知', 'https://jsjds.blcu.edu.cn/info/1041/2334.htm'),
    ('阿里云天池大赛', 'https://tianchi.aliyun.com/competition/gameList/activeList'),
    ('DataFountain 大数据竞赛', 'https://www.datafountain.cn/competitions'),
    ('百度飞桨大赛', 'https://aistudio.baidu.com/competition'),
    ('科大讯飞 AI 开发者大赛', 'https://challenge.xfyun.cn/'),
)


def runner_config():
    from .isolated import DockerRunner, IsolationError
    image = os.getenv('SAITU_RUNNER_IMAGE', '').strip()
    try:
        DockerRunner(image)
    except IsolationError:
        image = ''
    return {'image': image, 'docker': bool(shutil.which('docker'))}


class WorkbenchServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, root, *, start_worker=True, executor=None, verifier=None, source_reader=None):
        self.store = Store(root)
        self.research = ResearchStore(self.store, source_reader)
        self.discovery = Discovery(self.store, source_reader)
        self.provider = Provider(self.store)
        from .lifecycle import Lifecycle
        self.lifecycle = Lifecycle(self.store)
        from .p0_workflow import P0Workflow
        self.p0 = P0Workflow(self.store,self.provider)
        from .engineering import Plans
        from .dispatch import Dispatch
        self.plans = Plans(self.store)
        from .plan_execution import PlanExecution
        self.plan_execution = PlanExecution(self.plans,self.p0)
        self.dispatch = Dispatch(self.store,self.provider.gateway.ledger)
        from .watch import Watch
        self.watch = Watch(self.store,source_reader) if source_reader else Watch(self.store)
        self.watch_stop = threading.Event()
        self.radar = Radar(self.discovery, self.research, provider=self.provider)
        self.engine = Engine(self.store, executor or UnifiedExecutor(self.provider, store=self.store, research=self.research), verifier)
        self.token = secrets.token_urlsafe(32)
        super().__init__(address, Handler)
        if start_worker:
            existing = {s['url'] for s in self.discovery.overview()['sources']}
            for name, url in DEFAULT_SOURCES:
                if url not in existing:
                    self.discovery.configure(name, url, 12, True)
            self.engine.start()
            self.p0.launch()
            def plan_loop():
                import logging
                while not self.watch_stop.is_set():
                    try:self.plan_execution.tick()
                    except Exception as exc:logging.getLogger(__name__).warning("Plan scheduler: %s", type(exc).__name__)
                    self.watch_stop.wait(2)
            threading.Thread(target=plan_loop,daemon=True,name="v07-plan").start()
            def watch_loop():
                while not self.watch_stop.is_set():
                    try:self.watch.poll()
                    except Exception:pass
                    self.watch_stop.wait(30)
            threading.Thread(target=watch_loop,daemon=True,name="v06-watch").start()
            threading.Thread(target=self.discovery.run, name='contest-discovery', daemon=True).start()

    def server_close(self):
        self.engine.stopping.set()
        self.p0.stop.set()
        self.watch_stop.set()
        self.discovery.stop.set()
        super().server_close()
        worker = getattr(self.p0, 'thread', None)
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=32)


class Handler(BaseHTTPRequestHandler):
    server_version = 'ContestWorkbench/0.2'
    protocol_version = 'HTTP/1.0'

    def log_message(self, format, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def send(self, body, status=200, content_type='application/json; charset=utf-8', headers=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Frame-Options', 'SAMEORIGIN')
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        try:
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            pass

    def guard(self, write=False):
        port = self.server.server_address[1]
        hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
        host = self.headers.get('Host', '')
        if host not in hosts:
            raise FlowError('HOST', '无效的本地服务地址。', 403)
        if self.headers.get('Sec-Fetch-Site') == 'cross-site':
            raise FlowError('ORIGIN', '不接受其他网站发起的请求。', 403)
        if write:
            origin = self.headers.get('Origin')
            if origin and origin not in {'http://' + h for h in hosts}:
                raise FlowError('ORIGIN', '不接受跨站写入。', 403)
            token = self.headers.get('X-Contest-Token') or self.headers.get('X-Radar-Token') or ''
            if not hmac.compare_digest(token, self.server.token):
                raise FlowError('TOKEN', '会话已更新，请刷新页面后重试。', 403)
            if self.headers.get_content_type() != 'application/json':
                raise FlowError('CONTENT_TYPE', '请求必须为 JSON。', 415)
            if self.headers.get('Transfer-Encoding'):
                raise FlowError('BODY', '不支持流式请求体。', 400)

    def body(self, limit=65536):
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= limit:
                raise ValueError()
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError()
            result = json.loads(raw.decode('utf-8'))
            if not isinstance(result, dict):
                raise ValueError()
            return result
        except (ValueError, UnicodeError, TimeoutError):
            raise FlowError('BODY', '请求需为不超过 64 KB 的完整 JSON 对象。', 400) from None

    def fail(self, exc):
        if isinstance(exc, FlowError):
            self.send({'error': {'code': exc.code, 'message': str(exc)}}, exc.status)
        else:
            self.send({'error': {'code': 'INTERNAL', 'message': '服务未能完成请求，已保留现有记录。'}}, 500)

    def discard_rejected_body(self):
        # Clients can send the JSON before the guard rejects the request.
        # Read only bounded, framed bytes before closing the connection.
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if 0 < size <= 65536 and not self.headers.get('Transfer-Encoding'):
                self.connection.settimeout(0.25)
                self.rfile.read(size)
        except (ValueError, OSError):
            pass
        finally:
            self.connection.settimeout(15)

    def do_GET(self):
        try:
            self.guard()
            path = urlsplit(self.path).path
            store = self.server.store
            if path == '/api/bootstrap':
                all_sources = self.server.discovery.overview()['sources']
                custom_sources = [s for s in all_sources if s['url'] not in BUILTIN_FEED_META]
                return self.send({
                    'token': self.server.token,
                    'capabilities': capabilities(self.server.provider),
                    'runner': runner_config(),
                    'projects': store.list(),
                    'budget': store.budget(),
                    'provider': self.server.provider.public(),
                    'presets': {'topics': PRESET_TOPICS, 'provinces': list(PROVINCES)},
                    'custom_sources': custom_sources,
                })
            plan_match = re.fullmatch(r'/api/projects/([a-f0-9-]{36})/plans',path)
            if plan_match:return self.send({'plans':self.server.plans.list(plan_match[1])})
            if path == '/api/v06/watch':return self.send(self.server.watch.status())
            if path == '/api/v06/dispatch':return self.send({'jobs':self.server.dispatch.list()})
            unified_match = re.fullmatch(r'/api/projects/([a-f0-9-]{36})/unified',path)
            if unified_match:
                from .unified import summary
                return self.send(summary(store,self.server.p0,unified_match[1]))
            kit = re.fullmatch(r'/api/projects/([a-f0-9-]{36})/components/([a-f0-9]{64})', path)
            if kit:
                from .component_library import archive
                project = store.get(kit[1])
                if project['spec_hash'] != kit[2]:
                    raise FlowError('STALE_REVISION', '请刷新后下载当前设计的组件。')
                return self.send(archive(project), content_type='application/zip',
                                 headers={'Content-Disposition':'attachment; filename="Saitu-Components.zip"'})
            p0_match = re.fullmatch(r'/api/projects/([a-f0-9-]{36})/multifile(?:/([a-f0-9]{32})(/package|/candidate)?)?',path)
            if p0_match:
                pid,rid,pack=p0_match.groups()
                if pack:
                    return self.send(self.server.p0.download(pid,rid,candidate=pack=='/candidate'),content_type='application/zip',headers={'Content-Disposition':'attachment; filename="multifile-project.zip"'})
                return self.send(self.server.p0.get(pid,rid) if rid else {'runs':self.server.p0.list(pid)})
            if path == '/api/advanced/status':
                return self.send({'model_calls':self.server.provider.gateway.ledger.records(), 'assets':self.server.lifecycle.assets(), 'handoffs':self.server.lifecycle.handoffs(), 'followups':self.server.lifecycle.followups()})
            asset_match = re.fullmatch(r'/api/advanced/assets/([a-f0-9]{64})', path)
            if asset_match:
                return self.send(self.server.lifecycle.read_asset(asset_match.group(1)),content_type='application/zip',headers={'Content-Disposition':'attachment; filename=archived-project.zip'})
            if path == '/api/projects':
                return self.send({'projects': store.list()})
            research = self.server.research
            if path == '/api/discovery':
                overview = self.server.radar.overview()
                overview['changes'] = self.server.discovery.bookmark_changes()
                return self.send(overview)
            if path == '/api/preferences':
                return self.send({'preferences': self.server.radar.current_preferences()})
            if path == '/api/profile':
                prof = research.profile()
                prof['radar_preferences'] = self.server.radar.current_preferences()
                return self.send(prof)
            if path == '/api/opportunities':
                opps = research.list()
                for item in opps:
                    b = research.brief(item['id']).get('brief')
                    if b and b.get('current'):
                        item['has_current_brief'] = True
                        item['brief_objective'] = b.get('objective', '')
                    full_opp = research.get(item['id'])
                    sug = suggest_fields_from_snapshot(full_opp.get('current'), full_opp['source_url']) if full_opp.get('current') else {}
                    rev_dl = (full_opp.get('review') or {}).get('fields', {}).get('deadline', {}).get('value') if full_opp.get('review_current') else None
                    item['deadline'] = rev_dl or (sug.get('deadline') or {}).get('value') or ''
                return self.send({'opportunities': opps})
            evidence_match = re.fullmatch(r'/api/evidence/([0-9a-f]{64})', path)
            if evidence_match:
                return self.send(self.server.radar.snapshot(evidence_match[1]))
            brief_match = re.fullmatch(r'/api/opportunities/([a-f0-9-]{36})/brief', path)
            if brief_match:
                return self.send(research.brief(brief_match[1]))
            source_match = re.fullmatch(r'/api/opportunities/([a-f0-9-]{36})(?:/snapshots/([a-f0-9-]{36}))?', path)
            if source_match:
                oid, sid = source_match.groups()
                if sid:
                    return self.send(research.snapshot(oid, sid))
                detail = research.get(oid)
                detail['radar'] = self.server.radar.for_detail(detail)
                if detail.get('current'):
                    detail['suggested_fields'] = suggest_fields_from_snapshot(detail['current'], detail['source_url'])
                return self.send(detail)
            office_match = re.fullmatch(r'/api/projects/([a-f0-9-]{36})/materials/(PROPOSAL\.docx|PITCH\.pptx)', path)
            if office_match:
                pid, filename = office_match.groups()
                p, _, delivery = self.server.engine.verified_artifact(pid)
                if not any(x['name']=='materials/'+filename for x in p['artifact']['files']):
                    raise FlowError('NOT_FOUND','材料未生成。',404)
                mime = 'application/vnd.openxmlformats-officedocument.' + ('wordprocessingml.document' if filename.endswith('.docx') else 'presentationml.presentation')
                return self.send((delivery/'materials'/filename).read_bytes(),content_type=mime,headers={'Content-Disposition':f'attachment; filename="{filename}"'})
            mat_match = re.fullmatch(r'/api/projects/([a-f0-9-]{36})/materials/([A-Z_]+\.md)', path)
            if mat_match:
                pid, mname = mat_match.groups()
                if mname not in ('PROPOSAL.md', 'PITCH_OUTLINE.md', 'AI_DISCLOSURE.md', 'SUBMISSION_CHECKLIST.md'):
                    raise FlowError('NOT_FOUND', '材料不存在。', 404)
                p, _, delivery = self.server.engine.verified_artifact(pid)
                mfile = delivery / 'materials' / mname
                if mfile.is_file():
                    return self.send({'name': mname, 'content': mfile.read_text(encoding='utf-8')})
                synthesized = build_submission_materials(p, p['artifact']['attempt_id'], p['artifact'].get('validation') or {})
                return self.send({'name': mname, 'content': synthesized[mname][1]})
            match = re.fullmatch(r'/api/projects/([a-f0-9-]{36})(?:/(preview|package|evidence/([a-zA-Z0-9_.-]+)))?', path)
            if match:
                pid, action, filename = match.groups()
                if not action:
                    return self.send(store.get(pid))
                p, base, delivery = self.server.engine.verified_artifact(pid)
                if action == 'package':
                    return self.send((base / 'delivery.zip').read_bytes(), content_type='application/zip',
                                     headers={'Content-Disposition': 'attachment; filename="contest-project.zip"'})
                if action == 'preview':
                    return self.send((delivery / 'app/index.html').read_bytes(), content_type='text/html; charset=utf-8', headers={
                        'Content-Security-Policy': "sandbox allow-scripts allow-downloads; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'; frame-src 'none'; object-src 'none'"})
                if filename not in ('desktop.png', 'mobile.png', 'validation.json', 'run.json'):
                    raise FlowError('NOT_FOUND', '证据不存在。', 404)
                file = delivery / 'evidence' / filename
                if not file.is_file():
                    raise FlowError('NOT_FOUND', '证据不存在。', 404)
                return self.send(file.read_bytes(), content_type='image/png' if filename.endswith('.png') else 'application/json; charset=utf-8')
            web = {
                '/engineering': 'engineering.html', '/engineering.js': 'engineering.js',
                '/multifile': 'multifile.html', '/multifile.js': 'multifile.js',
                '/': 'index.html', '/index.html': 'index.html', '/app.js': 'app.js',
                '/styles.css': 'styles.css', '/saitu-mark.svg': 'saitu-mark.svg',
                '/research': 'research.html', '/research.html': 'research.html',
                '/research.js': 'research.js', '/research.css': 'research.css',
                '/bright.css': 'bright.css', '/navigation.js': 'navigation.js',
                '/discovery': 'discovery.html', '/discovery.js': 'discovery.js',
                '/fonts/Geist-Variable.woff2': 'fonts/Geist-Variable.woff2',
            }
            if path in web:
                file = ROOT / 'apps/web' / web[path]
                if not file.is_file():
                    raise FlowError('UI_UNAVAILABLE', '前端尚未交付。', 503)
                types = {
                    '.html': 'text/html; charset=utf-8',
                    '.js': 'text/javascript; charset=utf-8',
                    '.css': 'text/css; charset=utf-8',
                    '.svg': 'image/svg+xml',
                    '.png': 'image/png',
                    '.woff2': 'font/woff2',
                }
                return self.send(file.read_bytes(), content_type=types[file.suffix], headers={
                    'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'self'; form-action 'self'"})
            raise FlowError('NOT_FOUND', '请求不存在。', 404)
        except Exception as exc:
            self.fail(exc)

    def do_POST(self):
        try:
            path = urlsplit(self.path).path
            limit = 1048576 if path.endswith(('/multifile', '/multifile/preview')) else (524288 if path == '/api/run' else 65536)
            try:
                self.guard(write=True)
            except FlowError:
                self.discard_rejected_body()
                raise
            body = self.body(limit=limit)
            store = self.server.store
            research = self.server.research
            design_match = re.fullmatch(r'/api/projects/([a-f0-9-]{36})/business', path)
            if design_match:
                project = store.get(design_match[1])
                revision = body.get('revision')
                if type(revision) is not int or revision != project['revision'] or project['phase'] != 'draft':
                    raise FlowError('STALE_REVISION','仅能细化当前待审版本，请刷新。')
                if not project['proposal'].get('plan') or project.get('rules_outdated'):
                    raise FlowError('RULES_CHANGED','请先更新构想，核对最新赛事依据。')
                if body.get('allow_paid') is True:
                    from .business_spec import refine
                    design = refine(self.server.p0, project)
                    return self.send(store.save_business(project['id'], revision, design, 'model'))
                return self.send(store.save_business(project['id'], revision, body.get('design'), 'manual'))
            if path == '/api/v06/watch':return self.send({'id':self.server.watch.add(body.get('url'),body.get('role'),body.get('hours',24))},201)
            if path == '/api/v06/watch/seen':self.server.watch.mark_seen(body.get('id'));return self.send({'ok':True})
            plan_match = re.fullmatch(r'/api/projects/([a-f0-9-]{36})/plans',path)
            if plan_match:return self.send(self.server.plans.create(plan_match[1],body.get('revision'),body.get('tasks')),201)
            bind_match = re.fullmatch(r'/api/projects/([a-f0-9-]{36})/plans/([a-f0-9]{32})/bind',path)
            if bind_match:
                return self.send(self.server.plan_execution.bind(bind_match[1],bind_match[2],body.get('task'),body.get('run'),body.get('basis')))
            if re.fullmatch(r'/api/projects/[a-f0-9-]{36}/multifile/preview',path):
                from .p0_workflow import contract
                checked = contract(body.get('contract'))
                return self.send({'public_cases':len(checked['cases']), 'holdout_cases':len(checked['holdout_cases']),
                                  'attempts':checked['attempts'], 'entrypoint':checked['argv'], 'protocol':checked['protocol']})
            draft_match = re.fullmatch(r'/api/projects/([a-f0-9-]{36})/multifile/draft', path)
            if draft_match:
                from .contract_draft import generate
                return self.send(generate(self.server.p0, draft_match[1], body.get('revision'), body.get('image'),
                                          allow_paid=body.get('allow_paid') is True))
            p0_match = re.fullmatch(r'/api/projects/([a-f0-9-]{36})/multifile(?:/([a-f0-9]{32})/(start|cancel|accept|recover|pause|iterate))?',path)
            if p0_match:
                pid,rid,action=p0_match.groups()
                if not rid:
                    if type(body.get('revision')) is not int: raise FlowError('REVISION_REQUIRED','请提供当前项目版本。',400)
                    return self.send(self.server.p0.prepare(pid,body['revision'],body.get('contract',{}),draft_id=body.get('draft_id')),201)
                if action=='start': return self.send(self.server.p0.start(pid,rid,body.get('basis')))
                if action=='cancel': return self.send(self.server.p0.cancel(pid,rid))
                if action=='pause': return self.send(self.server.p0.pause(pid,rid))
                if action=='iterate': return self.send(self.server.p0.iterate(
                    pid, rid, body.get('basis'), allow_model=body.get('allow_model') is True))
                if action=='recover': return self.send(self.server.p0.recover(
                    pid, rid, body.get('basis'), allow_model=body.get('allow_model') is True))
                return self.send(self.server.p0.accept(pid,rid,body.get('archive_sha256')))
            if path == '/api/run':
                return self.send(run(self.server.radar, body.get('mode'), body.get('query', ''), body.get('seen')))
            if path == '/api/recheck':
                url = body.get('url')
                if not isinstance(url, str):
                    raise FlowError('INPUT', '请选择要复查的公告。', 400)
                return self.send(recheck(self.server.radar, url))
            if path == '/api/provider/detect':
                return self.send(self.server.provider.detect(body))
            if path == '/api/provider':
                with self.server.radar.lock:
                    self.server.provider.configure(body)
                pub = self.server.provider.public()
                pub['capabilities'] = capabilities(self.server.provider)
                return self.send(pub)
            if path == '/api/preferences':
                saved = save_merged_preferences(store, research, body)
                return self.send({'ok': True, 'preferences': saved})
            if path == '/api/bookmarks':
                self.server.discovery.bookmark(body.get('url'), body.get('saved'))
                return self.send({'ok': True})
            if path == '/api/discovery/screen':
                self.server.radar.screen(body.get('urls'))
                return self.send(self.server.radar.overview())
            if path == '/api/discovery/sources':
                res = self.server.discovery.configure(body.get('title'), body.get('url'), body.get('hours', 12), body.get('enabled', True))
                res['custom_sources'] = [s for s in res['sources'] if s['url'] not in BUILTIN_FEED_META]
                return self.send(res)
            if path == '/api/discovery/sources/remove':
                sid = body.get('id')
                if not isinstance(sid, str) or not re.fullmatch(r'[a-f0-9-]{36}', sid):
                    raise FlowError('INPUT', '监测源编号无效。', 400)
                res = self.server.discovery.remove_source(sid)
                res['custom_sources'] = [s for s in res['sources'] if s['url'] not in BUILTIN_FEED_META]
                return self.send(res)
            poll_match = re.fullmatch(r'/api/discovery/sources/([a-f0-9-]{36})/poll', path)
            if poll_match:
                self.server.discovery.poll(poll_match[1])
                return self.send(self.server.discovery.overview())
            if path == '/api/profile':
                return self.send(research.save_profile(body.get('revision'), body.get('profile')))
            if path == '/api/opportunities':
                opp = research.create(body.get('title'), body.get('source_url'))
                if body.get('from_radar'):
                    opp = research.hydrate_from_radar(opp['id'])
                    opp['radar'] = self.server.radar.for_detail(opp)
                    if opp.get('current'):
                        opp['suggested_fields'] = suggest_fields_from_snapshot(opp['current'], opp['source_url'])
                return self.send(opp, 201)
            brief_match = re.fullmatch(r'/api/opportunities/([a-f0-9-]{36})/brief', path)
            if brief_match:
                return self.send(research.create_brief(brief_match[1], body.get('revision'), body.get('objective')))
            if path == '/api/opportunities/unfollow':
                target_url = body.get('source_url') or ''
                for o in research.list():
                    if o['source_url'] == target_url:
                        research.delete(o['id'])
                if target_url:
                    try:
                        self.server.discovery.bookmark(target_url, False)
                    except FlowError:
                        pass
                return self.send({'ok': True})
            source_match = re.fullmatch(r'/api/opportunities/([a-f0-9-]{36})/(source|review|quick-review|delete|ideate)', path)
            if source_match:
                oid, action = source_match.groups()
                if action == 'delete':
                    return self.send(research.delete(oid))
                if action == 'ideate':
                    detail = research.get(oid)
                    rad_info = self.server.radar.for_detail(detail)
                    prefs = self.server.radar.current_preferences()
                    mode = body.get('mode') or 'suggest'
                    if mode == 'critique':
                        return self.send(critique_idea(detail, rad_info, body.get('objective', ''), provider=self.server.provider))
                    return self.send(suggest_topics(detail, rad_info, prefs, provider=self.server.provider))
                if action == 'source':
                    return self.send(research.import_source(oid, body.get('revision'), body.get('mode'), body.get('text')))
                if action == 'quick-review':
                    detail = research.quick_save_rules(oid, body.get('fields') or {})
                    detail['radar'] = self.server.radar.for_detail(detail)
                    if detail.get('current'):
                        detail['suggested_fields'] = suggest_fields_from_snapshot(detail['current'], detail['source_url'])
                    return self.send(detail)
                return self.send(research.confirm(oid, body.get('revision'), body.get('text_sha256'), body.get('official_confirmed'), body.get('fields')))
            if path == '/api/advanced/archive':
                if body.get('run_id'):
                    from .unified import archive_release
                    return self.send(archive_release(self.server.lifecycle,self.server.p0,body.get('project_id'),body.get('run_id')))
                return self.send(self.server.lifecycle.archive(self.server.engine, body.get('project_id')))
            if path == '/api/advanced/handoff':
                if body.get('run_id'):
                    from .unified import prepare_handoff
                    return self.send(prepare_handoff(self.server.lifecycle,self.server.p0,body.get('project_id'),body.get('run_id'),body.get('manifest_hash')))
                return self.send(self.server.lifecycle.prepare(self.server.engine, body.get('project_id'),body.get('manifest_hash')))
            if path == '/api/advanced/manual-receipt':
                return self.send(self.server.lifecycle.mark_manual(body.get('handoff_id'),body.get('state'),body.get('evidence')))
            if path == '/api/advanced/followup':
                return self.send({'id':self.server.lifecycle.schedule(body.get('handoff_id'),body.get('note'),body.get('due_epoch'))})
            if path == '/api/projects':
                opp_id = body.get('opportunity_id')
                objective = body.get('objective')
                opp = brief_obj = radar_info = None
                if opp_id:
                    if not isinstance(opp_id, str) or not re.fullmatch(r'[a-f0-9-]{36}', opp_id):
                        raise FlowError('INPUT', '关联赛事编号无效。', 400)
                    opp = research.get(opp_id)
                    brief_obj = research.brief(opp_id).get('brief')
                    radar_info = self.server.radar.for_detail(opp)
                proj = store.create(
                    body.get('title'),
                    body.get('budget_limit', DEFAULT_PROJECT_BUDGET),
                    opportunity=opp,
                    brief=brief_obj,
                    radar=radar_info,
                    objective=objective,
                    custom=bool(body.get('custom')),
                )
                return self.send(proj, 201)
            proj_direct = re.fullmatch(r'/api/projects/([a-f0-9-]{36})/(delete|update)', path)
            if proj_direct:
                pid, p_act = proj_direct.groups()
                if p_act == 'delete':
                    return self.send(store.delete(pid))
                cur = store.get(pid)
                opp = brief_obj = radar_info = None
                opp_id = cur.get('opportunity_id')
                if opp_id:
                    try:
                        opp = research.get(opp_id)
                        brief_obj = research.brief(opp_id).get('brief')
                        radar_info = self.server.radar.for_detail(opp)
                    except FlowError:
                        pass
                return self.send(store.update_idea(pid, body.get('title', cur['title']), body.get('objective', cur['brief']),
                                                   opportunity=opp, brief=brief_obj, radar=radar_info, route=body.get('route', 'auto')))
            match = re.fullmatch(r'/api/projects/([a-f0-9-]{36})/(approve|run|cancel|accept|revise|recheck|repair)', path)
            if not match:
                raise FlowError('NOT_FOUND', '操作不存在。', 404)
            pid, action = match.groups()
            revision = body.get('revision')
            if type(revision) is not int:
                raise FlowError('REVISION_REQUIRED', '请提供当前项目版本。', 400)
            if action == 'recheck':
                return self.send(self.server.engine.recheck(pid, revision))
            if action == 'approve':
                p = store.approve(pid, revision, body.get('spec_hash'))
            elif action in ('run', 'repair'):
                caps = capabilities(self.server.provider)
                if not caps['model']['available'] or not caps['browser']['available']:
                    raise FlowError('DEPENDENCY', caps['model']['reason'] if not caps['model']['available'] else caps['browser']['reason'])
                if body.get('force_retry') or action == 'repair':
                    cur_p = store.prepare_retry(pid, revision, repair=action == 'repair')
                    revision = cur_p['revision']
                cur_p = store.get(pid, full=False)
                p = store.start(pid, revision)
            elif action == 'revise':
                caps = capabilities(self.server.provider)
                if not caps['model']['available'] or not caps['browser']['available']:
                    raise FlowError('DEPENDENCY', caps['model']['reason'] if not caps['model']['available'] else caps['browser']['reason'])
                p = store.revise(pid, revision, body.get('instruction'))
            elif action == 'cancel':
                p = store.cancel(pid, revision)
            else:
                self.server.engine.verified_artifact(pid)
                p = store.accept(pid, revision, body.get('manifest_hash'))
            self.send(p)
        except Exception as exc:
            self.fail(exc)
