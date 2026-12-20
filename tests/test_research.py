import tempfile
import unittest

from contest.research import ResearchStore, DEFAULT_PROFILE
from contest.sources import from_text, normalize_url
from contest.store import Store, FlowError


TEXT='截止时间：2099年12月1日23:59，UTC+08:00。\n仅限在校学生。\n所有环节线上参与。\n参赛地区不限。\n提交源码、说明和演示视频。'


class Reader:
    normalize_url=staticmethod(normalize_url)
    from_text=staticmethod(from_text)
    def fetch_source(self,url):
        doc=from_text(TEXT,url);doc['origin']='fetched';return doc


class ResearchTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(prefix='contest-research-');self.addCleanup(temp.cleanup)
        self.store=Store(temp.name);self.r=ResearchStore(self.store,Reader())

    def create(self):return self.r.create('隔离赛事测试','https://example.com/rules')
    def imported(self):
        p=self.create();return self.r.import_source(p['id'],p['revision'],'paste',TEXT)
    def fields(self):
        return {k:{'value':v,'line':i} for i,(k,v) in enumerate((('deadline','2099-12-01T23:59:00+08:00'),('student_only',True),('online',True),('region','不限'),('deliverables','源码、说明和演示视频')),1)}
    def reviewed(self,fields=None,official=True):
        p=self.imported();return self.r.confirm(p['id'],p['revision'],p['current']['text_sha256'],official,fields if fields is not None else self.fields())
    def profile(self,**changes):
        p=self.r.profile();data={**p['profile'],**changes};return self.r.save_profile(p['revision'],data)
    def error(self,code,fn):
        with self.assertRaises(FlowError) as cm:fn()
        self.assertEqual(cm.exception.code,code)

    def test_brief_is_atomic_idempotent_and_preserves_original_evidence(self):
        p = self.reviewed()
        make = lambda: self.r.create_brief(p['id'], p['revision'], '制作可离线运行的课程检查器')
        result = make()
        self.assertEqual(result, make())
        self.assertEqual(result, self.r.brief(p['id']))
        self.assertTrue(result['brief']['current'])
        self.assertEqual(result['brief']['snapshot_id'], p['current']['id'])
        materials = next(c for c in result['brief']['criteria'] if c['field']=='deliverables')
        self.assertEqual((materials['line'],materials['evidence']), (5,TEXT.splitlines()[4]))
        self.error('STALE_REVISION', lambda:self.r.create_brief(p['id'],p['revision'],'其他目标'))
        self.r.import_source(p['id'], result['revision'], 'paste', TEXT+'\n已修订。')
        self.assertFalse(self.r.brief(p['id'])['brief']['current'])
        self.error('REVIEW_REQUIRED', make)

    def test_brief_changes_compare_only_two_versions_of_the_same_opportunity(self):
        p = self.reviewed()
        first = self.r.create_brief(p['id'], p['revision'], '检查课程')
        self.assertIsNone(first['brief']['previous'])
        second = self.r.create_brief(p['id'], first['revision'], '检查重复课程')
        previous = second['brief']['previous']
        self.assertEqual(previous['id'], first['brief']['id'])
        self.assertEqual(previous['changes'], [dict(field='objective', before='检查课程', after='检查重复课程')])
        self.assertEqual(second, self.r.brief(p['id']))
        third = self.r.create_brief(p['id'], second['revision'], '检查重复和冲突课程')
        self.assertEqual(third['brief']['previous']['id'], second['brief']['id'])

    def test_brief_requires_evidenced_deliverables_and_current_eligibility(self):
        p = self.reviewed(fields={})
        self.error('DELIVERABLES_REQUIRED', lambda:self.r.create_brief(p['id'],p['revision'],'演示工具'))
        p = self.r.confirm(p['id'],p['revision'],p['current']['text_sha256'],True,self.fields())
        self.r.create_brief(p['id'],p['revision'],'演示工具')
        self.profile(student_status='not_student')
        self.assertFalse(self.r.brief(p['id'])['brief']['current'])
        self.error('RULE_CONFLICT', lambda:self.r.create_brief(p['id'],p['revision']+1,'演示工具'))

    def test_profile_does_not_invent_identity(self):
        p=self.r.profile();self.assertEqual(p['profile'],DEFAULT_PROFILE)
        self.assertEqual(p['profile']['student_status'],'unknown');self.assertIsNone(p['profile']['weekly_hours'])

    def test_profile_versions_prevent_lost_updates(self):
        old=self.r.profile();self.profile(display_name='用户提供的姓名')
        self.error('STALE_REVISION',lambda:self.r.save_profile(old['revision'],old['profile']))

    def test_profile_rejects_bad_numeric_and_boolean_data(self):
        for change in ({'weekly_hours':True},{'weekly_hours':float('nan')},{'monthly_budget_cny':float('inf')},{'online_only':'false'},{'topics':['']},{'location':7}):
            with self.subTest(change=change):self.error('RESEARCH_INPUT',lambda:self.profile(**change))

    def test_offline_preference_survives_legacy_save_and_requires_venue_evidence(self):
        profile = self.profile(participation_format='offline',weekly_hours=12)
        legacy = dict(profile['profile'])
        legacy.pop('participation_format')
        saved = self.r.save_profile(profile['revision'], legacy)['profile']
        self.assertEqual((saved['participation_format'],saved['weekly_hours']), ('offline',12))
        event = self.reviewed()
        self.assertIn('规则允许线上完成，仍需核对是否提供线下参赛。',event['assessment']['unknowns'])
        self.error('RESEARCH_INPUT',lambda:self.profile(participation_format='other'))

    def test_duplicate_canonical_source_is_one_opportunity(self):
        a=self.r.create('A','https://EXAMPLE.com:443/rules');b=self.create()
        self.assertEqual(a['id'],b['id']);self.assertEqual(len(self.r.list()),1)

    def test_snapshot_without_review_cannot_match(self):
        p=self.imported();self.assertEqual(p['assessment']['status'],'needs_review');self.assertFalse(p['review_current'])
        self.assertNotIn('raw_text',p['current']);self.assertNotIn('raw_base64',p['current'])
        snap=self.r.snapshot(p['id'],p['current']['id']);self.assertEqual(snap['raw_text'],TEXT)
        self.assertTrue(p['current']['candidates']);self.assertEqual(p['current']['origin'],'pasted')

    def test_unknown_rules_are_not_false_or_eligible(self):
        p=self.reviewed({});self.assertEqual(p['assessment']['status'],'needs_info')
        self.assertEqual(len(p['assessment']['unknowns']),5)
        self.assertIsNone(p['review']['fields']['student_only']['value'])

    def test_official_source_not_inferred_from_url(self):
        p=self.reviewed(official=False);self.assertEqual(p['assessment']['status'],'needs_review')

    def test_unknown_identity_requires_information(self):
        p=self.reviewed();self.assertEqual(p['assessment']['status'],'needs_info')
        self.assertIn('需要确认本人是否在校。',p['assessment']['unknowns'])

    def test_profile_change_recomputes_without_rewriting_rules(self):
        p=self.reviewed();rid=p['review']['id'];self.profile(student_status='student')
        p=self.r.get(p['id']);self.assertEqual(p['assessment']['status'],'potential_match')
        self.profile(student_status='not_student');q=self.r.get(p['id'])
        self.assertEqual(q['assessment']['status'],'blocked');self.assertEqual(q['review']['id'],rid)

    def test_deadline_and_offline_constraints_are_explicit_blockers(self):
        self.profile(student_status='student',online_only=True)
        f=self.fields();f['deadline']['value']='2000-01-01T00:00:00Z';f['online']['value']=False
        p=self.reviewed(f);self.assertEqual(p['assessment']['status'],'blocked');self.assertEqual(len(p['assessment']['reasons']),2)

    def test_region_containment_is_not_guessed(self):
        self.profile(student_status='student',location='上海');f=self.fields();f['region']['value']='中国'
        p=self.reviewed(f);self.assertEqual(p['assessment']['status'],'needs_info')

    def test_rule_requires_real_current_line(self):
        p=self.imported();f=self.fields();f['deadline']['line']=999
        self.error('EVIDENCE_REQUIRED',lambda:self.r.confirm(p['id'],p['revision'],p['current']['text_sha256'],True,f))
        f['deadline']['line']=True
        self.error('EVIDENCE_REQUIRED',lambda:self.r.confirm(p['id'],p['revision'],p['current']['text_sha256'],True,f))

    def test_date_only_and_naive_datetime_not_silently_completed(self):
        p=self.imported()
        for value in ('2099-12-01','2099-12-01T23:59:00',True,'not a date'):
            f=self.fields();f['deadline']['value']=value
            self.error('RESEARCH_INPUT',lambda:self.r.confirm(p['id'],p['revision'],p['current']['text_sha256'],True,f))

    def test_confirm_rejects_stale_revision_and_hash(self):
        p=self.imported();self.error('STALE_REVISION',lambda:self.r.confirm(p['id'],1,p['current']['text_sha256'],True,self.fields()))
        self.error('SOURCE_CHANGED',lambda:self.r.confirm(p['id'],p['revision'],'wrong',True,self.fields()))

    def test_whitespace_and_identical_reads_preserve_confirmation(self):
        p=self.reviewed();h=p['current']['text_sha256']
        p=self.r.import_source(p['id'],p['revision'],'paste','\n  '+TEXT.replace('\n','\n\n  ')+'  \n')
        self.assertEqual(p['current']['text_sha256'],h);self.assertTrue(p['review_current']);self.assertFalse(p['changes']['text_changed'])
        size=len(p['snapshots']);p=self.r.import_source(p['id'],p['revision'],'paste',p['current']['text'])
        p=self.r.import_source(p['id'],p['revision'],'paste',p['current']['text'])
        self.assertEqual(len(p['snapshots']),size+1)

    def test_material_changes_invalidate_review_without_erasing_evidence(self):
        p=self.reviewed();old=p['current']['id'];review_id=p['review']['id']
        p=self.r.import_source(p['id'],p['revision'],'paste',TEXT.replace('2099','2020'))
        self.assertFalse(p['review_current']);self.assertEqual(p['assessment']['status'],'needs_review')
        self.assertTrue(p['changes']['text_changed']);self.assertEqual(p['review']['id'],review_id)
        self.assertIn('2099',self.r.snapshot(p['id'],old)['text'])

    def test_changed_final_source_address_requires_new_review(self):
        p=self.reviewed()
        def moved(url):
            doc=from_text(TEXT,url);doc['origin']='fetched';doc['final_url']='https://example.org/new-owner';return doc
        self.r.reader.fetch_source=moved
        p=self.r.import_source(p['id'],p['revision'],'fetch')
        self.assertFalse(p['review_current']);self.assertEqual(p['assessment']['status'],'needs_review')

    def test_source_failure_preserves_current_and_records_error(self):
        p=self.reviewed();old=p['current']['id']
        self.r.reader.fetch_source=lambda url:(_ for _ in ()).throw(FlowError('SOURCE_TIMEOUT','测试超时',502))
        self.error('SOURCE_TIMEOUT',lambda:self.r.import_source(p['id'],p['revision'],'fetch'))
        q=self.r.get(p['id']);self.assertEqual(q['current']['id'],old);self.assertTrue(q['review_current']);self.assertEqual(q['last_error'],'测试超时')

    def test_late_fetch_cannot_overwrite_new_import(self):
        p=self.imported()
        def slow(url):
            self.r.import_source(p['id'],p['revision'],'paste','新来源已完成。')
            return from_text('旧请求迟到。',url)
        self.r.reader.fetch_source=slow
        self.error('STALE_REVISION',lambda:self.r.import_source(p['id'],p['revision'],'fetch'))
        self.assertEqual(self.r.get(p['id'])['current']['text'],'新来源已完成。')

    def test_restart_preserves_review_and_does_not_modify_development_project(self):
        dev=self.store.create('已有研发项目');p=self.reviewed()
        reopened=ResearchStore(Store(self.store.root),Reader());self.assertEqual(reopened.get(p['id'])['review'],p['review'])
        self.assertEqual(self.store.get(dev['id']),dev)

    def test_snapshot_cannot_be_read_under_another_opportunity(self):
        p=self.imported();other=self.r.create('其他','https://example.org/')
        self.error('NOT_FOUND',lambda:self.r.snapshot(other['id'],p['current']['id']))

    def test_summary_does_not_include_raw_documents(self):
        self.imported();row=self.r.list()[0]
        self.assertNotIn('current',row);self.assertNotIn('snapshots',row)

    def test_fetch_origin_is_distinct_from_manual_excerpt(self):
        p=self.create();p=self.r.import_source(p['id'],p['revision'],'fetch')
        self.assertEqual(p['current']['origin'],'fetched');self.assertEqual(p['assessment']['status'],'needs_review')
