import json,os,sys,tempfile,unittest,subprocess
from pathlib import Path
from unittest.mock import Mock
from contest.isolated import IsolationError,strict_json,independent_acceptance
from contest.incremental import apply_edits,sha
from contest.merge_candidate import integrate
from contest.release_gate import verify,source_manifest,sha_file,manifest_digest,REQUIRED
from contest.bench_variants import table_variants

class V09(unittest.TestCase):
    def test_duplicate_keys_rejected(self):
        for output in ('{"x":0,"x":1}','{"x":NaN}','{"x":{"a":0,"a":1}}'):
            with self.assertRaises(ValueError):strict_json(output)
        runner=Mock();runner.run.return_value={'exit_code':0,'output':'{"x":0,"x":1}'}
        self.assertFalse(independent_acceptance(runner,'.',['python'],[{'id':'x','input':0,'expected':{'x':1}}])['passed'])
    def test_case_directory_conflict(self):
        with self.assertRaises(IsolationError):apply_edits({'lib/a.py':'x'},{'edits':[{'op':'write','path':'LIB/b.py','before_sha256':None,'text':'y'}]})
    def test_merge_clean_shared(self):
        b={'a.py':'a\nb\nc\nd\ne\nf\n'};l={'a.py':'A\nb\nc\nd\ne\nf\n'};r={'a.py':'a\nb\nc\nd\ne\nF\n'}
        self.assertFalse(integrate(b,l,r)['passed'])
        result=integrate(b,l,r,shared_paths=['a.py']);self.assertTrue(result['passed']);self.assertEqual(result['candidate']['a.py'],'A\nb\nc\nd\ne\nF\n')
    def test_merge_conflict_no_candidate(self):
        b={'a':'one\n'};l={'a':'left\n'};r={'a':'right\n'}
        self.assertIsNone(integrate(b,l,r,shared_paths=['a'])['candidate']);self.assertFalse(integrate(b,{},r,shared_paths=['a'])['passed'])
    def test_merge_path_conflict(self):
        with self.assertRaises(IsolationError):integrate({}, {'A/x':'1'},{'a/y':'2'})
    def test_release_manifest_and_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'examples').mkdir();(root/'examples/test.json').write_text('{}');out=root/'output';out.mkdir();results=[]
            for name in REQUIRED:
                p=out/(name+'.log');p.write_text('fixture only');results.append({'name':name,'passed':True,'exit_code':0,'tests':1,'log':p.name,'log_sha256':sha_file(p)})
            results[0]['skipped'] = 0
            (out/'workbench').mkdir()
            artifacts = {}
            for page in ('research','projects','discovery'):
                file = out/'workbench'/f'{page}-desktop.png'
                file.write_bytes(b'fixture screenshot bytes')
                artifacts[file.relative_to(out).as_posix()] = sha_file(file)
            source = source_manifest(root)
            s={'schema':3,'passed':True,'results':results,'source_sha256':source,
               'source_digest':manifest_digest(source),'artifacts':artifacts}
            self.assertTrue(verify(root,out,s)['passed']);(out/'python.log').write_text('changed');self.assertFalse(verify(root,out,s)['passed']);(root/'examples/test.json').write_text('[]');self.assertIn('source inputs changed',verify(root,out,s)['failures'])
    def test_release_missing_or_failed(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(verify(d,d,{'schema':2,'passed':True,'results':[],'source_sha256':{}})['passed'])
    def test_stress_oracle_real_reference(self):
        path=Path(__file__).resolve().parents[1]/'examples/bench_projects/table-merge/app.py'
        cases=table_variants(90314);self.assertEqual(cases,table_variants(90314));self.assertNotEqual(cases,table_variants(90315))
        for case in cases:
            with self.subTest(case=case['id']):
                p=subprocess.run([sys.executable,str(path)],input=json.dumps(case['input']),text=True,capture_output=True,timeout=3)
                self.assertEqual(p.returncode,0,p.stderr);self.assertEqual(json.loads(p.stdout),case['expected'])
    def test_stress_detects_constant_grid_mutant(self):
        cases=table_variants(7);runner=Mock();runner.run.return_value={'exit_code':0,'output':'{"grid":[]}' }
        self.assertFalse(independent_acceptance(runner,'.',['python'],cases)['passed'])
