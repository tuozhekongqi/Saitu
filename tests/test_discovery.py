import tempfile
import unittest
from unittest.mock import Mock

from contest import sources
from contest.discovery import Discovery, candidate_kind
from contest.research import ResearchStore
from contest.radar import Radar, checked_result, past_registration, read_result
from contest.store import encoded
from contest.store import FlowError, Store


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        self.research = ResearchStore(self.store)
        self.reader = Mock()
        self.reader.normalize_url = sources.normalize_url
        self.url = 'https://example.com/events/'
        self.reader.fetch_source.return_value = dict(content_type='text/html',final_url=self.url,
            raw_text='<a href="1">AI <b>挑战赛</b></a><a href="1#detail">AI 挑战赛</a>'
                     '<a href="//elsewhere.example/c">外部比赛</a><a href="2">登录</a>')
        self.d = Discovery(self.store,self.reader)
        self.feed = self.d.configure('合成活动目录',self.url,2,True)['sources'][0]['id']

    def test_due_poll_preserves_provenance_and_deduplicates_after_restart(self):
        self.assertTrue(self.d.poll())
        self.assertFalse(self.d.poll())
        candidates = self.d.overview()['candidates']
        self.assertEqual(len(candidates),1)
        c = candidates[0]
        self.assertEqual((c['url'],c['listing_url'],c['title']), (self.url+'1',self.url,'AI 挑战赛'))
        self.assertEqual(self.research.list(),[])
        p = self.research.create(c['title'],c['url'])
        other = Discovery(self.store,self.reader)
        other.poll(self.feed)
        latest = other.overview()['candidates']
        self.assertEqual(len(latest),1)
        self.assertEqual((latest[0]['opportunity_id'],latest[0]['found_at']), (p['id'],c['found_at']))

    def test_failure_preserves_history_and_can_disable_schedule(self):
        self.d.poll()
        self.reader.fetch_source.side_effect = FlowError('SOURCE_TIMEOUT','读取超时')
        with self.assertRaises(FlowError):
            self.d.poll(self.feed)
        result = self.d.configure('活动目录',self.url,4,False)
        self.assertEqual(len(result['sources']),1)
        self.assertEqual(result['sources'][0]['error'],'读取超时')
        self.assertEqual(len(result['candidates']),1)
        with self.store.tx() as db:
            db.execute('UPDATE discovery_sources SET due=0')
        self.assertFalse(self.d.poll())

    def test_live_claim_excludes_manual_poll_and_worker(self):
        with self.store.tx() as db:
            db.execute("UPDATE discovery_sources SET lease='worker',lease_until=9999999999")
        with self.assertRaises(FlowError) as ctx:
            self.d.poll(self.feed)
        self.assertEqual(ctx.exception.code,'DISCOVERY_BUSY')
        self.assertFalse(self.d.poll())
        self.reader.fetch_source.assert_not_called()

    def test_notice_classification_is_not_an_open_for_entry_decision(self):
        self.assertEqual(candidate_kind('大赛获奖公告'), 'result_notice')
        self.assertEqual(candidate_kind('全国作品申报通知'), 'participation_notice')
        self.assertEqual(candidate_kind('竞赛工作会议'), 'unverified_notice')

    def test_ai_screen_preserves_evidence_and_rechecks_current_preferences(self):
        self.d.poll()
        self.reader.fetch_source.return_value={'text':'必须到场参加决赛。'}
        model=Mock(return_value=([{'id':0,'mode':'onsite_required','facts':{
            'format':'必须到场参加决赛','materials':'不存在的清单'}}],0.01))
        radar=Radar(self.d,self.research,model)
        self.research.save_profile(self.research.profile()['revision'],{'participation_format':'online'})
        radar.screen([self.url+'1'])
        candidate=radar.overview()['candidates'][0]
        self.assertTrue(candidate['screened'])
        self.assertEqual(candidate['facts'],{'format':'必须到场参加决赛'})
        self.assertIn('参赛形式不符',candidate['excluded'])
        self.research.save_profile(self.research.profile()['revision'],{'participation_format':'any'})
        self.assertEqual(radar.overview()['candidates'][0]['excluded'],'')
        radar.screen([self.url+'1'])
        model.assert_called_once()
        with self.assertRaises(FlowError):
            radar.screen(['https://example.com/not-listed'])

    def test_uncertain_date_or_missing_evidence_never_excludes(self):
        self.assertTrue(past_registration('报名截止：2020年3月1日'))
        self.assertTrue(past_registration('（2）报名截止时间为2020年3月1日18时（北京时间）。'))
        for text in ['比赛时间：2020年3月1日','原报名截止：2020年3月1日','报名截止：2999-01-01','报名截止：3月1日','报名截止：2020-03-01，现延期至另行通知']:
            self.assertFalse(past_registration(text))
        item={'kind':'news','kind_quote':'结果','mode':'online_only','facts':{'format':'线上'}}
        self.assertEqual(checked_result(item,{'text':'报名通知'}),{'facts':{},'news':'','mode':''})
        result=read_result({'result':encoded({'facts':{'region':'更多要求，参见《关于举办大赛的通知》。',
            'format':'参见具体文件','audience':'仅限在校本科生'},'mode':'onsite_required'})})
        self.assertEqual(result,{'facts':{'audience':'仅限在校本科生'},'mode':''})
        optional=read_result({'result':encoded({'facts':{'format':'线上报名，决赛可选择线下参加。'},'mode':'onsite_required'})})
        self.assertEqual(optional['mode'],'')


