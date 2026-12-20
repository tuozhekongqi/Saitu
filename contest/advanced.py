"""Explicit operator CLI for paid-call reconciliation and multi-file development."""
import argparse
import json
from pathlib import Path
from .store import Store
from .provider import Provider
from .p0_workflow import P0Workflow
from .research_compare import compare_sources
from .lifecycle import Lifecycle
from .engine import Engine

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--data',required=True,type=Path)
    sub=parser.add_subparsers(dest='action',required=True)
    sub.add_parser('calls');sub.add_parser('status')
    p=sub.add_parser('reconcile');p.add_argument('call_id');p.add_argument('input_tokens',type=int);p.add_argument('output_tokens',type=int);p.add_argument('--confirm-provider-usage',action='store_true',required=True)
    p=sub.add_parser('acknowledge-overrun');p.add_argument('call_id');p.add_argument('evidence');p.add_argument('--confirm-billing',action='store_true',required=True)
    p=sub.add_parser('external-prepare');p.add_argument('project_id');p.add_argument('engine',choices=['codex','claude']);p.add_argument('cap_usd');p.add_argument('output',type=Path);p.add_argument('--confirm-provider-cap',action='store_true',required=True)
    p=sub.add_parser('external-settle');p.add_argument('call_id');p.add_argument('actual_usd');p.add_argument('evidence');p.add_argument('--confirm-billing',action='store_true',required=True)
    p=sub.add_parser('develop');p.add_argument('contract',type=Path);p.add_argument('output',type=Path)
    p=sub.add_parser('research');p.add_argument('entries',type=Path);p.add_argument('output',type=Path)
    p=sub.add_parser('compare-options');p.add_argument('report',type=Path);p.add_argument('options',type=Path)
    p=sub.add_parser('research-draft');p.add_argument('report',type=Path);p.add_argument('goal');p.add_argument('--confirm-model-call',action='store_true',required=True)
    p=sub.add_parser('research-index');p.add_argument('report',type=Path)
    p=sub.add_parser('find-assets');p.add_argument('query');p.add_argument('--limit',type=int,default=5)
    p=sub.add_parser('archive');p.add_argument('project_id');p.add_argument('--run-id')
    p=sub.add_parser('unified');p.add_argument('project_id')
    p=sub.add_parser('restore-asset');p.add_argument('manifest_hash');p.add_argument('output',type=Path)
    p=sub.add_parser('handoff');p.add_argument('project_id');p.add_argument('manifest_hash');p.add_argument('--run-id')
    p=sub.add_parser('receipt');p.add_argument('handoff_id');p.add_argument('state',choices=['attempt_unknown','receipt_reported']);p.add_argument('evidence')
    p=sub.add_parser('schedule');p.add_argument('handoff_id');p.add_argument('due_epoch',type=float);p.add_argument('note')
    p=sub.add_parser('claim');p.add_argument('worker');p.add_argument('--lease',type=int,default=60)
    p=sub.add_parser('finish');p.add_argument('task_id');p.add_argument('fence');p.add_argument('result')
    args=parser.parse_args(); store=Store(args.data);provider=Provider(store);lifecycle=Lifecycle(store)
    if args.action=='calls': out=provider.gateway.ledger.records()
    elif args.action=='reconcile':
        # Stop all workbench workers first; pending may still be executing otherwise.
        out={'settled_micro_usd':provider.gateway.ledger.settle(args.call_id,args.input_tokens,args.output_tokens)}
    elif args.action=='acknowledge-overrun':
        provider.gateway.ledger.acknowledge_overrun(args.call_id,args.evidence)
        out={'call_id':args.call_id,'acknowledged':True}
    elif args.action=='external-prepare':
        from .external_agent import prepare
        if args.output.exists(): raise SystemExit('output must not exist')
        job=prepare(store,provider.gateway.ledger,args.project_id,args.engine,args.cap_usd)
        with args.output.open('x',encoding='utf-8') as f:json.dump(job,f,ensure_ascii=False,indent=2)
        out={'job':job['id'],'saved':str(args.output),'state':'reserved'}
    elif args.action=='external-settle':
        from .store import money
        with store.tx() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='v06_dispatch'").fetchone() and db.execute("SELECT 1 FROM v06_dispatch WHERE id=? AND state IN ('queued','running')",(args.call_id,)).fetchone():raise SystemExit('job still queued/running; stop or reconcile dispatch first')
            out=provider.gateway.ledger.settle_external(args.call_id,money(args.actual_usd),args.evidence)
    elif args.action=='status':out={'assets':lifecycle.assets(),'handoffs':lifecycle.handoffs(),'followups':lifecycle.followups()}
    elif args.action=='develop':
        c=json.loads(args.contract.read_text(encoding='utf-8')); project=store.get(c['project_id'])
        if project['phase']!='approved' or project['spec_hash']!=c['spec_hash']: raise SystemExit('approved matching project required')
        # CLI is an explicit operator approval of the imported contract. Use the same queue and gates as Web.
        if args.output.exists(): raise SystemExit('output directory must not exist')
        workflow=P0Workflow(store,provider)
        run=workflow.prepare(project['id'],project['revision'],c)
        workflow.start(project['id'],run['id'],run['basis'])
        owned=workflow.claim(run_id=run['id'])
        if owned: workflow.execute(owned)
        out=workflow.get(project['id'],run['id'])
        args.output.mkdir(parents=True,exist_ok=False)
        (args.output/'status.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
        if out['state']=='ready':
            (args.output/'candidate.zip').write_bytes(workflow.download(project['id'],run['id'],candidate=True))
    elif args.action=='research':
        out=compare_sources(json.loads(args.entries.read_text(encoding='utf-8')));args.output.write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8');out={'saved':str(args.output),'sources':len(out['sources'])}
    elif args.action=='research-draft':
        from .research_draft import draft
        out=draft(provider,json.loads(args.report.read_text(encoding='utf-8')),args.goal)
    elif args.action=='research-index':
        from .strategic import evidence_index
        out=evidence_index(json.loads(args.report.read_text(encoding='utf-8')))
    elif args.action=='compare-options':
        from .strategic import compare_options
        out=compare_options(json.loads(args.report.read_text(encoding='utf-8')),json.loads(args.options.read_text(encoding='utf-8')))
    elif args.action=='find-assets':
        from .strategic import retrieve_assets
        out=retrieve_assets(lifecycle,args.query,args.limit)
    elif args.action=='unified':
        from .unified import summary
        out=summary(store,P0Workflow(store,provider),args.project_id)
    elif args.action=='archive':
        if args.run_id:
            from .unified import archive_release
            out=archive_release(lifecycle,P0Workflow(store,provider),args.project_id,args.run_id)
        else:out=lifecycle.archive(Engine(store),args.project_id)
    elif args.action=='restore-asset':
        payload=lifecycle.read_asset(args.manifest_hash)
        with args.output.open('xb') as f: f.write(payload)
        out={'saved':str(args.output)}
    elif args.action=='handoff':
        if args.run_id:
            from .unified import prepare_handoff
            out=prepare_handoff(lifecycle,P0Workflow(store,provider),args.project_id,args.run_id,args.manifest_hash)
        else:out=lifecycle.prepare(Engine(store),args.project_id,args.manifest_hash)
    elif args.action=='receipt':out=lifecycle.mark_manual(args.handoff_id,args.state,args.evidence)
    elif args.action=='schedule':out={'id':lifecycle.schedule(args.handoff_id,args.note,args.due_epoch)}
    elif args.action=='claim':out=lifecycle.claim(args.worker,args.lease)
    else:
        lifecycle.finish(args.task_id,args.fence,args.result);out={'state':'done'}
    print(json.dumps(out,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
