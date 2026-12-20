import http.client
import json
import tempfile
import threading
import unittest
from unittest.mock import patch

from contest.server import WorkbenchServer


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='contest-http-test-');self.addCleanup(self.temp.cleanup)
        self.server=WorkbenchServer(('127.0.0.1',0),self.temp.name,start_worker=False)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.close)

    def close(self):
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=3)

    def request(self,method,path,body=None,headers=None):
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_address[1],timeout=5)
        data=json.dumps(body).encode() if body is not None else None
        hs={'Content-Type':'application/json','X-Contest-Token':self.server.token};hs.update(headers or {})
        c.request(method,path,data,hs);r=c.getresponse();raw=r.read();status=r.status;c.close()
        return status,json.loads(raw) if raw and r.getheader('Content-Type','').startswith('application/json') else raw

    def test_bootstrap_is_real_empty_state(self):
        status,data=self.request('GET','/api/bootstrap')
        self.assertEqual(status,200);self.assertEqual(data['projects'],[])
        self.assertFalse(data['capabilities']['submission']['available'])

    def test_create_approve_run_and_duplicate_roundtrip(self):
        status,p=self.request('POST','/api/projects',{'title':'HTTP 样本'})
        self.assertEqual(status,201)
        path='/api/projects/'+p['id']
        status,p=self.request('POST',path+'/approve',{'revision':p['revision'],'spec_hash':p['spec_hash']})
        self.assertEqual(status,200);revision=p['revision']
        # This test exercises the HTTP contract, not locally installed model/browser dependencies.
        with patch('contest.server.capabilities',return_value={'model':{'available':True},'browser':{'available':True}}):
            status,p=self.request('POST',path+'/run',{'revision':revision});self.assertEqual(status,200)
            status,again=self.request('POST',path+'/run',{'revision':revision});self.assertEqual(status,200)
        self.assertEqual(p['job']['id'],again['job']['id'])

    def test_run_still_blocks_when_dependencies_absent(self):
        _,p=self.request('POST','/api/projects',{'title':'dependency sample'})
        path='/api/projects/'+p['id']; _,p=self.request('POST',path+'/approve',{'revision':p['revision'],'spec_hash':p['spec_hash']})
        with patch('contest.server.capabilities',return_value={'model':{'available':True},'browser':{'available':False,'reason':'missing browser'}}):
            status,result=self.request('POST',path+'/run',{'revision':p['revision']})
        self.assertEqual(status,409);self.assertEqual(result['error']['code'],'DEPENDENCY')
        self.assertIsNone(self.server.store.get(p['id'])['job'])

    def test_advanced_status_and_write_guard(self):
        status,data=self.request('GET','/api/advanced/status');self.assertEqual(status,200)
        self.assertEqual(data,{'model_calls':[],'assets':[],'handoffs':[],'followups':[]})
        status,_=self.request('POST','/api/advanced/handoff',{}, {'X-Contest-Token':''});self.assertEqual(status,403)
        status,_=self.request('GET','/api/advanced/assets/'+'a'*64);self.assertEqual(status,404)

    def test_no_token_rejected_without_creating_project(self):
        status,_=self.request('POST','/api/projects',{}, {'X-Contest-Token':''})
        self.assertEqual(status,403);self.assertEqual(self.server.store.list(),[])

    def test_cross_origin_request_is_rejected(self):
        for size in (0, 1000, 60000):
            with self.subTest(size=size):
                status,data=self.request('POST','/api/projects',{'title':'x'*size}, {'Origin':'https://evil.example'})
                self.assertEqual(status,403)
                self.assertEqual(data['error']['code'],'ORIGIN')
        self.assertEqual(self.server.store.list(),[])

    def test_host_rebinding_is_rejected(self):
        status,_=self.request('GET','/api/bootstrap',headers={'Host':'evil.example'})
        self.assertEqual(status,403)

    def test_missing_revision_is_rejected(self):
        _,p=self.request('POST','/api/projects',{})
        status,_=self.request('POST',f"/api/projects/{p['id']}/approve",{'spec_hash':p['spec_hash']})
        self.assertEqual(status,400)

    def test_traversal_and_private_files_are_not_served(self):
        for path in ['/../AGENTS.md','/data/state.sqlite3','/contest/store.py','/%2e%2e/AGENTS.md']:
            status,_=self.request('GET',path);self.assertEqual(status,404)

    def test_unverified_artifact_cannot_be_downloaded(self):
        _,p=self.request('POST','/api/projects',{})
        status,_=self.request('GET',f"/api/projects/{p['id']}/package")
        self.assertEqual(status,409)
