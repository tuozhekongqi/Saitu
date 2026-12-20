import http.client
import json
import tempfile
import threading
import unittest

from contest.server import WorkbenchServer
from contest import sources


class ResearchHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='contest-research-http-');self.addCleanup(self.temp.cleanup)
        self.server=WorkbenchServer(('127.0.0.1',0),self.temp.name,start_worker=False)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.addCleanup(self.close)

    def close(self):
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=3)

    def request(self,method,path,body=None,headers=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.server.server_address[1],timeout=5)
        hs={'Content-Type':'application/json','X-Contest-Token':self.server.token};hs.update(headers or {})
        data=json.dumps(body,ensure_ascii=False).encode('utf-8') if body is not None else None
        conn.request(method,path,data,hs);r=conn.getresponse();raw=r.read();status=r.status;conn.close()
        return status,json.loads(raw) if r.getheader('Content-Type','').startswith('application/json') else raw

    def created(self):
        status,p=self.request('POST','/api/opportunities',{'title':'HTTP规则样本','source_url':'https://example.com/rules'})
        self.assertEqual(status,201);return p

    def test_profile_empty_and_revision_bound_save(self):
        _,p=self.request('GET','/api/profile');p['profile']['student_status']='student'
        status,saved=self.request('POST','/api/profile',{'revision':p['revision'],'profile':p['profile']})
        self.assertEqual(status,200);self.assertEqual(saved['profile']['student_status'],'student')
        status,_=self.request('POST','/api/profile',{'revision':p['revision'],'profile':p['profile']});self.assertEqual(status,409)

    def test_import_review_history_round_trip(self):
        p=self.created();base='/api/opportunities/'+p['id']
        status,p=self.request('POST',base+'/source',{'revision':p['revision'],'mode':'paste','text':'参赛资格：仅限在校学生。\n提交源码。'})
        self.assertEqual(status,200);sid=p['current']['id']
        status,p=self.request('POST',base+'/review',{'revision':p['revision'],'text_sha256':p['current']['text_sha256'],'official_confirmed':True,'fields':{'student_only':{'value':True,'line':1}}})
        self.assertEqual(status,200);self.assertEqual(p['assessment']['status'],'needs_info')
        _,snap=self.request('GET',base+'/snapshots/'+sid);self.assertEqual(snap['raw_text'],'参赛资格：仅限在校学生。\n提交源码。')
        self.assertIn('raw_base64',snap)
        _,listing=self.request('GET','/api/opportunities');self.assertEqual(len(listing['opportunities']),1)

    def test_research_writes_need_token_and_same_origin(self):
        p = self.created()
        status, _ = self.request('POST', '/api/opportunities/'+p['id']+'/brief',
                                 {'revision':p['revision'],'objective':'读取样例'}, {'X-Contest-Token':''})
        self.assertEqual(status,403)
        self.assertIsNone(self.server.research.brief(p['id'])['brief'])
        for hs in ({'X-Contest-Token':''},{'Origin':'https://other.example'}):
            status,_=self.request('POST','/api/opportunities',{'title':'X','source_url':'https://example.com/'},hs)
            self.assertEqual(status,403)
        self.assertEqual(len(self.server.research.list()),1)

    def test_brief_http_round_trip_with_hermes_synthetic_rules(self):
        p = self.created()
        base = '/api/opportunities/'+p['id']
        lines = ['报名截止：2099-12-31 23:59（UTC+08:00）。','参赛资格：全日制在校本科生。',
                 '地区限制：京津冀地区高校。','赛程形式：线上提交、线上评审。',
                 '交付材料：可运行源码 ZIP（含启动说明）和项目说明 PDF（不超过10页）。']
        _, p = self.request('POST',base+'/source',{'revision':p['revision'],'mode':'paste','text':'\n'.join(lines)})
        _, p = self.request('POST',base+'/review',{'revision':p['revision'],'official_confirmed':True,
            'text_sha256':p['current']['text_sha256'],'fields':{'deadline':{'value':'2099-12-31T23:59:00+08:00','line':1},
            'deliverables':{'value':'源码 ZIP 与说明 PDF','line':5}}})
        status, result = self.request('POST',base+'/brief',{'revision':p['revision'],'objective':'做一个可离线演示的工具'})
        self.assertEqual(status,200)
        self.assertTrue(result['brief']['current'])
        criteria = {item['field']:item for item in result['brief']['criteria']}
        self.assertEqual(criteria['deadline']['evidence'], lines[0])
        self.assertNotIn('提交时间', criteria['deadline']['acceptance'])
        self.assertEqual(criteria['deliverables']['evidence'], lines[4])
        self.assertEqual(self.request('GET',base+'/brief'), (200,result))

    def test_opportunity_writes_do_not_create_a_record_when_rejected(self):
        for hs in ({'X-Contest-Token':''},{'Origin':'https://other.example'}):
            status,_=self.request('POST','/api/opportunities',{'title':'X','source_url':'https://example.com/'},hs)
            self.assertEqual(status,403)
        self.assertEqual(self.server.research.list(),[])

    def test_private_url_rejected_before_network(self):
        status,data=self.request('POST','/api/opportunities',{'title':'X','source_url':'https://127.0.0.1/'})
        self.assertEqual(status,400);self.assertTrue(data['error']['code'].startswith('SOURCE_'))

    def test_absent_revision_and_bad_citation_are_rejected(self):
        p=self.created();base='/api/opportunities/'+p['id']
        status,_=self.request('POST',base+'/source',{'mode':'paste','text':'文本'});self.assertEqual(status,400)
        _,p=self.request('POST',base+'/source',{'revision':p['revision'],'mode':'paste','text':'文本'})
        status,data=self.request('POST',base+'/review',{'revision':p['revision'],'text_sha256':p['current']['text_sha256'],'official_confirmed':True,'fields':{'online':{'value':True,'line':99}}})
        self.assertEqual(status,400);self.assertEqual(data['error']['code'],'EVIDENCE_REQUIRED')

    def test_html_input_is_json_data_not_an_executable_response(self):
        p=self.created();base='/api/opportunities/'+p['id'];text='<script>globalThis.hacked=true</script>\n提交作品'
        _,p=self.request('POST',base+'/source',{'revision':p['revision'],'mode':'paste','text':text})
        self.assertEqual(p['current']['text'],text)
        status,data=self.request('GET',base+'/snapshots/'+p['current']['id']);self.assertEqual(status,200)
        self.assertIsInstance(data,dict);self.assertEqual(data['raw_text'],text)
