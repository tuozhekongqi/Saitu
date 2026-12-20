"""Extract observed engineering lessons from actual P0 run records."""
from .store import encoded
from .strategic import tokens

def lessons(workflow,pid,query='',limit=20):
    if not isinstance(query,str) or len(query)>1000 or type(limit) is not int or not 1<=limit<=50:raise ValueError('invalid query')
    q=tokens(query);out=[]
    for run in workflow.list(pid):
        result=run.get('result') or {};history=result.get('attempts') or result.get('evidence',{}).get('iterations') or []
        for h in history:
            checks=h.get('acceptance',{}).get('checks',[]);audit=h.get('acceptance',{}).get('review',{});failed=[c.get('id') for c in checks if c.get('passed') is not True];findings=audit.get('findings',[])
            if not failed and not findings:continue
            rec={'run':run['id'],'revision':run['revision'],'spec_hash':run['spec_hash'],'attempt':h['attempt'],'failed_case_ids':failed,'findings':findings,'changed_paths':[c.get('path') for c in h.get('changes',[])],'source_manifest':h['manifest'],'status':'observed failure; cause and repair applicability need review'}
            if not q or q & tokens(encoded(rec)):out.append(rec)
    return out[:limit]
