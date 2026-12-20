"""Shared project/release read model and P0 archive bridge; no claim of migrated legacy state."""
import json
import hashlib
from .store import FlowError, encoded, now


def summary(store,workflow,pid):
    p=store.get(pid);runs=workflow.list(pid)
    current=[r for r in runs if r['revision']==p['revision'] and r['spec_hash']==p['spec_hash'] and p['phase']=='approved']
    active=next((r for r in current if r['state'] in ('queued','running','cancelling')),None)
    release=next((r for r in current if r['active_release'] and r['state']=='accepted'),None)
    records=[r for r in workflow.provider.gateway.ledger.records() if r['project']==pid]
    legacy=p['artifact'] or {}
    latest=current[0] if current else None
    if active: stage=active['state']; executor='multifile'
    elif release:stage='accepted';executor='multifile'
    elif latest and latest['state'] in ('ready','blocked','cancelled','prepared'):stage=latest['state'];executor='multifile'
    else:stage=p['phase'];executor='legacy'
    selected={'executor':'multifile','run':release['id'],'manifest':release['result']['archive_sha256']} if release else ({'executor':'legacy','run':legacy.get('attempt_id'),'manifest':legacy.get('manifest_hash')} if p['phase']=='accepted' and legacy.get('accepted') else None)
    return {'selected_release':selected,'lifecycle':{'stage':stage,'executor':executor,'read_model':True},'project_id':pid,'revision':p['revision'],'spec_hash':p['spec_hash'],'legacy_phase':p['phase'],'legacy_artifact':legacy.get('manifest_hash'),'legacy_accepted':bool(legacy.get('accepted')),'current_multifile_run':active,'latest_multifile_run':latest,'current_multifile_release':release,'multifile_runs':len(runs),'budget':{'limit_usd':p['budget_limit'],'legacy_spent_usd':p['spent'],'gateway_settled_usd':sum(r['actual'] or 0 for r in records if r['state']=='settled')/1e6,'gateway_unsettled_usd':sum(r['reserved'] for r in records if r['state']!='settled')/1e6,'conservative_remaining_usd':workflow.remaining(p),'note':'legacy and gateway spending can overlap; no exact combined spend asserted'}}


def archive_release(lifecycle,workflow,pid,rid):
    p=workflow.store.get(pid);store=workflow.store
    # Verify selected accepted release before and inside write transaction.
    with store.tx() as db:
        r=workflow._row(db,pid,rid);workflow._current(db,r)
        release=db.execute('SELECT run,archive_hash FROM p0_release WHERE pid=?',(pid,)).fetchone()
        if r['state']!='accepted' or not release or release['run']!=rid: raise FlowError('REVIEW_REQUIRED','请先选定已总审的交付版本。')
        payload=workflow._archive(r);key=hashlib.sha256(payload).hexdigest()
        if key!=release['archive_hash'] or len(payload)>30_000_000:raise FlowError('INTEGRITY','归档版本校验失败。')
        evidence=json.loads(r['result'])['evidence'];data={'title':p['title'],'spec_hash':r['spec'],'archive_hash':key,'attempt_id':rid,'validation':evidence['acceptance'],'created_at':now(),'kind':'multifile','reuse_permission':'review event rules and third-party licenses before reuse'}
        db.execute('INSERT OR IGNORE INTO experience VALUES (?,?,?,?)',(key,pid,encoded(data),payload))
    return {'manifest_hash':key,**data}


def prepare_handoff(lifecycle,workflow,pid,rid,archive_hash):
    """Same version-bound handoff table for both release types; no platform action."""
    import uuid
    store=workflow.store
    with store.tx() as db:
        r=workflow._row(db,pid,rid);p=workflow._current(db,r)
        release=db.execute('SELECT run,archive_hash FROM p0_release WHERE pid=?',(pid,)).fetchone()
        if r['state']!='accepted' or not release or release['run']!=rid or release['archive_hash']!=archive_hash or hashlib.sha256(workflow._archive(r)).hexdigest()!=archive_hash:raise FlowError('REVIEW_REQUIRED','需要当前选定的同版本总审。')
        spec=json.loads(p['spec']);contest=(spec['proposal'].get('contest') or {}).get('source_url')
        if not contest:raise FlowError('REVIEW_REQUIRED','需要关联赛事。')
        db.execute('INSERT OR IGNORE INTO handoffs VALUES (?,?,?,?,?,?,?)',(uuid.uuid4().hex,pid,archive_hash,contest,'prepared',None,now()))
        return dict(db.execute('SELECT * FROM handoffs WHERE project=? AND manifest=? AND contest=?',(pid,archive_hash,contest)).fetchone())
