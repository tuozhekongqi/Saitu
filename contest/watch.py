"""Durable evidence monitoring with bounded public HTTPS reads, no automatic submission."""
import json,time,uuid
from .store import digest,encoded,FlowError,now
from .sources import normalize_url,fetch_source

class Watch:
    def __init__(self,store,reader=fetch_source):
        self.store=store;self.reader=reader
        with store.tx() as db:
            db.execute('CREATE TABLE IF NOT EXISTS v06_watch(id TEXT PRIMARY KEY,url TEXT UNIQUE NOT NULL,role TEXT NOT NULL,interval_hours INTEGER NOT NULL,next_due REAL NOT NULL,latest TEXT,lease TEXT,expiry REAL)')
            cols={r[1] for r in db.execute('PRAGMA table_info(v06_watch)')}
            if 'last_checked' not in cols:db.execute('ALTER TABLE v06_watch ADD COLUMN last_checked TEXT')
            if 'last_status' not in cols:db.execute('ALTER TABLE v06_watch ADD COLUMN last_status TEXT')
            db.execute('CREATE TABLE IF NOT EXISTS v06_watch_snapshots(id TEXT NOT NULL,hash TEXT NOT NULL,record TEXT NOT NULL,PRIMARY KEY(id,hash))')
            db.execute('CREATE TABLE IF NOT EXISTS v06_notifications(id INTEGER PRIMARY KEY AUTOINCREMENT,watch TEXT NOT NULL,kind TEXT NOT NULL,record TEXT NOT NULL,created TEXT NOT NULL,seen INTEGER NOT NULL DEFAULT 0)')
    def add(self,url,role,hours=24):
        url=normalize_url(url)
        if role not in ('official','past_work','competitor','dataset') or type(hours) is not int or not 1<=hours<=168:raise ValueError('invalid watch')
        key=uuid.uuid4().hex
        with self.store.tx() as db:db.execute('INSERT INTO v06_watch(id,url,role,interval_hours,next_due) VALUES(?,?,?,?,0)',(key,url,role,hours))
        return key
    def poll(self):
        with self.store.tx() as db:
            r=db.execute('SELECT * FROM v06_watch WHERE next_due<=? AND (lease IS NULL OR expiry<=?) ORDER BY next_due LIMIT 1',(time.time(),time.time())).fetchone()
            if not r:return None
            fence=uuid.uuid4().hex;db.execute('UPDATE v06_watch SET lease=?,expiry=? WHERE id=?',(fence,time.time()+120,r['id']))
        try:
            x=self.reader(r['url']);text=x.get('text','')
            if not isinstance(text,str) or not text.strip() or len(text)>50000:raise ValueError('missing or oversized source')
            h=digest(text);record={'url':r['url'],'role':r['role'],'text':text,'title':str(x.get('title',''))[:500],'snapshot_hash':h,'retrieved_at':now(),'authority':'review required'};kind='first_snapshot' if not r['latest'] else 'source_changed' if r['latest']!=h else None
        except Exception as exc:
            h=None;kind='source_unavailable';record={'url':r['url'],'error':type(exc).__name__}
        with self.store.tx() as db:
            row=db.execute('SELECT lease,expiry FROM v06_watch WHERE id=?',(r['id'],)).fetchone()
            if not row or row['lease']!=fence or row['expiry']<=time.time():raise FlowError('LEASE_LOST','Watch lease lost')
            if h:db.execute('INSERT OR IGNORE INTO v06_watch_snapshots VALUES(?,?,?)',(r['id'],h,encoded(record)))
            if kind:db.execute('INSERT INTO v06_notifications(watch,kind,record,created) VALUES(?,?,?,?)',(r['id'],kind,encoded({'url':r['url'],'previous':r['latest'],'current':h,'error':record.get('error')}),now()))
            db.execute('UPDATE v06_watch SET latest=COALESCE(?,latest),next_due=?,last_checked=?,last_status=?,lease=NULL,expiry=NULL WHERE id=?',(h,time.time()+3600*r['interval_hours'],now(),'ok' if h else 'failed',r['id']))
        return {'id':r['id'],'kind':kind,'hash':h}
    def status(self):
        with self.store.read() as db:
            return {'watches':[dict(r) for r in db.execute('SELECT id,url,role,interval_hours,next_due,latest,last_checked,last_status FROM v06_watch')],'notifications':[dict(r,record=json.loads(r['record'])) for r in db.execute('SELECT * FROM v06_notifications ORDER BY id DESC LIMIT 100')]}
    def mark_seen(self,key):
        with self.store.tx() as db:db.execute('UPDATE v06_notifications SET seen=1 WHERE id=?',(key,))
    def snapshot(self,key,h):
        with self.store.read() as db:
            r=db.execute('SELECT record FROM v06_watch_snapshots WHERE id=? AND hash=?',(key,h)).fetchone()
            if not r:raise FlowError('NOT_FOUND','Snapshot missing',404)
            return json.loads(r[0])

    def compare(self,key,before,after):
        """Bounded text diff between actual monitored snapshots, not a rule decision."""
        import difflib
        a=self.snapshot(key,before);b=self.snapshot(key,after)
        changes=list(difflib.unified_diff(a['text'].splitlines(),b['text'].splitlines(),fromfile=before,tofile=after,lineterm='',n=2))
        return {'id':key,'url':b['url'],'role':b['role'],'before':before,'after':after,'before_retrieved_at':a['retrieved_at'],'after_retrieved_at':b['retrieved_at'],'diff':changes[:300],'truncated':len(changes)>300,'status':'source text comparison; rule authority and impact require review'}

    def research_packet(self,keys):
        """Export selected evidence to the existing strategic comparison schema."""
        if not isinstance(keys,list) or not 1<=len(keys)<=12 or any(not isinstance(k,str) for k in keys) or len(set(keys))!=len(keys):raise ValueError('1–12 distinct watch IDs required')
        sources=[]
        with self.store.read() as db:
            db.execute('BEGIN')
            for key in keys:
                r=db.execute('SELECT * FROM v06_watch WHERE id=?',(key,)).fetchone()
                if not r:raise FlowError('NOT_FOUND','Watch missing',404)
                rec=db.execute('SELECT record FROM v06_watch_snapshots WHERE id=? AND hash=?',(key,r['latest'])).fetchone()
                if not rec:
                    sources.append({'url':r['url'],'role':r['role'],'status':'no successful snapshot'});continue
                d=json.loads(rec[0]);status={'failed':'snapshot retrieved; latest check failed','ok':'snapshot retrieved; authority not confirmed'}.get(r['last_status'],'snapshot retrieved; latest check status unknown')
                sources.append(dict(d,status=status,last_checked=r['last_checked']))
        return {'sources':sources,'basis_hash':digest(sources),'status':'selected monitored evidence; review before scoring'}
