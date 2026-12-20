"""Opt-in DeepSeek V4.1 Flash benchmark using the real P0 workflow and Docker."""
import argparse,json,re,sys,time
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from contest.store import DEFAULT_PROJECT_BUDGET,Store,FlowError,digest,encoded,now
from contest.provider import Provider
from contest.p0_router import require_benchmark_model
from contest.p0_workflow import P0Workflow,contract
from contest.isolated import DockerRunner, IsolationError, file_hashes, workspace_files
from contest.release_gate import manifest_digest, sha_file, source_manifest
from contest.structured import PROMPT_VERSION


def report(workflow,pid,rid):
    r = workflow.get(pid, rid)
    result = r['result'] or {}
    evidence = result.get('evidence', {})
    history_file = workflow.store.root / 'p0-workspaces' / rid / 'history.json'
    attempts = evidence.get('iterations') or result.get('attempts')
    if attempts is None:
        attempts = json.loads(history_file.read_text(encoding='utf-8')) if history_file.is_file() else []
    recovery_path = history_file.with_name('generation-failures.json')
    recovery = json.loads(recovery_path.read_text(encoding='utf-8')) if recovery_path.is_file() else []
    runtime_path = history_file.with_name('runtime.json')
    ledger = [x for x in workflow.provider.gateway.ledger.records() if x['project'] == pid]
    routes = [x['data'] for x in r.get('events', []) if x['kind'] == 'model_route']
    receipts = {x['data']['invocation']: x['data']['usage'] for x in r.get('events', []) if x['kind'] == 'model_receipt'}
    calls = [x['data'] for x in r.get('events', []) if x['kind'] == 'model_result']
    seen = {c.get('invocation') for c in calls}
    calls += [{'invocation': x['invocation'], 'status': 'interrupted', 'usage': receipts.get(x['invocation'])}
              for x in routes if x.get('invocation') and x['invocation'] not in seen]
    kind = workflow.provider.config[0]
    progress = [x['data'] for x in r.get('events', []) if x['kind'] == 'model_progress']
    reported = ([x for x in ledger if x['input_tokens'] is not None] if kind == 'api' else
                [{'input_tokens': x['usage']['prompt_tokens'], 'output_tokens': x['usage']['completion_tokens']}
                 for x in calls if (x.get('usage') or {}).get('source') == 'provider_reported'])
    call_count = max(len(ledger), len(calls))
    unreported = call_count - len(reported)
    first = attempts[0]['acceptance'] if attempts else {}
    best = next((a for a in attempts if a['attempt'] == result.get('best_attempt')), None)
    if result.get('best_attempt') == 0 and attempts:
        best = attempts[0].get('starter')
    final = evidence.get('acceptance') or ((best or attempts[-1])['acceptance'] if attempts else {})
    holdout = evidence.get('holdout') or result.get('holdout') or {}
    ready = r['state'] in ('ready', 'accepted')

    def coverage(group, expected):
        checks = group.get('checks', [])
        return {'passed': sum(c.get('passed') is True for c in checks), 'executed': len(checks), 'configured': expected}

    return {
        'project': pid, 'run': rid, 'state': r['state'], 'contract': r['basis'],
        'protocol': r['contract_summary']['protocol'], 'holdout_count': r['contract_summary']['holdout_count'],
        'image': r['contract_summary']['image'], 'attempts': len(attempts), 'repair_iterations': max(0, len(attempts)-1),
        'first_pass': first.get('passed'), 'final_pass': final.get('passed'), 'candidate_ready': ready,
        'holdout_pass': holdout.get('passed'), 'repair_success': ready if first.get('passed') is False else None,
        'first_cases': coverage(first, r['contract_summary']['case_count']),
        'final_cases': coverage(final, r['contract_summary']['case_count']),
        'holdout_cases': coverage(holdout, r['contract_summary']['holdout_count']),
        'static_review': (evidence.get('review') or final.get('review') or {}).get('passed'),
        'model_calls': call_count,
        'metered_calls': len(reported), 'unmetered_calls': unreported,
        'input_tokens': sum(x['input_tokens'] for x in reported) if reported else None,
        'output_tokens': sum(x['output_tokens'] for x in reported) if reported else None,
        'settled_usd': sum(x['actual'] or 0 for x in ledger if x['state'] == 'settled') / 1e6,
        'unsettled_reserved_usd': sum(x['reserved'] for x in ledger if x['state'] != 'settled') / 1e6,
        'budget_overrun': any(x['overrun'] for x in ledger),
        'billing_source': 'reported usage and operator price' if kind == 'api' else 'local inference; no provider billing',
        'provider_kind': kind, 'error': r['error'], 'model_results': calls,
        'routes': routes, 'model_receipts': receipts, 'generation_failures': recovery,
        'strategy': r['contract_summary']['strategy'],
        'runtime_inventory': json.loads(runtime_path.read_text(encoding='utf-8')) if runtime_path.is_file() else None,
        'workspace_actions': [x['data'] for x in r.get('events', []) if x['kind'] == 'workspace_actions'],
        'model_progress': progress,
        'first_generation_ok': bool(attempts) and not any(x['candidate_attempt'] == 1 for x in recovery),
        'generation_recovered': bool(recovery and attempts and recovery[0]['candidate_attempt'] == attempts[0]['attempt']),
        'public_repair_success': bool(ready and first.get('passed') is False and first.get('checks')
                                      and final.get('passed') is True and len(attempts) > 1),
        'failure_category': ('none' if ready else 'holdout' if holdout.get('passed') is False else
                             recovery[-1]['reason'] if recovery and not attempts else
                             calls[-1].get('failure_reason', 'evaluation') if calls else 'blocked'),
        'delivery_sha256': result.get('archive_sha256'),
        'prompt_version': PROMPT_VERSION,
        'workflow_events': [{'kind': x['kind'], 'created': x['created']} for x in r.get('events', [])],
        'attempt_reports': [{k: v for k, v in a.items() if k != 'usage'} for a in attempts],
        'manual_repairs': 0,
        'scope': 'single public synthetic task; case coverage and static policy are recorded separately',
    }


