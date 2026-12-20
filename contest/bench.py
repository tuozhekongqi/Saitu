"""Saitu-Bench v0.1: public synthetic development tasks; private holdouts are operator-owned.

The harness never runs candidates on the host. Reference verification is a separate
trusted unit-test activity. A benchmark score is not a contest score.
"""
import argparse
import json
from pathlib import Path
from .isolated import DockerRunner, independent_acceptance, validate_cases
from .p0_review import manifest, review
from .store import digest

CATALOG = {
'algorithm': [
 ('interval-union','Return total covered length of half-open intervals.', [([[0,4],[2,6]],6),([],0),([[-3,-1],[2,4]],4)]),
 ('unique-order','Remove duplicates, preserving first occurrence.', [([2,1,2,3],[2,1,3]),([],[]),([0,0,-1],[0,-1])]),
 ('run-length','Encode consecutive equal strings as [value,count] pairs.', [(['a','a','b'],[['a',2],['b',1]]),([],[]),(['x','y','x'],[['x',1],['y',1],['x',1]])]),
 ('median','Return numeric median; empty list returns null.', [([5,1,3],3),([1,4],2.5),([],None)]),
 ('top-frequency','Return most frequent integer; smallest on ties; null for empty.', [([4,1,4,1],1),([9,9,1],9),([],None)]),
 ('brackets','Return whether bracket string is balanced, using ()[]{}.', [('([])',True),('([)]',False),('',True)])],
'frontend': [
 ('filter-list','Return visible strings containing case-insensitive query, in original order.', [({'items':['Alpha','Beta'],'query':'AL'},['Alpha']),({'items':['x'],'query':''},['x']),({'items':[],'query':'a'},[])]),
 ('pagination','Return 1-based page slice; page beyond end returns empty.', [({'items':[1,2,3,4],'page':2,'size':2},[3,4]),({'items':[1],'page':3,'size':2},[]),({'items':[],'page':1,'size':3},[])]),
 ('form-validation','Return list of invalid fields in order name,email. Name nonblank; email has exactly one @ with nonblank sides.', [({'name':'','email':'x'},['name','email']),({'name':'A','email':'a@b'},[]),({'name':'A','email':'a@@b'},['email'])]),
 ('selection','Toggle item in selection, preserving order; append if absent.', [({'selected':[1,2],'toggle':1},[2]),({'selected':[1],'toggle':3},[1,3]),({'selected':[],'toggle':0},[0])]),
 ('sort-rows','Sort records ascending by score, stable for ties; return names.', [([{'name':'b','score':2},{'name':'a','score':1}],['a','b']),([],[]),([{'name':'z','score':1},{'name':'a','score':1}],['z','a'])]),
 ('chart-buckets','Return counts of nonnegative integers in buckets [0,10),[10,20),[20,infinity).', [([0,9,10,20],[2,1,1]),([], [0,0,0]),([19,20,99],[0,1,2])])],
'backend': [
 ('inventory','Apply signed stock changes sequentially; reject changes causing negative stock; return final stock.', [({'stock':3,'changes':[-4,2,-1]},4),({'stock':0,'changes':[-1]},0),({'stock':2,'changes':[]},2)]),
 ('idempotency','Sum amounts of first event for each id, ignoring duplicates.', [([{'id':'a','amount':3},{'id':'a','amount':9}],3),([],0),([{'id':'a','amount':-2},{'id':'b','amount':5}],3)]),
 ('role-policy','Return true only if role is admin or role is owner and owns is true.', [({'role':'owner','owns':True},True),({'role':'owner','owns':False},False),({'role':'admin','owns':False},True)]),
 ('rate-window','Count timestamps in inclusive interval [now-window,now].', [({'times':[0,5,10,11],'now':10,'window':5},2),({'times':[],'now':10,'window':5},0),({'times':[9,10,10],'now':10,'window':0},2)]),
 ('ledger','Return balances per account by summing signed events.', [([['a',5],['b',2],['a',-3]],{'a':2,'b':2}),([],{}),([['a',0]],{'a':0})]),
 ('version-conflict','Return updated value and version+1 only if requested revision equals current; otherwise unchanged.', [({'version':1,'value':'a','expected':1,'new':'b'},{'version':2,'value':'b'}),({'version':2,'value':'a','expected':1,'new':'b'},{'version':2,'value':'a'}),({'version':0,'value':None,'expected':0,'new':0},{'version':1,'value':0})])],
'agent': [
 ('tool-allowlist','Return allowed tool names from requested sequence, ignoring duplicates and unknowns.', [({'allowed':['read'],'requested':['write','read','read']},['read']),({'allowed':[],'requested':['read']},[]),({'allowed':['a','b'],'requested':['b','a']},['b','a'])]),
 ('budget-plan','Choose tasks in given order while each cost fits remaining budget; skip unaffordable tasks; return ids.', [({'budget':5,'tasks':[['a',6],['b',2],['c',3]]},['b','c']),({'budget':0,'tasks':[['a',1]]},[]),({'budget':2,'tasks':[['a',2],['b',1]]},['a'])]),
 ('dependency-ready','Return pending task ids whose every dependency is in done, in input order.', [({'done':['a'],'pending':[['b',['a']],['c',['b']]]},['b']),({'done':[],'pending':[['a',[]]]},['a']),({'done':[],'pending':[['a',['x']]]},[])]),
 ('retry-policy','Return retry only for timeout_read or unavailable_read and attempts < limit; otherwise stop.', [({'error':'timeout_read','attempts':1,'limit':2},'retry'),({'error':'timeout_write','attempts':0,'limit':2},'stop'),({'error':'unavailable_read','attempts':2,'limit':2},'stop')]),
 ('evidence-check','Return ids of claims having at least one source id in known list.', [({'known':['s1'],'claims':[['a',['s2']],['b',['s1']]]},['b']),({'known':[],'claims':[['a',[]]]},[]),({'known':['x'],'claims':[['a',['x','y']],['b',['x']]]},['a','b'])]),
 ('approval-gate','Return execute only when approved is true and revision equals approved_revision; otherwise block.', [({'approved':True,'revision':2,'approved_revision':2},'execute'),({'approved':True,'revision':2,'approved_revision':1},'block'),({'approved':False,'revision':1,'approved_revision':1},'block')])],
'repair': [
 ('sum-negative','Repair sum so signed integers including negatives are counted.', [([-2,3],1),([],0),([-5,-1],-6)]),
 ('off-by-one','Repair count of integers from zero through n inclusive, n>=0.', [(0,1),(3,4),(10,11)]),
 ('zero-value','Repair fallback: return default only when value is null.', [({'value':0,'default':7},0),({'value':None,'default':7},7),({'value':False,'default':7},False)]),
 ('empty-list','Repair max; return null for empty list.', [([],None),([-4,-2],-2),([3],3)]),
 ('casefold','Repair case-insensitive ASCII equality.', [(['A','a'],True),(['a','b'],False),(['',''],True)]),
 ('strict-bool','Repair validation to accept only actual boolean true, not integers.', [(1,False),(True,True),('true',False)])]
}
STARTERS={'sum-negative':'sum(n for n in x if n>=0)','off-by-one':'x','zero-value':'x["value"] or x["default"]','empty-list':'max(x)','casefold':'x[0]==x[1]','strict-bool':'x==True'}


