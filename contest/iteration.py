"""Derive work items exclusively from the approved design and public observations."""
from .repair import select_base
from .store import digest


def public_links(proposal, analysis, public):
    links = {}
    rules = (proposal.get('business') or {}).get('rules', [])
    for case in public:
        key = case['id']
        quote = analysis['case_sources'][key]
        matches = [r for r in rules if quote in r['quote'] or r['quote'] in quote]
        links[key] = {'source': quote, 'rules': [r['id'] for r in matches],
                      'kinds': list(dict.fromkeys(r['kind'] for r in matches))}
    return links


def summarize(record, links):
    report = record['acceptance']
    rows = {row['id']: row for row in report.get('checks', [])}
    impacted = []
    for key, link in links.items():
        if key not in rows or rows[key].get('passed') is not True:
            impacted.append({'case':key, **link, 'status':'failed' if key in rows else 'unobserved'})
    return {'attempt':record['attempt'], 'passed':sum(r.get('passed') is True for r in rows.values()),
            'observed':len(rows), 'pending':impacted, 'decision':record.get('repair_decision'),
            'files':[item['path'] for item in record.get('changes', [])]}


def repair_targets(record, links, files):
    pending = summarize(record, links)['pending']
    kinds = {k for item in pending if item['status']=='failed' for k in item['kinds']}
    targets = []
    if kinds.intersection({'conflict', 'permission', 'state'}):
        targets.append(('domain.py', 'Recheck authority, current state, and mutation in one transaction.'))
        targets.append(('storage.py', 'Inspect lock scope, stale versions and persistence across requests.'))
    if kinds.intersection({'privacy','export'}):
        targets.append(('business.py', 'Check the exported columns and redaction, including the downloaded data.'))
        targets.append(('pages.py', 'Trace the actual download or view back to authorized server data.'))
    if 'freshness' in kinds:
        targets.append(('pages.py','Compare the displayed state with the latest acknowledged read.'))
    if pending:
        targets.append(('business.py','Compare the operation and response with the approved interface.'))
    return {'unresolved':pending, 'inspect':[{'file':k, 'reason':reason} for k,reason in targets if k in files]}


def retained(history):
    best, _ = select_base(history)
    return best['attempt'], best['manifest']


def prior_repairs(history, earlier=()):
    """Bound cross-round memory to public outcomes and changed source paths."""
    by_hash = {item['hash']: item for item in earlier}
    for record in history:
        if record['acceptance']['passed']:
            continue
        key = digest(record['manifest'])
        decision = record.get('repair_decision') or {}
        by_hash.pop(key, None)
        by_hash[key] = {
            'hash':key,
            'files':[x['path'] for x in record.get('changes', []) if not x['path'].startswith('saitu_')][:6],
            'diagnosis':record.get('diagnosis', [])[:6],
            'failed':[r['id'] for r in record['acceptance']['checks'] if not r['passed']][:8],
            'regressions':decision.get('regressions', [])[:8],
            'unobserved':decision.get('unobserved', [])[:8],
        }
    return list(by_hash.values())[-6:]
