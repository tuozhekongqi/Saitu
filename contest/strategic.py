"""Evidence-bound research and approved-asset retrieval, without invented facts."""
import re
from .store import digest

ROLES=('official','past_work','competitor','dataset')


def evidence_index(report):
    """Return bounded, traceable excerpts; source authority remains separately reviewed."""
    out=[]
    for s in report['sources']:
        if 'text' not in s: continue
        for i,line in enumerate(s['text'].splitlines(),1):
            if not line.strip(): continue
            out.append({'id':f"{len(out)+1}", 'role':s['role'],'url':s['url'],'snapshot_hash':s['snapshot_hash'],'line':i,'excerpt':line[:500]})
            if len(out)>=300: return out
    return out


def compare_options(report, options, weights=None):
    """Rank operator-scored options; every dimension needs evidence; missing facts block ranking."""
    weights=weights or {'innovation':25,'feasibility':30,'fit':30,'cost_efficiency':15}
    if set(weights)!={'innovation','feasibility','fit','cost_efficiency'} or any(type(v) is not int or v<=0 for v in weights.values()) or sum(weights.values())!=100: raise ValueError('invalid weights')
    idx={x['id']:x for x in evidence_index(report)}
    if not isinstance(options,list) or not 2<=len(options)<=10: raise ValueError('provide 2–10 options')
    ranked=[]; names=set()
    for o in options:
        name=o['name']; dims=o['dimensions']
        if not isinstance(name,str) or not name.strip() or len(name)>150 or name in names or set(dims)!=set(weights): raise ValueError('invalid option')
        names.add(name); missing=[]; total=0
        for k,weight in weights.items():
            d=dims[k]; score=d.get('score'); refs=d.get('evidence_ids',[])
            if type(score) is not int or not 0<=score<=5 or not isinstance(refs,list) or not refs or any(not isinstance(r,str) or r not in idx for r in refs) or not isinstance(d.get('reason'),str) or not d['reason'].strip(): missing.append(k);continue
            total+=weight*score/5
        ranked.append({'name':name,'score':None if missing else round(total,2),'missing':missing,'dimensions':dims})
    gaps=[role for role in ROLES if not any(x['role']==role for x in idx.values())]
    ranked.sort(key=lambda r:(r['score'] is None,-(r['score'] or 0),r['name']))
    return {'options':ranked,'missing_source_roles':gaps,'basis_hash':digest({'report':report,'options':options,'weights':weights}),'weights':weights,'status':'operator-scored draft; authority, evidence relevance and competition eligibility require review'}


def tokens(s):
    s=s.casefold(); words=set(re.findall(r'[a-z0-9_]+',s)); zh=re.findall(r'[\u4e00-\u9fff]+',s)
    for w in zh:
        words.update(w[i:i+2] for i in range(len(w)-1)); words.update(w if len(w)==1 else [])
    return words


def retrieve_assets(lifecycle, query, limit=5):
    if not isinstance(query,str) or not query.strip() or len(query)>1000 or type(limit) is not int or not 1<=limit<=20: raise ValueError('invalid query')
    q=tokens(query); out=[]
    for a in lifecycle.assets():
        overlap=q & tokens(str(a.get('title','')))
        if not overlap: continue
        # Only verified archived assets; recheck archive integrity before recommending.
        try:lifecycle.read_asset(a['manifest_hash'])
        except Exception:continue
        out.append({'manifest_hash':a['manifest_hash'],'title':a['title'],'score':len(overlap)/max(1,len(q)),'matched_terms':sorted(overlap),'reuse_permission':a.get('reuse_permission','manual license and event rule review required')})
    return sorted(out,key=lambda x:(-x['score'],x['manifest_hash']))[:limit]
