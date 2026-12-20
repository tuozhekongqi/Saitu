"""Operator-authored professional evaluation extension. Candidate execution stays isolated.
Metrics are observations, not model self-evaluation or official competition results.
"""
from pathlib import Path
import time,json,math,hashlib
from .isolated import DockerRunner,validate_cases,independent_acceptance
from .p0_review import manifest,review
from .store import digest

def evaluate_suite(workspace,image,argv,suites,*,runner_factory=DockerRunner):
    if not isinstance(suites,list) or not 1<=len(suites)<=8:raise ValueError('1–8 suites required')
    checked=[];seen=set();total=0
    for s in suites:
        if not isinstance(s,dict) or set(s)-{'name','cases','max_wall_seconds'} or not isinstance(s.get('name'),str) or not 1<=len(s['name'])<=80 or s['name'] in seen:raise ValueError('invalid suite')
        seen.add(s['name']);validate_cases(s['cases']);total+=len(s['cases'])
        lim=s.get('max_wall_seconds')
        if lim is not None and (type(lim) not in (int,float) or not math.isfinite(lim) or not 0<lim<=300):raise ValueError('invalid wall limit')
    if total>100:raise ValueError('total cases limit')
    root=Path(workspace);before=manifest(root);audit=review(root,before);reports=[]
    if audit['passed']:
        r=runner_factory(image);r.preflight()
        for s in suites:
            start=time.monotonic();rep=independent_acceptance(r,root,argv,s['cases'],expected_manifest=before);elapsed=time.monotonic()-start
            perf=s.get('max_wall_seconds');reports.append({'name':s['name'],'cases':rep,'wall_seconds':round(elapsed,4),'max_wall_seconds':perf,'passed':rep['passed'] and (perf is None or elapsed<=perf)})
    intact=manifest(root)==before
    return {'basis_sha256':digest({'image':image,'argv':argv,'suites':suites}),'source_manifest':before,'audit':audit,'suites':reports,'passed':audit['passed'] and intact and len(reports)==len(suites) and all(r['passed'] for r in reports),'integrity':intact,'scope':'isolated JSON protocol suites; wall time includes container startup; not live HTTP/browser benchmarks'}

# public engineering-shaped protocol tasks; fixed independently computed outcomes.
def extended_tasks():
    return [
      {'id':'ledger-replay','category':'backend','requirement':'Process deposits and withdrawals in order; ignore repeated transaction IDs, reject overdraft. Return final balance and accepted IDs.','cases':[{'id':'replay','input':[{'id':'a','delta':9},{'id':'b','delta':-3},{'id':'a','delta':9},{'id':'c','delta':-8}],'expected':{'balance':6,'accepted':['a','b']}},{'id':'empty','input':[],'expected':{'balance':0,'accepted':[]}}]},
      {'id':'topological-ready','category':'agent','requirement':'Return sorted pending task IDs whose dependencies all belong to done.','cases':[{'id':'fanout','input':{'done':['a'],'tasks':{'a':[],'b':['a'],'c':['a'],'d':['b','c']}},'expected':['b','c']},{'id':'blocked','input':{'done':[],'tasks':{'a':['b'],'b':['a']}},'expected':[]}]},
      {'id':'table-normalize','category':'algorithm','requirement':'Trim each string cell; preserve empty cells and row lengths.','cases':[{'id':'ragged','input':[[' A ','  '],['B'],[]],'expected':[['A',''],['B'],[]]},{'id':'unicode','input':[[' 表格 ','数据\n']],'expected':[['表格','数据']]}]},
      {'id':'page-state','category':'frontend','requirement':'Return visible items for a 1-based page. If requested page exceeds last page, clamp to last; empty list returns empty.','cases':[{'id':'last','input':{'items':[1,2,3,4,5],'page':10,'size':2},'expected':[5]},{'id':'empty','input':{'items':[],'page':2,'size':2},'expected':[]}]}
    ]