class RadarWorkbenchIntegrationTests(unittest.TestCase):
    def setUp(self):
        import threading
        from contest.server import WorkbenchServer
        self.temp = tempfile.TemporaryDirectory(prefix='saitu-radar-int-')
        self.addCleanup(self.temp.cleanup)
        self.reader = Mock(normalize_url=sources.normalize_url)
        self.server = WorkbenchServer(('127.0.0.1', 0), self.temp.name, start_worker=False, source_reader=self.reader)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._close)

    def _close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def req(self, method, path, body=None):
        import http.client, json
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_address[1], timeout=10)
        headers = {'Accept': 'application/json'}
        payload = None
        if body is not None:
            headers['Content-Type'] = 'application/json'
            headers['X-Contest-Token'] = self.server.token
            payload = json.dumps(body, ensure_ascii=False).encode('utf-8')
        conn.request(method, path, payload, headers)
        res = conn.getresponse()
        data = json.loads(res.read().decode('utf-8'))
        conn.close()
        self.assertIn(res.status, (200, 201), data)
        return data

    def test_radar_run_authority_preferences_sync_and_opportunity_handoff(self):
        directory = 'https://example.org/contests/'
        listing = (
            '<a href="wl">第十七届蓝桥杯全国软件和信息技术专业人才大赛报名通知</a>'
            '<a href="trap">全国青年软件创新赛报名通知</a>'
        )
        pages = {
            directory + 'wl': {
                'text': '报名时间：2026年10月1日至2099年12月1日\n参赛对象：全国高校在校本专科生及研究生均可报名，全程线上初赛。',
                'title': '第十七届蓝桥杯全国软件和信息技术专业人才大赛报名通知',
            },
            directory + 'trap': {
                'text': '报名时间：2026年10月1日至2099年12月1日\n承诺未获奖全额退费，转发集赞领证。',
                'title': '全国青年软件创新赛报名通知',
            },
        }
        self.reader.fetch_source.side_effect = lambda u: (
            {'content_type': 'text/html', 'raw_text': listing, 'final_url': u} if u == directory else pages[u]
        )
        # Configure rules-only mode so test is 100% deterministic offline
        self.req('POST', '/api/provider', {'kind': 'rules'})
        self.req('POST', '/api/discovery/sources', {'title': '测试综合赛事', 'url': directory, 'hours': 12, 'enabled': True})

        # Run batch filter workflow (/api/run) first with open quality_tier so body-level trap is inspected
        run_res = self.req('POST', '/api/run', {'mode': 'filter'})
        self.assertEqual(len(run_res['urls']), 2)

        overview0 = self.req('GET', '/api/discovery')
        by_slug0 = {c['url'].rsplit('/', 1)[-1]: c for c in overview0['candidates']}
        self.assertEqual(by_slug0['wl']['authority'], '教育部白名单')
        self.assertIn('商业保奖', by_slug0['trap']['excluded'])

        # Save radar preferences and verify bidirectional sync with /api/profile
        saved_pref = self.req('POST', '/api/preferences', {
            'topics': ['算法竞赛', '人工智能'],
            'participation_format': 'online',
            'identity': 'undergrad',
            'quality_tier': 'whitelist',
            'province': '浙江省',
        })['preferences']
        self.assertEqual(saved_pref['province'], '浙江')
        prof = self.req('GET', '/api/profile')
        self.assertEqual(prof['profile']['topics'], ['算法竞赛', '人工智能'])
        self.assertEqual(prof['profile']['participation_format'], 'online')
        self.assertEqual(prof['profile']['student_status'], 'student')
        self.assertEqual(prof['profile']['location'], '浙江')

        overview = self.req('GET', '/api/discovery')
        by_slug = {c['url'].rsplit('/', 1)[-1]: c for c in overview['candidates']}
        self.assertEqual(by_slug['wl']['authority'], '教育部白名单')
        self.assertEqual(by_slug['wl']['excluded'], '')

        # Handoff from Radar -> Research Opportunity (`加入赛事资料`)
        opp = self.req('POST', '/api/opportunities', {
            'title': by_slug['wl']['report']['name'],
            'source_url': by_slug['wl']['url'],
        })
        overview_after = self.req('GET', '/api/discovery')
        wl_after = next(c for c in overview_after['candidates'] if c['url'].endswith('/wl'))
        self.assertEqual(wl_after['opportunity_id'], opp['id'])

        detail = self.req('GET', '/api/opportunities/' + opp['id'])
        self.assertEqual(detail['radar']['authority'], '教育部白名单')
        self.assertTrue(detail['radar']['report']['tracks'])

    def test_p0_p1_p2_evergreen_filter_radar_hydration_dynamic_spec_and_submission_pack(self):
        import json
        from contest.organizers import is_evergreen_practice
        # 1. P0 Evergreen practice detection
        self.assertTrue(is_evergreen_practice('交通灯检测', '2021-09-16 15:00', '2099-12-31 23:59', now_year=2026))
        self.assertTrue(is_evergreen_practice('[Baseline] 资金流入流出预测', '2026-05-01', '2026-12-01', now_year=2026))
        self.assertFalse(is_evergreen_practice('2026 高德空间智能开发者大赛', '2026-10-15 10:00', '2026-12-27 23:59', now_year=2026))

        # 2. P0 Zero-refetch snapshot hydration + suggested_fields + deep_insights
        directory = 'https://example.org/amap/'
        contest_url = directory + '443'
        notice_text = '\n'.join([
            '2026 高德空间智能开发者大赛正式开启',
            '报名截止：2026-12-27 23:59（北京时间）',
            '参赛对象：面向高校学生与社会开发者开放报名，每队 1-4 人，允许跨校组队。',
            '参赛地区不限，全程线上提交作品与评审。',
            '提交材料：围绕真实业务场景提交可交互 Web 智能体应用源码与项目技术方案报告。',
            '评审标准：创新性占 30%，技术实现占 40%，实用价值占 30%。',
            '合规要求：须为原创作品，如使用生成式 AI 工具辅助开发须如实披露说明。',
        ])
        self.reader.fetch_source.side_effect = lambda u: (
            {'content_type': 'text/html', 'raw_text': '<a href="443">2026 高德空间智能开发者大赛正式开启</a>', 'final_url': u}
            if u == directory else {'text': notice_text, 'title': '2026 高德空间智能开发者大赛正式开启'}
        )
        self.req('POST', '/api/provider', {'kind': 'rules'})
        self.req('POST', '/api/discovery/sources', {'title': '魔搭赛事', 'url': directory, 'hours': 12, 'enabled': True})
        self.req('POST', '/api/run', {'mode': 'filter'})

        # Add with from_radar=True -> snapshot & suggested_fields immediately available without manual import_source!
        opp = self.req('POST', '/api/opportunities', {
            'title': '2026 高德空间智能开发者大赛',
            'source_url': contest_url,
            'from_radar': True,
        })
        self.assertIsNotNone(opp['current'])
        sug = opp['suggested_fields']
        self.assertEqual(sug['deadline'], {'value': '2026-12-27T23:59:00+08:00', 'line': 2})
        self.assertEqual(sug['student_only'], {'value': False, 'line': 3})
        self.assertEqual(sug['online'], {'value': True, 'line': 4})
        self.assertEqual(sug['region'], {'value': '不限', 'line': 4})
        self.assertEqual(sug['deliverables']['line'], 5)
        cats = {ins['category'] for ins in opp['current']['deep_insights']}
        self.assertEqual(cats, {'组队红线', '评审标准', '合规与AI'})

        # Confirm pre-filled rules & create brief
        confirmed = self.req('POST', f"/api/opportunities/{opp['id']}/review", {
            'revision': opp['revision'],
            'text_sha256': opp['current']['text_sha256'],
            'official_confirmed': True,
            'fields': sug,
        })
        self.req('POST', f"/api/opportunities/{opp['id']}/brief", {
            'revision': confirmed['revision'],
            'objective': '面向高校新生构建校园无障碍与避雨步行路线规划智能助手',
        })

        # 3. P1 Contest-bound Dynamic Spec Project + Sandboxed Chromium Verification + P2 Submission Pack
        proj = self.req('POST', '/api/projects', {
            'title': '校园避雨无障碍导航助手',
            'budget_limit': 3,
            'opportunity_id': opp['id'],
        })
        self.assertEqual(proj['kind'], 'contest-web-app-v1')
        self.assertIn('避雨步行路线规划', proj['proposal']['description'])
        self.assertNotIn('课程时间冲突检查器', proj['proposal']['title'])

        approved = self.req('POST', f"/api/projects/{proj['id']}/approve", {
            'revision': proj['revision'],
            'spec_hash': proj['spec_hash'],
        })

        # Run Engine with synthetic contest HTML artifact through REAL BrowserVerifier (--contract) & P2 Packager!
        valid_contest_app = '''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>校园避雨导航助手</title>
<style>body{margin:0;padding:24px;font-family:sans-serif;max-width:960px}#scenario-input{width:100%;box-sizing:border-box}</style></head>
<body><h1>校园无障碍与避雨步行规划助手</h1>
<textarea id="scenario-input">从图书馆前往信息楼，当前中雨，携带轮椅推行</textarea>
<button id="run-action" type="button">生成避雨无障碍路线</button>
<div id="result-panel"></div>
<script>
window.runContestApp = function(input) {
  const q = typeof input === 'string' ? input.trim() : (input && typeof input === 'object' && typeof input.query === 'string' ? input.query.trim() : '');
  if (!q || q.length > 10000) return { valid: false, summary: '', items: [], errors: ['请输入有效的出行起点与终点需求'] };
  return {
    valid: true,
    summary: q.includes('中雨') ? '走地下通道' : '走露天步道',
    items: [{ title: '推荐路线：图书馆连廊 -> 实验楼缓坡 -> 信息楼东门电梯', detail: '避雨覆盖率 92%，0 台阶，需求：' + q.slice(0, 80) }],
    metrics: { shelterRate: '92%', steps: 0 },
    errors: []
  };
};
document.getElementById('run-action').onclick = function() {
  const res = window.runContestApp(document.getElementById('scenario-input').value);
  const box = document.getElementById('result-panel');
  box.replaceChildren();
  const p = document.createElement('p');
  p.textContent = res.valid ? (res.summary + ' · ' + res.items[0].detail) : res.errors.join('；');
  box.appendChild(p);
};
</script></body></html>'''

        from contest.executor import atomic_json
        class ContestMockExecutor:
            accepts_any_model = True
            def generate_project(self, project, attempt_root, feedback=None, previous=None):
                resp = {
                    'is_error': False,
                    'total_cost_usd': 0.015,
                    'modelUsage': {'deepseek-chat': {'prompt_tokens': 500, 'completion_tokens': 900}},
                    'result': json.dumps({'files': {'index.html': valid_contest_app, 'README.md': '# 校园避雨导航助手\n\n离线可运行参赛原型。'}}),
                }
                atomic_json(attempt_root / 'model-response.json', resp)
                return resp

        # The verifier owns these samples; the mock generator only supplies the candidate.
        from contest.acceptance import plan_path, project_contract
        contract = project_contract(proj)
        atomic_json(plan_path(self.server.store.root / 'projects' / proj['id'], contract), {
            'basis_hash': contract['basis_hash'], 'cases': [
                {'input': '图书馆到信息楼，中雨', 'expected': '地下通道'},
                {'input': '图书馆到信息楼，晴天', 'expected': '露天步道'},
            ],
        })
        self.server.engine.executor = ContestMockExecutor()
        self.server.store.start(approved['id'], approved['revision'])
        job = self.server.store.claim(self.server.engine.owner)
        self.server.engine.run_job(job)

        finished = self.req('GET', f"/api/projects/{proj['id']}")
        self.assertEqual(finished['phase'], 'ready', finished.get('last_error'))
        from importlib.util import find_spec
        expected_materials = ['PROPOSAL.md', 'AI_DISCLOSURE.md', 'PITCH_OUTLINE.md',
                              'SUBMISSION_CHECKLIST.md']
        if find_spec('docx') is not None and find_spec('pptx') is not None:
            expected_materials.extend(['PROPOSAL.docx', 'PITCH.pptx'])
        self.assertCountEqual([item['name'] for item in finished['artifact']['materials']],
                              expected_materials)

        # Read generated P2 Proposal & AI Disclosure via HTTP API
        prop_doc = self.req('GET', f"/api/projects/{proj['id']}/materials/PROPOSAL.md")
        self.assertIn('2026 高德空间智能开发者大赛', prop_doc['content'])
        self.assertIn('避雨步行路线规划', prop_doc['content'])
        ai_doc = self.req('GET', f"/api/projects/{proj['id']}/materials/AI_DISCLOSURE.md")
        self.assertIn('deepseek-chat', ai_doc['content'])
        pitch_doc = self.req('GET', f"/api/projects/{proj['id']}/materials/PITCH_OUTLINE.md")
        self.assertIn('## 评委可能追问', pitch_doc['content'])
        self.assertIn('第 6 行', pitch_doc['content'])

        # The worker is disabled. Configure the revision route explicitly, independent of installed CLIs.
        self.req('POST', '/api/provider', {'kind': 'local', 'base': 'http://127.0.0.1:9/v1', 'model': 'revision-fixture'})
        # Test user revision endpoint (/revise) + cancel queued job before editing idea
        revised = self.req('POST', f"/api/projects/{proj['id']}/revise", {
            'revision': finished['revision'],
            'instruction': '增加雨量等级切换按钮与预估步行耗时对比',
        })
        self.assertEqual(revised['phase'], 'queued')
        self.assertIn('增加雨量等级切换按钮', revised['spec_data']['revisions'][0])
        self.req('POST', f"/api/projects/{proj['id']}/cancel", {'revision': revised['revision']})

        # 4. Test P1 Ideation endpoints + Archetype detection
        sug_topics = self.req('POST', f"/api/opportunities/{opp['id']}/ideate", {'mode': 'suggest'})
        self.assertEqual(len(sug_topics['ideas']), 3)
        self.assertTrue(all(t.get('objective') for t in sug_topics['ideas']))

        critique = self.req('POST', f"/api/opportunities/{opp['id']}/ideate", {
            'mode': 'critique',
            'objective': '做一个避雨导航小程序',
        })
        self.assertTrue(critique.get('score_summary'))
        self.assertGreaterEqual(len(critique.get('suggestions', [])), 2)
        self.assertEqual(critique['source'], 'smart')
        self.assertEqual(critique['refined_objective'], '')

        from contest.executor import detect_contest_archetype
        self.assertEqual(detect_contest_archetype({'proposal': {'title': 'Kaggle 算法基线预测'}, 'spec_data': {}}), 'algorithm')
        self.assertEqual(detect_contest_archetype({'proposal': {'title': '嵌入式 STM32 挑战杯仿真'}, 'spec_data': {}}), 'hardware')
        self.assertEqual(detect_contest_archetype(finished), 'application')

        # 5. Test exact model ID preservation across providers (never silently hijacking user-chosen models)
        for p_id, b_url, m_id in [
            ('deepseek', 'https://api.deepseek.com/v1', 'deepseek-flash'),
            ('openai', 'https://api.openai.com/v1', 'gpt-6.2-astra'),
            ('gemini', 'https://generativelanguage.googleapis.com/v1beta/openai', 'gemini-4-carbon'),
            ('dashscope', 'https://dashscope.aliyuncs.com/compatible-mode/v1', 'qwen3.8-flash'),
        ]:
            cfg = self.req('POST', '/api/provider', {
                'kind': 'api',
                'preset': p_id,
                'base_url': b_url,
                'model': m_id,
                'key': 'sk-test1234567890',
            })
            self.assertEqual(cfg['model'], m_id)

        campus_url = 'https://jwc.example.edu.cn/contests/list.html'
        added_src = self.req('POST', '/api/discovery/sources', {
            'title': '本校教务处学科竞赛通知',
            'url': campus_url,
        })
        matched_src = [s for s in added_src['custom_sources'] if s['url'] == campus_url]
        self.assertEqual(len(matched_src), 1)
        rm_res = self.req('POST', '/api/discovery/sources/remove', {'id': matched_src[0]['id']})
        self.assertFalse(any(s['url'] == campus_url for s in rm_res['custom_sources']))

        updated_proj = self.req('POST', f"/api/projects/{proj['id']}/update", {
            'title': '校园全天候无障碍通行助手',
            'objective': '面向残障与推车人群提供校园坡道电梯与避雨连廊实时规划',
        })
        self.assertEqual(updated_proj['title'], '校园全天候无障碍通行助手')
        self.assertIn('坡道电梯', updated_proj['proposal']['description'])

        del_proj = self.req('POST', f"/api/projects/{proj['id']}/delete", {})
        self.assertTrue(del_proj['deleted'])
        del_opp = self.req('POST', f"/api/opportunities/{opp['id']}/delete", {})
        self.assertTrue(del_opp['deleted'])

        # 6. Test Studio v2 autonomous blueprint, meta-intent detector, multi-fence parser & script-safe bundler
        from contest.blueprint import (
            bundle_studio_files,
            fallback_studio_shell,
            infer_default_paradigm,
            is_delegative_or_vague,
            parse_file_blocks,
        )
        self.assertTrue(is_delegative_or_vague('自由发挥，自己完成初期调研，然后选题，最后给我成品'))
        self.assertTrue(is_delegative_or_vague(''))
        self.assertFalse(is_delegative_or_vague('面向视障人士构建基于多源超声波与端侧视觉的室内寻物导航终端'))
        self.assertEqual(infer_default_paradigm('知乎大模型复杂表格识别与内容理解'), 'document-data-workbench')
        self.assertEqual(infer_default_paradigm('2026 高德空间智能开发者大赛'), 'spatial-sandbox')
        self.assertEqual(infer_default_paradigm('首届地瓜机器人黑客松'), 'digital-twin-console')

        fenced_blocks = parse_file_blocks('```css\nbody{margin:0}\n```\n```html\n<div id="visual-stage"></div>\n```')
        self.assertEqual(fenced_blocks['styles.css'], 'body{margin:0}')
        self.assertIn('visual-stage', fenced_blocks['body.html'])

        fb_css, fb_html = fallback_studio_shell({'product_name': '表界洞察者', 'paradigm_label': '双栏工作台'})
        bundled = bundle_studio_files('表界洞察者', fb_css, fb_html, 'const tpl = "</script>";', 'console.log(1);')
        self.assertNotIn('"</script>"', bundled)
        self.assertIn('<\\/script>', bundled)
