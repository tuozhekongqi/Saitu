"""Run only authored trusted fixtures on the test host, never generated code."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from contest.protocol_eval import evaluation_command
from contest.p0_workflow import contract

ROOT=Path(__file__).resolve().parents[1]/'examples/bench_projects'
class ReferenceProjects(unittest.TestCase):
    def test_all_public_reference_cases(self):
        fixed = ('inventory-api', 'score-audit', 'table-merge')
        self.assertEqual(self.check_cases(ROOT/f'{name}.json' for name in fixed), 12)

    def test_rc2_reference_cases_cover_six_task_types(self):
        expected = {'algorithm', 'frontend', 'backend', 'fullstack', 'repair', 'agent'}
        extensions = [f for f in sorted(ROOT.glob('*.json')) if f.stem not in ('inventory-api','score-audit','table-merge')]
        self.assertEqual({json.loads(f.read_text(encoding='utf-8'))['task_type'] for f in extensions}, expected)
        self.assertEqual(self.check_cases(extensions), 24)

    def check_cases(self, fixtures):
        count=0
        env = {'PATH': os.environ.get('PATH', ''), 'PYTHONDONTWRITEBYTECODE': '1',
               'PYTHONIOENCODING': 'utf-8'}
        if os.name == 'nt':
            env['SYSTEMROOT'] = os.environ['SYSTEMROOT']
        for f in fixtures:
            c = contract(json.loads(f.read_text(encoding='utf-8')))
            entrypoint = [sys.executable if arg == 'python' else arg for arg in c['argv']]
            # Resolve the trusted HTTP child before the harness serializes its entrypoint.
            argv = evaluation_command(c['protocol'], entrypoint)
            if argv[0] == 'python':
                argv[0] = sys.executable
            for case in c['cases']+c['holdout_cases']:
                with self.subTest(task=f.stem,case=case['id']):
                    r = subprocess.run(argv, cwd=ROOT/f.stem, input=json.dumps(case['input']),
                                       encoding='utf-8', capture_output=True, timeout=12, env=env)
                    self.assertEqual(r.returncode,0,r.stderr);self.assertEqual(json.loads(r.stdout),case['expected']);count+=1
        return count
