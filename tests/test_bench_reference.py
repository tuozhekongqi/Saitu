import unittest
from collections import Counter
from statistics import median
from contest.bench import tasks


def reference(name,x):
    if name=='interval-union':
        # Integer endpoints in public fixtures: distinct unit segments, independent from merge algorithm.
        return len({v for a,b in x for v in range(a,b)})
    if name=='unique-order':return list(dict.fromkeys(x))
    if name=='run-length':
        from itertools import groupby
        return [[k,len(list(g))] for k,g in groupby(x)]
    if name=='median':return median(x) if x else None
    if name=='top-frequency':return min(Counter(x),key=lambda k:(-x.count(k),k)) if x else None
    if name=='brackets':
        while any(k in x for k in ('()','[]','{}')):
            for k in ('()','[]','{}'):x=x.replace(k,'')
        return not x
    if name=='filter-list':return [i for i in x['items'] if x['query'].lower() in i.lower()]
    if name=='pagination':return x['items'][(x['page']-1)*x['size']:x['page']*x['size']]
    if name=='form-validation':
        a=x['email'].split('@');return (['name'] if not x['name'].strip() else [])+(['email'] if len(a)!=2 or not all(v.strip() for v in a) else [])
    if name=='selection':return [v for v in x['selected'] if v!=x['toggle']] if x['toggle'] in x['selected'] else x['selected']+[x['toggle']]
    if name=='sort-rows':return [r['name'] for r in sorted(x,key=lambda r:r['score'])]
    if name=='chart-buckets':return [sum(v<10 for v in x),sum(10<=v<20 for v in x),sum(v>=20 for v in x)]
    if name=='inventory':
        n=x['stock']
        for v in x['changes']:
            if n+v>=0:n+=v
        return n
    if name=='idempotency':
        seen=set();amount=0
        for v in x:
            if v['id'] not in seen:amount+=v['amount'];seen.add(v['id'])
        return amount
    if name=='role-policy':return x['role']=='admin' or (x['role']=='owner' and x['owns'])
    if name=='rate-window':return sum(x['now']-x['window']<=v<=x['now'] for v in x['times'])
    if name=='ledger':return {k:sum(v for a,v in x if a==k) for k,_ in x}
    if name=='version-conflict':return {'version':x['version']+1,'value':x['new']} if x['version']==x['expected'] else {'version':x['version'],'value':x['value']}
    if name=='tool-allowlist':return list(dict.fromkeys(v for v in x['requested'] if v in x['allowed']))
    if name=='budget-plan':
        out=[];budget=x['budget']
        for k,c in x['tasks']:
            if c<=budget:out.append(k);budget-=c
        return out
    if name=='dependency-ready':return [k for k,deps in x['pending'] if set(deps)<=set(x['done'])]
    if name=='retry-policy':return 'retry' if x['error'] in ('timeout_read','unavailable_read') and x['attempts']<x['limit'] else 'stop'
    if name=='evidence-check':return [k for k,refs in x['claims'] if set(refs)&set(x['known'])]
    if name=='approval-gate':return 'execute' if x['approved'] and x['revision']==x['approved_revision'] else 'block'
    if name=='sum-negative':return sum(x)
    if name=='off-by-one':return len(range(x+1))
    if name=='zero-value':return x['default'] if x['value'] is None else x['value']
    if name=='empty-list':return max(x,default=None)
    if name=='casefold':return x[0].lower()==x[1].lower()
    if name=='strict-bool':return x is True
    raise AssertionError(name)

class BenchReferenceTests(unittest.TestCase):
    def test_all_90_public_cases_against_reference(self):
        import json
        count=0
        for t in tasks():
            for c in t['cases']:
                with self.subTest(task=t['id'],case=c['id']):
                    self.assertEqual(json.dumps(reference(t['id'],c['input']),sort_keys=True),json.dumps(c['expected'],sort_keys=True))
                    count+=1
        self.assertEqual(count,90)
