"""Dedicated worker credentials and one-shot dispatch of budget-reserved external jobs.
Transport stays loopback; remote operators must use an authenticated private tunnel.
Never automatically replay a possibly paid job or assert billing from worker output.
"""
import hashlib
import hmac
import json
import re
import secrets
import time
from .external_agent import validate_job
from .store import FlowError, encoded
from .incremental import sha
from .isolated import safe_name

class Dispatch:
    def __init__(self,store,ledger):
        self.store=store; self.ledger=ledger
        with store.tx() as db:
            db.execute('CREATE TABLE IF NOT EXISTS v06_workers(id TEXT PRIMARY KEY,secret_hash TEXT NOT NULL,engine TEXT NOT NULL,revoked INTEGER NOT NULL DEFAULT 0)')
            db.execute('CREATE TABLE IF NOT EXISTS v06_dispatch(id TEXT PRIMARY KEY,job TEXT NOT NULL,state TEXT NOT NULL,worker TEXT,fence TEXT,expiry REAL,candidate TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS v07_dispatch_resolution(id TEXT PRIMARY KEY,evidence TEXT NOT NULL,recorded TEXT NOT NULL)')
    def register(self,worker,engine):
        if not isinstance(worker,str) or not re.fullmatch('[a-zA-Z0-9_-]{1,64}',worker) or engine not in ('codex','claude'):raise ValueError('invalid worker')
        token=secrets.token_urlsafe(32)
        with self.store.tx() as db:db.execute('INSERT INTO v06_workers(id,secret_hash,engine) VALUES(?,?,?)',(worker,hashlib.sha256(token.encode()).hexdigest(),engine))
        return {'worker':worker,'token':token,'engine':engine}
    def revoke(self,worker):
        with self.store.tx() as db:
            db.execute('UPDATE v06_workers SET revoked=1 WHERE id=?',(worker,))
            db.execute("UPDATE v06_dispatch SET state='uncertain' WHERE worker=? AND state='running'",(worker,))
    def _auth(self,db,worker,token):
        row=db.execute('SELECT * FROM v06_workers WHERE id=?',(worker,)).fetchone()
        if not row or row['revoked'] or not isinstance(token,str) or not hmac.compare_digest(row['secret_hash'],hashlib.sha256(token.encode()).hexdigest()):raise FlowError('WORKER_AUTH','Worker authentication failed',403)
        return row
    def _current(self,db,job):
        p=self.store._project(db,job['project_id'])
        if p['revision']!=job['revision'] or p['spec_hash']!=job['spec_hash'] or p['approved_hash']!=job['spec_hash'] or p['phase']!='approved':raise FlowError('SPEC_CHANGED','Job approval changed')
        records=[r for r in self.ledger.records() if r['id']==job['id'] and r['project']==job['project_id'] and r.get('external_engine')==job['engine']]
        if len(records)!=1 or records[0]['state']!='reserved' or records[0]['reserved']!=job['cap_micro_usd']:raise FlowError('RESERVATION','Live external reservation required')
    def enqueue(self,key):
        if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{32}',key):raise ValueError('invalid job ID')
        job=json.loads((self.store.root/'external-jobs'/(key+'.json')).read_text(encoding='utf-8'));validate_job(job)
        if job['id']!=key:raise ValueError('job mismatch')
        with self.store.tx() as db:
            self._current(db,job);db.execute("INSERT INTO v06_dispatch(id,job,state) VALUES(?,?,'queued')",(key,encoded(job)))
    def claim(self,worker,token,lease=120):
        if type(lease) is not int or not 30<=lease<=1800:raise ValueError('invalid lease')
        with self.store.tx() as db:
            w=self._auth(db,worker,token);db.execute("UPDATE v06_dispatch SET state='uncertain' WHERE state='running' AND expiry<=?",(time.time(),))
            if db.execute("SELECT 1 FROM v06_dispatch WHERE worker=? AND state IN ('running','uncertain')",(worker,)).fetchone():raise FlowError('WORKER_BUSY','Worker already has an active or uncertain job')
            for r in db.execute("SELECT * FROM v06_dispatch WHERE state='queued' ORDER BY rowid").fetchall():
                job=json.loads(r['job'])
                if job['engine']!=w['engine']:continue
                try:self._current(db,job)
                except FlowError:
                    db.execute("UPDATE v06_dispatch SET state='blocked' WHERE id=?",(r['id'],));continue
                fence=secrets.token_hex(32);db.execute("UPDATE v06_dispatch SET state='running',worker=?,fence=?,expiry=? WHERE id=?",(worker,fence,time.time()+lease,r['id']))
                return {'job':job,'fence':fence,'lease':lease}
        return None
    def _owned(self,db,worker,token,key,fence):
        self._auth(db,worker,token);r=db.execute('SELECT * FROM v06_dispatch WHERE id=?',(key,)).fetchone()
        if not r or r['worker']!=worker or r['fence']!=fence or r['state']!='running' or r['expiry']<=time.time():raise FlowError('LEASE_LOST','Worker lease lost')
        job=json.loads(r['job']);self._current(db,job);return job
    def heartbeat(self,worker,token,key,fence):
        with self.store.tx() as db:self._owned(db,worker,token,key,fence);db.execute('UPDATE v06_dispatch SET expiry=? WHERE id=?',(time.time()+120,key))
    def finish(self,worker,token,key,fence,candidate):
        with self.store.tx() as db:
            job=self._owned(db,worker,token,key,fence)
            if candidate is None:
                db.execute("UPDATE v06_dispatch SET state='uncertain' WHERE id=?",(key,));return
            if not isinstance(candidate,dict) or candidate.get('job')!=key or candidate.get('basis')!=job['basis']:raise ValueError('candidate binding mismatch')
            files=candidate.get('files'); hashes=candidate.get('manifest')
            if not isinstance(files,dict) or not 1<=len(files)<=100 or any(not isinstance(v,str) or len(v.encode())>500000 for v in files.values()) or len(encoded(files).encode())>3000000:raise ValueError('invalid files')
            from .incremental import apply_edits
            # Reuse complete path/size validation; normalize only if already canonical.
            checked=apply_edits({}, {'edits':[{'path':name,'op':'write','before_sha256':None,'text':text} for name,text in files.items()]})
            if checked!=files:raise ValueError('noncanonical files')
            # Check directory spellings too (Windows case-insensitive conflicts).
            prefixes={}
            for name in files:
                p=safe_name(name)
                for prefix in (p,*p.parents):
                    keyfold=str(prefix).casefold()
                    if keyfold in prefixes and prefixes[keyfold]!=str(prefix):raise ValueError('path collision')
                    prefixes[keyfold]=str(prefix)
            if {k:sha(v) for k,v in files.items()}!=hashes:raise ValueError('candidate integrity mismatch')
            db.execute("UPDATE v06_dispatch SET state='candidate_unverified',candidate=?,fence=NULL WHERE id=?",(encoded({k:candidate[k] for k in ('job','basis','files','manifest')}),key))
    def stop_queued(self,key):
        with self.store.tx() as db:
            if db.execute("UPDATE v06_dispatch SET state='blocked' WHERE id=? AND state='queued'",(key,)).rowcount!=1:raise FlowError('STATE','Only an unclaimed queued job can be stopped')
    def expire(self):
        with self.store.tx() as db:
            return db.execute("UPDATE v06_dispatch SET state='uncertain' WHERE state='running' AND expiry<=?",(time.time(),)).rowcount
    def reconcile(self,key,evidence,*,confirm_stopped=False):
        """Operator-only resolution of uncertain jobs after verifying process and billing.
        It never requeues the job; a worker may take a different authorized job.
        """
        from .store import now
        if confirm_stopped is not True or not isinstance(evidence,str) or not 1<=len(evidence.strip())<=2000:
            raise ValueError('process stopped confirmation and evidence required')
        with self.store.tx() as db:
            r=db.execute('SELECT * FROM v06_dispatch WHERE id=?',(key,)).fetchone()
            if not r or r['state'] not in ('uncertain','blocked','reconciled'):
                raise FlowError('STATE','Only uncertain or blocked jobs may be reconciled')
            if r['state']=='reconciled':
                return {'id':key,'state':'reconciled'}
            records=[x for x in self.ledger.records() if x['id']==key]
            if len(records)!=1 or records[0]['state']!='settled' or not records[0].get('external_evidence'):
                raise FlowError('RESERVATION','Settle verified supplier billing first')
            db.execute("UPDATE v06_dispatch SET state='reconciled',fence=NULL,expiry=NULL WHERE id=?",(key,))
            db.execute('INSERT INTO v07_dispatch_resolution VALUES(?,?,?)',(key,evidence.strip(),now()))
        return {'id':key,'state':'reconciled'}
    def list(self):
        self.expire()
        with self.store.read() as db:return [dict(r) for r in db.execute('SELECT id,state,worker,expiry FROM v06_dispatch ORDER BY rowid DESC')]
    def candidate(self,key):
        with self.store.read() as db:
            r=db.execute('SELECT candidate FROM v06_dispatch WHERE id=? AND state=\'candidate_unverified\'',(key,)).fetchone()
            if not r:raise FlowError('NOT_FOUND','Candidate unavailable',404)
            return json.loads(r[0])