def run(store,provider,fixture,image,budget,*,stress_seed=None,strategy='incremental',description=None,starter=None):
    raw=json.loads(fixture.read_text(encoding='utf-8'))
    if starter is not None:
        raw['starter'] = {name:value.decode('utf-8') for name,value in workspace_files(starter).items()}
        raw['task_type'] = 'repair'
    if stress_seed is not None:
        if fixture.stem!='table-merge':raise ValueError('stress seed supported for table-merge only')
        from contest.bench_variants import table_variants
        raw['holdout_cases']+=table_variants(stress_seed)
    c=contract(dict(raw,image=image,strategy=strategy))
    DockerRunner(image).preflight()
    require_benchmark_model(*provider.config[:3])
    if not (store.root/'model-budget.json').is_file():raise ValueError('configure model budget first')
    # Public requirement text only; never expose reference source or test fixtures to model.
    description=description or ROOT/'examples/bench_requirements'/f'{fixture.stem}.md'
    objective=description.read_text(encoding='utf-8')
    if not objective.strip():raise ValueError('missing benchmark requirement')
    workflow=P0Workflow(store,provider);p=store.create('Saitu-Bench '+fixture.stem,budget,objective=objective,custom=True);pid=p['id']
    # The general contest template requires a web UI; a protocol-specific benchmark must not.
    with store.tx() as db:
        row=store._project(db,pid,p['revision']);spec=json.loads(row['spec']);spec['proposal']['requirements']=[objective];spec['proposal']['deliverables']=['Source files for the specified protocol','README.md'];spec['proposal']['limitations']=['Public synthetic benchmark; not an actual contest'];spec['benchmark']={'task':fixture.stem,'requirement_sha256':digest(objective),'protocol':c['protocol']}
        db.execute('UPDATE projects SET spec=?,spec_hash=?,revision=revision+1,updated_at=? WHERE id=?',(encoded(spec),digest(spec),now(),pid))
        store.event(db,pid,'benchmark_spec','已冻结公开基准需求；本项目不关联实际赛事。')
    p=store.get(pid);p=store.approve(pid,p['revision'],p['spec_hash']);r=workflow.prepare(pid,p['revision'],c);rid=r['id'];start=time.monotonic()
    try:
        workflow.start(pid,rid,r['basis']);owned=workflow.claim(run_id=rid)
        if not owned:raise FlowError('BENCH_CLAIM','benchmark task not claimed')
        workflow.execute(owned)
    except FlowError as e:
        return dict(report(workflow,pid,rid),launch_error=e.code,requirement_sha256=digest(objective),elapsed_seconds=round(time.monotonic()-start,3))
    return dict(report(workflow,pid,rid),requirement_sha256=digest(objective),elapsed_seconds=round(time.monotonic()-start,3))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data',type=Path,required=True)
    p.add_argument('--image',required=True)
    p.add_argument('--budget',type=float,default=DEFAULT_PROJECT_BUDGET)
    p.add_argument('--task',required=True)
    p.add_argument('--casebook',type=Path,help='Operator-owned directory containing contracts/ and requirements/')
    p.add_argument('--starter',type=Path,help='Bounded initial repository for workspace repair tasks')
    p.add_argument('--confirm-paid-benchmark',action='store_true',required=True)
    p.add_argument('--stress-seed',type=int)
    p.add_argument('--strategy',choices=('direct','incremental','workspace'),default='incremental')
    p.add_argument('--evidence', type=Path)
    a=p.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,79}', a.task):
        p.error('invalid task name')
    fixture = (a.casebook/'contracts' if a.casebook else ROOT/'examples/bench_projects')/f'{a.task}.json'
    description = (a.casebook/'requirements'/f'{a.task}.md') if a.casebook else None
    if not fixture.is_file() or (description is not None and not description.is_file()):
        p.error('task contract and requirement must be present')
    store=Store(a.data)
    provider=Provider(store)
    try:
        require_benchmark_model(*provider.config[:3])
    except FlowError as exc:
        p.error(str(exc))
    if not provider.is_generation_ready():
        p.error('configure DeepSeek V4.1 Flash credentials first')
    before=source_manifest(ROOT)
    if a.evidence:
        a.evidence.mkdir(parents=True, exist_ok=False)
    try:
        result=run(store,provider,fixture,a.image,a.budget,stress_seed=a.stress_seed,
                   strategy=a.strategy,description=description,starter=a.starter)
    except (FlowError, IsolationError, ValueError, OSError) as exc:
        result={'candidate_ready':False,'error':str(exc),'state':'preflight_failed'}
    frozen = json.loads(fixture.read_text(encoding='utf-8'))
    result.update(task=a.task,evidence_kind='live_model_and_docker',
                  task_type=frozen.get('task_type', 'general'), fixture_sha256=sha_file(fixture),
                  public_cases_sha256=digest(frozen['cases']), holdout_cases_sha256=digest(frozen['holdout_cases']),
                  stress_seed=a.stress_seed, casebook=bool(a.casebook))
    passed=(result['candidate_ready'] and result.get('final_pass') is True
            and result.get('holdout_pass') is True and result.get('model_calls',0)>0
            and result.get('unsettled_reserved_usd')==0 and result.get('unmetered_calls')==0 and result.get('budget_overrun') is False
            and source_manifest(ROOT)==before)
    log=json.dumps(result,ensure_ascii=False,indent=2)
    if a.evidence:
        (a.evidence/'benchmark.log').write_text(log+'\n',encoding='utf-8')
        if result.get('attempt_reports'):
            root = store.root/'p0-workspaces'/result['run']
            with ZipFile(a.evidence/'attempts.zip','x',ZIP_DEFLATED) as archive:
                for attempt in result['attempt_reports']:
                    name = f"attempt-{attempt['attempt']}"
                    files = workspace_files(root/name)
                    if file_hashes(files) != attempt['manifest']:
                        raise IsolationError('attempt altered before evidence export')
                    for filename, content in sorted(files.items()):
                        archive.writestr(name+'/'+filename, content)
        if result.get('run'):
            root = store.root/'p0-workspaces'/result['run']
            for path in [*root.glob('map-*.json'), *root.glob('original.json')]:
                (a.evidence/path.name).write_bytes(path.read_bytes())
            responses = sorted((root/'responses').glob('*.json'))
            if responses:
                with ZipFile(a.evidence/'responses.zip','x',ZIP_DEFLATED) as archive:
                    for response in responses:
                        archive.write(response, response.name)
            checkpoints = sorted(root.glob('generation-*.json'))
            checkpoints = [f for f in checkpoints if f.name != 'generation-failures.json']
            if checkpoints:
                with ZipFile(a.evidence/'generation-stages.zip', 'x', ZIP_DEFLATED) as archive:
                    for meta in checkpoints:
                        files = workspace_files(meta.with_suffix(''))
                        if file_hashes(files) != json.loads(meta.read_text(encoding='utf-8'))['manifest']:
                            raise IsolationError('stage altered before evidence export')
                        archive.write(meta, meta.name)
                        for filename, content in sorted(files.items()):
                            archive.writestr(meta.stem+'/'+filename, content)
        if result['candidate_ready']:
            payload=P0Workflow(store,provider).download(result['project'],result['run'],candidate=True)
            (a.evidence/'candidate.zip').write_bytes(payload)
        artifacts={f.name:sha_file(f) for f in a.evidence.iterdir()}
        summary={'schema':1,'kind':'live-benchmark','passed':passed,'source_digest':manifest_digest(before),
                 'artifacts':artifacts,'benchmark':result}
        (a.evidence/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(log)
    return int(not passed)
if __name__=='__main__':raise SystemExit(main())
