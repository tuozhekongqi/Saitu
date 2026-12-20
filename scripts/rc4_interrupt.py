"""Interrupt a DeepSeek benchmark at its saved candidate and recover under a fresh worker."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from contest.p0_workflow import P0Workflow
from contest.provider import Provider
from contest.store import DEFAULT_PROJECT_BUDGET, Store, FlowError
from contest.p0_router import require_benchmark_model
from scripts.live_bench import report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True, help='Dedicated fresh benchmark store')
    parser.add_argument('--confirm-paid-benchmark', action='store_true', required=True)
    parser.add_argument('--budget', type=float, default=DEFAULT_PROJECT_BUDGET, help='USD per task')
    parser.add_argument('--image', required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    args = parser.parse_args()
    store = Store(args.data)
    provider = Provider(store)
    try:
        require_benchmark_model(*provider.config[:3])
    except FlowError as exc:
        parser.error(str(exc))
    if not provider.is_generation_ready():
        parser.error('configure DeepSeek V4.1 Flash credentials first')
    workflow = P0Workflow(store, provider)
    with store.read() as db:
        if db.execute('SELECT 1 FROM p0_runs').fetchone():
            parser.error('the experiment requires an unused store')
    args.evidence.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    evidence = {'interrupted': False, 'recovered': False}
    with (args.evidence/'worker.log').open('wb') as raw:
        child = subprocess.Popen([sys.executable, str(ROOT/'scripts/live_bench.py'), '--task', 'score-audit',
                                  '--data', str(args.data), '--image', args.image, '--budget', str(args.budget),
                                  '--strategy', 'workspace', '--confirm-paid-benchmark'],
                                 cwd=ROOT, stdout=raw, stderr=subprocess.STDOUT)
        try:
            while child.poll() is None and time.monotonic() - started < 600:
                with store.read() as db:
                    row = db.execute('''SELECT r.pid,r.id,r.basis,g.attempt FROM p0_runs r
                        JOIN p0_generated g ON g.run=r.id WHERE r.state='running'
                        AND NOT EXISTS (SELECT 1 FROM p0_checkpoints c WHERE c.run=g.run AND c.attempt=g.attempt)
                        LIMIT 1''').fetchone()
                if row:
                    child.kill()
                    evidence.update(interrupted=True, project=row['pid'], run=row['id'], attempt=row['attempt'])
                    break
                time.sleep(.04)
        finally:
            if child.poll() is None:
                child.kill()
            evidence['worker_exit_code'] = child.wait(timeout=10)
    if evidence['interrupted']:
        reopened = P0Workflow(Store(args.data), Provider(Store(args.data)))
        pid, rid, basis = row['pid'], row['id'], row['basis']
        deadline = time.monotonic() + 65
        while time.monotonic() < deadline:
            reopened.claim(run_id=rid)
            if reopened.get(pid, rid)['state'] == 'blocked':
                break
            time.sleep(1)
        current = reopened.get(pid, rid)
        evidence['lease_state'] = current['state']
        if current['state'] == 'blocked':
            before = report(reopened, pid, rid)['model_calls']
            reopened.recover(pid, rid, basis)
            resumed = reopened.claim(run_id=rid)
            if resumed is None:
                raise RuntimeError('resumed run could not be claimed')
            reopened.execute(resumed)
            result = report(reopened, pid, rid)
            evidence.update(resumed_report=result, model_calls_added=result['model_calls'] - before,
                            recovered=result['candidate_ready'] and result['model_calls'] == before)
    evidence['elapsed_seconds'] = round(time.monotonic() - started, 3)
    (args.evidence/'summary.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2)+'\n',
                                              encoding='utf-8')
    return int(not evidence['recovered'])


if __name__ == '__main__':
    raise SystemExit(main())
