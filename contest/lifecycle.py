"""Durable verified-version archive, manual submission handoff and follow-up queue."""
from pathlib import Path
import json
import hashlib
import os
import sqlite3
import time
import uuid
from .store import FlowError, encoded, now

class Lifecycle:
    def __init__(self, store):
        self.store=store
        with store.tx() as db:
            db.execute('CREATE TABLE IF NOT EXISTS experience (manifest TEXT PRIMARY KEY, project TEXT NOT NULL, data TEXT NOT NULL, archive BLOB NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS handoffs (id TEXT PRIMARY KEY, project TEXT NOT NULL, manifest TEXT NOT NULL, contest TEXT NOT NULL, state TEXT NOT NULL, evidence TEXT, created TEXT NOT NULL, UNIQUE(project,manifest,contest))')
            db.execute('CREATE TABLE IF NOT EXISTS followups (id TEXT PRIMARY KEY, handoff TEXT NOT NULL, note TEXT NOT NULL, due REAL NOT NULL, state TEXT NOT NULL, owner TEXT, expiry REAL, result TEXT)')

    def archive(self, engine, pid):
        p, base, _=engine.verified_artifact(pid)
        a=p['artifact']; key=a['manifest_hash']
        if not a.get('accepted'):
            raise FlowError('REVIEW_REQUIRED','请先完成交付总审。')
        if (base/'delivery.zip').stat().st_size>30_000_000:
            raise FlowError('ASSET_LIMIT','归档包超出 30 MB 限制。')
        payload=(base/'delivery.zip').read_bytes()
        if hashlib.sha256(payload).hexdigest()!=a['archive_hash']:
            raise FlowError('ARTIFACT_CHANGED','归档版本已变化。')
        summary={'title':p['title'],'spec_hash':p['spec_hash'],'archive_hash':a['archive_hash'], 'attempt_id':a['attempt_id'], 'validation':a['validation'], 'cost_usd':p['spent'],'created_at':now(), 'reuse_permission':'review event rules and third-party licenses before reuse'}
        with self.store.tx() as db:
            row=db.execute('SELECT accepted_hash,spec_hash FROM projects WHERE id=?',(pid,)).fetchone()
            if not row or row['accepted_hash']!=key or row['spec_hash']!=p['spec_hash']:
                raise FlowError('REVIEW_REQUIRED','项目审批已变化。')
            db.execute('INSERT OR IGNORE INTO experience VALUES (?,?,?,?)',(key,pid,encoded(summary),payload))
        return {'manifest_hash':key,**summary}

    def assets(self):
        with self.store.read() as db:
            return [{'manifest_hash':r['manifest'],'project_id':r['project'],**json.loads(r['data'])} for r in db.execute('SELECT manifest,project,data FROM experience ORDER BY rowid DESC')]

    def read_asset(self, manifest):
        with self.store.read() as db:
            row=db.execute('SELECT data,archive FROM experience WHERE manifest=?',(manifest,)).fetchone()
        if not row:
            raise FlowError('NOT_FOUND','归档不存在。',404)
        payload=row['archive']
        if hashlib.sha256(payload).hexdigest()!=json.loads(row['data'])['archive_hash']:
            raise FlowError('ARTIFACT_CHANGED','归档校验失败。')
        return payload

    def prepare(self, engine, pid, manifest):
        p,_,_=engine.verified_artifact(pid); a=p['artifact']
        contest=(p['proposal'].get('contest') or {}).get('source_url')
        if not a.get('accepted') or a['manifest_hash']!=manifest or not contest:
            raise FlowError('REVIEW_REQUIRED','需要同版本总审和关联赛事。')
        with self.store.tx() as db:
            row=db.execute('SELECT accepted_hash,spec_hash FROM projects WHERE id=?',(pid,)).fetchone()
            if not row or row['accepted_hash']!=manifest or row['spec_hash']!=p['spec_hash']:
                raise FlowError('REVIEW_REQUIRED','项目审批已变化。')
            db.execute('INSERT OR IGNORE INTO handoffs VALUES (?,?,?,?,?,?,?)',(uuid.uuid4().hex,pid,manifest,contest,'prepared',None,now()))
            return dict(db.execute('SELECT * FROM handoffs WHERE project=? AND manifest=? AND contest=?',(pid,manifest,contest)).fetchone())

    def handoffs(self):
        with self.store.read() as db:
            return [dict(r) for r in db.execute('SELECT * FROM handoffs ORDER BY created DESC')]

    def mark_manual(self, hid, state, evidence):
        # User-entered evidence is explicitly NOT an independently verified platform receipt.
        if state not in ('attempt_unknown','receipt_reported') or not isinstance(evidence,str) or not 1<=len(evidence.strip())<=4000:
            raise FlowError('INPUT','请输入状态与实际回执/失败说明。',400)
        with self.store.tx() as db:
            count=db.execute("UPDATE handoffs SET state=?, evidence=? WHERE id=? AND state IN ('prepared','attempt_unknown')",(state,evidence,hid)).rowcount
            if count!=1: raise FlowError('STATE','交接记录不存在或已锁定。')
            return dict(db.execute('SELECT * FROM handoffs WHERE id=?',(hid,)).fetchone())

    def schedule(self,hid,note,due):
        if not isinstance(note,str) or not 1<=len(note.strip())<=1000 or type(due) not in (float,int) or not 0<due<253402300799:
            raise FlowError('INPUT','无效跟进内容或时间。',400)
        with self.store.tx() as db:
            if not db.execute('SELECT 1 FROM handoffs WHERE id=?',(hid,)).fetchone(): raise FlowError('STATE','交接记录不存在。')
            key=uuid.uuid4().hex
            db.execute('INSERT INTO followups VALUES (?,?,?,?,?,?,?,?)',(key,hid,note,due,'pending',None,None,None))
            return key

    def followups(self):
        with self.store.read() as db:
            return [dict(r) for r in db.execute('SELECT * FROM followups ORDER BY due')]

    def claim(self,owner,lease=60):
        if not isinstance(owner,str) or not owner or type(lease) is not int or not 1<=lease<=3600: raise ValueError('invalid lease')
        ts=time.time()
        with self.store.tx() as db:
            row=db.execute("SELECT id FROM followups WHERE due<=? AND (state='pending' OR (state='leased' AND expiry<=?)) ORDER BY due,id LIMIT 1",(ts,ts)).fetchone()
            if not row:return None
            fence=owner+':'+uuid.uuid4().hex
            db.execute("UPDATE followups SET state='leased',owner=?,expiry=? WHERE id=?",(fence,ts+lease,row['id']))
            return dict(db.execute('SELECT * FROM followups WHERE id=?',(row['id'],)).fetchone())

    def finish(self,key,fence,result):
        if not isinstance(result,str) or not 1<=len(result)<=4000: raise ValueError('invalid result')
        with self.store.tx() as db:
            if db.execute("UPDATE followups SET state='done',result=? WHERE id=? AND owner=? AND state='leased' AND expiry>?",(result,key,fence,time.time())).rowcount!=1:
                raise FlowError('LEASE_LOST','跟进租约已失效。')
