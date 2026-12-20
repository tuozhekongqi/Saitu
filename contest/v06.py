"""V0.6 operator tools. JSON input/output; never automatically authorize paid execution."""
import argparse,json
from pathlib import Path
from .store import Store
from .engineering import Plans
from .provider import Provider
from .dispatch import Dispatch
from .ops import backup,restore

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--data',required=True,type=Path);s=p.add_subparsers(dest='cmd',required=True)
    q=s.add_parser('plan-draft');q.add_argument('project');q.add_argument('--confirm-model-call',action='store_true',required=True)
    q=s.add_parser('plan');q.add_argument('project');q.add_argument('revision',type=int);q.add_argument('file',type=Path)
    q=s.add_parser('plan-bind');q.add_argument('project');q.add_argument('plan');q.add_argument('task');q.add_argument('run');q.add_argument('basis')
    s.add_parser('plan-tick')
    q=s.add_parser('claim');q.add_argument('plan');q.add_argument('worker');q.add_argument('kinds',nargs='+')
    q=s.add_parser('heartbeat');q.add_argument('plan');q.add_argument('task');q.add_argument('fence')
    q=s.add_parser('finish');q.add_argument('plan');q.add_argument('task');q.add_argument('fence');q.add_argument('evidence');q.add_argument('--failed',action='store_true')
    q=s.add_parser('worker-register');q.add_argument('worker');q.add_argument('engine',choices=['codex','claude'])
    q=s.add_parser('worker-revoke');q.add_argument('worker')
    q=s.add_parser('enqueue');q.add_argument('job')
    s.add_parser('dispatch-status')
    q=s.add_parser('dispatch-reconcile');q.add_argument('job');q.add_argument('evidence');q.add_argument('--confirm-stopped',action='store_true',required=True)
    q=s.add_parser('dispatch-stop-queued');q.add_argument('job')
    q=s.add_parser('watch-add');q.add_argument('url');q.add_argument('role');q.add_argument('--hours',type=int,default=24)
    s.add_parser('watch-poll');s.add_parser('watch-status')
    q=s.add_parser('watch-compare');q.add_argument('id');q.add_argument('before');q.add_argument('after')
    q=s.add_parser('watch-research');q.add_argument('ids',nargs='+')
    q=s.add_parser('watch-snapshot');q.add_argument('id');q.add_argument('hash')
    q=s.add_parser('evaluate');q.add_argument('workspace',type=Path);q.add_argument('contract',type=Path)
    s.add_parser('extended-bench')
    q=s.add_parser('lessons');q.add_argument('project');q.add_argument('--query',default='')
    q=s.add_parser('protocol-eval');q.add_argument('workspace',type=Path);q.add_argument('contract',type=Path)
    q=s.add_parser('candidate');q.add_argument('job');q.add_argument('output',type=Path)
    q=s.add_parser('backup');q.add_argument('output',type=Path);q.add_argument('--offline',action='store_true',required=True)
    q=s.add_parser('restore');q.add_argument('archive',type=Path);q.add_argument('sha256')
    a=p.parse_args()
    if a.cmd=='backup':r=backup(a.data,a.output,offline=a.offline)
    elif a.cmd=='restore':r=restore(a.archive,a.data,expected_sha256=a.sha256)
    else:
        store=Store(a.data);plans=Plans(store);d=Dispatch(store,Provider(store).gateway.ledger)
        if a.cmd.startswith('watch-'):
            from .watch import Watch
            w=Watch(store)
            if a.cmd=='watch-add':r={'id':w.add(a.url,a.role,a.hours)}
            elif a.cmd=='watch-poll':r=w.poll()
            elif a.cmd=='watch-compare':r=w.compare(a.id,a.before,a.after)
            elif a.cmd=='watch-research':r=w.research_packet(a.ids)
            elif a.cmd=='watch-snapshot':r=w.snapshot(a.id,a.hash)
            else:r=w.status()
        elif a.cmd=='lessons':
            from .learning import lessons
            from .p0_workflow import P0Workflow
            r=lessons(P0Workflow(store,Provider(store)),a.project,a.query)
        elif a.cmd=='protocol-eval':
            from .protocol_eval import evaluate_protocol
            c=json.loads(a.contract.read_text(encoding='utf-8'));r=evaluate_protocol(a.workspace,c['image'],c['protocol'],c['argv'],c['cases'])
        elif a.cmd in ('evaluate','extended-bench'):
            from .pro_evaluation import evaluate_suite,extended_tasks
            if a.cmd=='extended-bench':r=extended_tasks()
            else:
                c=json.loads(a.contract.read_text(encoding='utf-8'));r=evaluate_suite(a.workspace,c['image'],c['argv'],c['suites'])
        elif a.cmd=='plan-draft':
            from .engineering import draft_plan
            r=draft_plan(store,Provider(store),a.project)
        elif a.cmd=='plan':r=plans.create(a.project,a.revision,json.loads(a.file.read_text(encoding='utf-8')))
        elif a.cmd in ('plan-bind','plan-tick'):
            from .plan_execution import PlanExecution
            from .p0_workflow import P0Workflow
            bridge=PlanExecution(plans,P0Workflow(store,Provider(store)))
            r=bridge.bind(a.project,a.plan,a.task,a.run,a.basis) if a.cmd=='plan-bind' else bridge.tick()
        elif a.cmd=='claim':r=plans.claim(a.plan,a.worker,a.kinds)
        elif a.cmd=='heartbeat':plans.heartbeat(a.plan,a.task,a.fence);r={'ok':True}
        elif a.cmd=='finish':r=plans.finish(a.plan,a.task,a.fence,{'evidence':a.evidence},not a.failed)
        elif a.cmd=='worker-register':r=d.register(a.worker,a.engine)
        elif a.cmd=='worker-revoke':d.revoke(a.worker);r={'revoked':True}
        elif a.cmd=='enqueue':d.enqueue(a.job);r={'queued':a.job}
        elif a.cmd=='dispatch-status':r=d.list()
        elif a.cmd=='dispatch-reconcile':r=d.reconcile(a.job,a.evidence,confirm_stopped=a.confirm_stopped)
        elif a.cmd=='dispatch-stop-queued':d.stop_queued(a.job);r={'state':'blocked','billing':'operator reconciliation required'}
        else:
            candidate=d.candidate(a.job)
            with a.output.open('x',encoding='utf-8') as f:json.dump(candidate,f,ensure_ascii=False)
            r={'saved':str(a.output)}
    print(json.dumps(r,ensure_ascii=False,indent=2))
    if a.cmd in ("evaluate","protocol-eval") and not r["passed"]:raise SystemExit(1)
if __name__=='__main__':main()
