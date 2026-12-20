"""Run and compare Saitu-Bench suites. Every launched run has a row."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from contest.release_gate import manifest_digest, sha_file, source_manifest
from contest.executor import atomic_json
from contest.provider import Provider
from contest.p0_router import require_benchmark_model
from contest.store import DEFAULT_PROJECT_BUDGET, FlowError

FIXTURES = ROOT / 'examples/bench_projects'
SMOKE = ('score-audit', 'table-merge', 'inventory-api')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def aggregate(rows):
    count = len(rows)
    return {
        'launched': count,
        'passed': sum(r['passed'] for r in rows),
        'first_generation_passed': sum(r.get('first_generation_ok') is True for r in rows),
        'first_public_passed': sum(r.get('first_pass') is True for r in rows),
        'final_public_passed': sum(r.get('final_pass') is True for r in rows),
        'holdout_passed': sum(r.get('holdout_pass') is True for r in rows),
        'generation_recovered': sum(r.get('generation_recovered') is True for r in rows),
        'public_repairs': sum(r.get('public_repair_success') is True for r in rows),
        'settled_usd': sum(r.get('settled_usd') or 0 for r in rows),
        'unmetered_calls': sum(r.get('unmetered_calls') or 0 for r in rows),
    }


def run(args):
    fixtures = SMOKE if args.suite == 'smoke' else tuple(f.stem for f in sorted(FIXTURES.glob('*.json')) if f.stem not in SMOKE)
    frozen = {name: sha_file(FIXTURES/f'{name}.json') for name in fixtures}
    result_dir = args.evidence.resolve()
    result_dir.mkdir(parents=True, exist_ok=False)
    begin = manifest_digest(source_manifest(ROOT))
    rows = []
    for trial in range(1, args.repeat + 1):
        for task in fixtures:
            name = f'{trial:02d}-{task}'
            target = result_dir/'runs'/name
            started = time.monotonic()
            row = {'trial': trial, 'task': task, 'fixture_sha256': frozen[task], 'state': 'started', 'passed': False,
                   'started_at': datetime.now(timezone.utc).isoformat()}
            rows.append(row)
            atomic_json(result_dir/'runs.json', rows)
            cmd = [sys.executable, str(ROOT/'scripts/live_bench.py'), '--data', str(args.data.resolve()),
                   '--image', args.image, '--budget', str(args.budget), '--task', task,
                   '--confirm-paid-benchmark', '--evidence', str(target), '--strategy', args.strategy]
            log_path = result_dir/(name+'.log')
            with log_path.open('wb') as log:
                try:
                    exit_code = subprocess.run(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=720).returncode
                except subprocess.TimeoutExpired:
                    row['state'] = 'timed_out'
                    exit_code = None
            row['exit_code'] = exit_code
            row['process_seconds'] = round(time.monotonic() - started, 3)
            row['raw_log_sha256'] = sha_file(log_path)
            if (target/'summary.json').is_file():
                result = read(target/'summary.json')
                row.update(result['benchmark'])
                row['passed'] = (exit_code == 0 and result['passed'] is True and result['source_digest'] == begin
                                 and row.get('fixture_sha256') == frozen[task])
            elif row['state'] != 'timed_out':
                row['state'] = 'missing_result'
            if row['state'] in ('missing_result', 'timed_out'):
                row['failure_category'] = row['state']
            atomic_json(result_dir/'runs.json', rows)
    totals = aggregate(rows)
    report = {'schema': 2, 'kind': 'saitu-bench', 'scope': 'DeepSeek V4.1 Flash and Docker',
              'suite': args.suite, 'strategy': args.strategy, 'tasks': frozen, 'runs': rows,
              'totals': totals, 'source_digest': begin}
    write(result_dir/'benchmark-suite.json', report)
    if args.suite == 'smoke':
        artifacts = {path.relative_to(result_dir).as_posix(): sha_file(path)
                     for path in result_dir.rglob('*') if path.is_file()}
        checks = {task: any(r['task'] == task and r['passed'] for r in rows) for task in SMOKE}
        checks['denominator'] = len(rows) == args.repeat * len(SMOKE)
        checks['all_launched_passed'] = totals['passed'] == totals['launched']
        write(result_dir/'summary.json', {
            'schema': 1, 'kind': 'live-suite', 'source_digest': begin, 'checks': checks,
            'artifacts': artifacts, 'passed': all(checks.values()) and begin == manifest_digest(source_manifest(ROOT)),
        })
    print(json.dumps(totals, indent=2))
    return int(totals['passed'] != totals['launched'])


def compare(args):
    prior, current = (read(path) for path in (args.before, args.after))
    common = {task for task, frozen in prior['tasks'].items() if current['tasks'].get(task) == frozen}
    metrics = ('trial', 'passed', 'first_cases', 'final_cases', 'holdout_cases', 'model_calls', 'input_tokens',
               'output_tokens', 'elapsed_seconds', 'settled_usd', 'unmetered_calls', 'manual_repairs',
               'failure_category', 'public_cases_sha256', 'holdout_cases_sha256', 'requirement_sha256')
    def task_rows(report, task):
        return [{key: row.get(key) for key in metrics} for row in report['runs'] if row['task'] == task]
    out = {
        'comparable_tasks': sorted(common),
        'only_or_changed': sorted((prior['tasks'].keys() | current['tasks'].keys()) - common),
        'before': aggregate([r for r in prior['runs'] if r['task'] in common]),
        'after': aggregate([r for r in current['runs'] if r['task'] in common]),
        'tasks': {task: {'before': task_rows(prior, task), 'after': task_rows(current, task)}
                  for task in sorted(common)},
    }
    print(json.dumps(out, indent=2))
    return int(not common)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(required=True)
    p = subs.add_parser('run')
    p.add_argument('--confirm-paid-benchmark', action='store_true', required=True)
    p.add_argument('--budget', type=float, default=DEFAULT_PROJECT_BUDGET, help='USD per task')
    p.add_argument('--data', type=Path, required=True)
    p.add_argument('--evidence', type=Path, required=True)
    p.add_argument('--image', required=True)
    p.add_argument('--suite', choices=('smoke', 'expanded'), default='smoke')
    p.add_argument('--repeat', type=int, choices=range(1, 4), default=1)
    p.add_argument('--strategy', choices=('direct', 'incremental', 'workspace'), default='incremental')
    p.set_defaults(action=run)
    p = subs.add_parser('compare')
    p.add_argument('before', type=Path)
    p.add_argument('after', type=Path)
    p.set_defaults(action=compare)
    args = parser.parse_args()
    if args.action is run:
        try:
            provider = Provider.probe(args.data)
            require_benchmark_model(*provider.config[:3])
        except FlowError as exc:
            parser.error(str(exc))
        if not provider.is_generation_ready() or not (args.data / 'model-budget.json').is_file():
            parser.error('configure DeepSeek V4.1 Flash credentials and model budget first')
    return args.action(args)


if __name__ == '__main__':
    raise SystemExit(main())
