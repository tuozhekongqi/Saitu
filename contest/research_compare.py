"""Evidence-first comparison; supplied URLs are fetched by the existing safe source reader."""
from .sources import fetch_source, normalize_url
from .store import digest


def compare_sources(entries, reader=fetch_source):
    if not isinstance(entries,list) or not 1<=len(entries)<=12:
        raise ValueError('provide 1–12 sources')
    sources=[]; seen=set()
    for e in entries:
        role=e['role']; url=normalize_url(e['url'])
        if role not in ('official','past_work','competitor','dataset') or url in seen: raise ValueError('invalid role or duplicate URL')
        seen.add(url)
        try:
            d=reader(url)
            text=d.get('text','')
            if not isinstance(text,str) or not text.strip(): raise ValueError('empty source')
            sources.append({'role':role,'url':url,'title':d.get('title',''),'snapshot_hash':digest(text),
                            'text':text[:30000],'truncated':len(text)>30000,'status':'retrieved; authority not yet confirmed'})
        except Exception as exc:
            sources.append({'role':role,'url':url,'status':'unavailable','error':type(exc).__name__})
    return {'sources':sources,'comparison_questions':['官方资格、截止时间、评分与交付规则是什么？','往届作品解决了什么问题？','同类产品有哪些已验证能力与缺口？','数据与许可是否可用？','三个候选方案的创新、成本与验收条件是什么？'],
            'status':'research evidence collected; review required','basis_hash':digest(sources)}