def tasks():
    for category, entries in CATALOG.items():
        for name, requirement, pairs in entries:
            yield {'id':name,'category':category,'requirement':requirement,'cases':[{'id':f'public-{i+1}','input':x,'expected':y} for i,(x,y) in enumerate(pairs)],'starter':('import json,sys\nx=json.load(sys.stdin)\nprint(json.dumps('+STARTERS[name]+'))\n') if name in STARTERS else None}


def task(task_id):
    return next((t for t in tasks() if t['id']==task_id), None)


def evaluate(task_id, workspace, image, argv, *, runner_factory=DockerRunner):
    t=task(task_id)
    if t is None: raise ValueError('unknown task')
    root=Path(workspace); before=manifest(root); audit=review(root,before)
    runner=runner_factory(image); runner.preflight()
    result=independent_acceptance(runner,root,argv,t['cases'],expected_manifest=before) if audit['passed'] else {'passed':False,'checks':[]}
    after=manifest(root)
    return {'task':task_id,'category':t['category'],'basis':digest(t),'image':image,'argv':argv,'source_manifest':before,'passed':result['passed'] and audit['passed'] and before==after,'audit':audit,'acceptance':result,'integrity':before==after,'scope':'public synthetic JSON logic checks; not browser, HTTP or live agent tool evaluation'}


def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='action',required=True)
    sub.add_parser('list'); q=sub.add_parser('show');q.add_argument('task')
    q=sub.add_parser('evaluate');q.add_argument('task');q.add_argument('workspace',type=Path);q.add_argument('image');q.add_argument('argv',nargs='+')
    a=p.parse_args()
    if a.action=='list': out=[{k:t[k] for k in ('id','category','requirement')} for t in tasks()]
    elif a.action=='show': out=task(a.task)
    else: out=evaluate(a.task,a.workspace,a.image,a.argv)
    print(json.dumps(out,ensure_ascii=False,indent=2)); return int(a.action=='evaluate' and not out['passed'])
if __name__=='__main__': raise SystemExit(main())
