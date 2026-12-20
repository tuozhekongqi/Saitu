"""Persistent multi-file workflow integrated with the approved workbench project.
Paid side effects are never automatically replayed after a lost lease.
"""
import hashlib
import io
import json
import re
import threading
import time
import uuid
import zipfile
from pathlib import Path
from .store import FlowError, digest, encoded, now
from .isolated import DockerRunner, validate_cases, IsolationError, workspace_files, file_hashes
from .multifile import develop, diagnosis
from .repair import select_base
from .iteration import public_links, summarize, retained, prior_repairs
from .p0_review import review
from .p0_router import RoutedProvider, require_benchmark_model

ACTIVE=('queued','running','cancelling')
STEPS=('preflight','develop_and_verify','package','review')


def block_legacy(db,pid):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='p0_runs'").fetchone() and db.execute("SELECT 1 FROM p0_runs WHERE pid=? AND state IN ('queued','running','cancelling')",(pid,)).fetchone():
        raise FlowError('BUSY','多文件研发任务正在运行，请先结束该任务。')


def contract(data):
    try:
        c={k:data[k] for k in ('image','argv','cases')}
        c['protocol']=data.get('protocol','json')
        if c['protocol'] not in ('json','http','sql'): raise ValueError('invalid protocol')
        c['holdout_cases']=data.get('holdout_cases',[]); c['attempts']=data.get('attempts',2); c['difficulty']=data.get('difficulty','complex'); c['strategy']=data.get('strategy','snapshot'); c['task_type']=data.get('task_type','general')
        if c['strategy'] not in ('snapshot','direct','incremental','workspace','external','collaborative') or c['task_type'] not in ('general','algorithm','frontend','backend','fullstack','agent','repair'): raise ValueError()
        if type(c['attempts']) is not int or not 1<=c['attempts']<=3 or c['difficulty'] not in ('simple','complex'): raise ValueError()
        DockerRunner(c['image']); validate_cases(c['cases'])
        if 'starter' in data:
            from .isolated import validate_workspace
            if c['strategy'] != 'workspace' or c['task_type'] != 'repair':
                raise ValueError('starter requires a workspace repair contract')
            validate_workspace(data['starter'])
            c['starter'] = data['starter']
        if c['strategy']=='collaborative':
            from .collaboration import scopes
            c['scopes']=scopes(data['scopes'])
            if not c['holdout_cases']: raise ValueError('collaboration requires holdout')
        if c['strategy']=='external':
            candidate=data['candidate']
            if not isinstance(candidate,dict) or not re.fullmatch('[a-f0-9]{32}',str(candidate.get('job',''))) or not isinstance(candidate.get('files'),dict) or not isinstance(candidate.get('manifest'),dict): raise ValueError('invalid external candidate')
            c['candidate']={k:candidate[k] for k in ('job','basis','files','manifest')}
            if c['attempts']!=1: raise ValueError('external candidate must be evaluated once')
        if c['holdout_cases']:
            validate_cases(c['holdout_cases'])
        elif c['holdout_cases'] != []: raise ValueError('invalid holdout')
        argv=c['argv']
        if not isinstance(argv,list) or not argv or len(argv)>32 or any(not isinstance(x,str) or not x or '\x00' in x or len(x)>4096 for x in argv): raise ValueError()
        from .protocol_eval import evaluation_command, validate_inputs
        evaluation_command(c['protocol'], argv)
        if c['protocol'] != 'json':
            validate_inputs(c['protocol'], c['cases'] + c['holdout_cases'])
        if c['holdout_cases']:
            from .http_session import canonical_steps
            def identity(case):
                steps = case['input']
                return digest(canonical_steps(steps) if c['protocol']=='http' else steps)
            if set(map(identity,c['cases'])) & set(map(identity,c['holdout_cases'])):
                raise ValueError('holdout overlaps repair set')
        # API/CLI contract size bound; hidden answers are kept in the operator DB only.
        if len(encoded(c).encode())>1_000_000: raise ValueError()
        return c
    except (TypeError,KeyError,ValueError,IsolationError) as exc:
        raise FlowError('CONTRACT','研发合同无效：需要固定镜像、入口、独立测试及 1–3 次尝试。',400) from exc


class P0Workflow:
    def __init__(self,store,provider):
        self.store=store;self.provider=provider;self.stop=threading.Event();self.thread=None
        with store.tx() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS p0_runs(id TEXT PRIMARY KEY,pid TEXT NOT NULL,revision INTEGER NOT NULL,spec TEXT NOT NULL,contract TEXT NOT NULL,basis TEXT NOT NULL,state TEXT NOT NULL,stage TEXT NOT NULL,owner TEXT,expiry REAL,result TEXT,error TEXT,created TEXT NOT NULL,accepted TEXT)''')
            db.execute('''CREATE UNIQUE INDEX IF NOT EXISTS p0_one_active ON p0_runs(pid) WHERE state IN ('queued','running','cancelling')''')
            db.execute('''CREATE TABLE IF NOT EXISTS p0_events(id INTEGER PRIMARY KEY AUTOINCREMENT,run TEXT NOT NULL,kind TEXT NOT NULL,data TEXT NOT NULL,created TEXT NOT NULL)''')
            db.execute('CREATE TABLE IF NOT EXISTS p0_release(pid TEXT PRIMARY KEY,run TEXT NOT NULL,archive_hash TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS v05_observations(run TEXT NOT NULL, attempt INTEGER NOT NULL, base TEXT NOT NULL, model TEXT NOT NULL, task_type TEXT NOT NULL, passed INTEGER NOT NULL, PRIMARY KEY(run,attempt))')
            db.execute('''CREATE TABLE IF NOT EXISTS p0_observations(run TEXT NOT NULL,attempt INTEGER NOT NULL,base TEXT NOT NULL,model TEXT NOT NULL,passed INTEGER NOT NULL,PRIMARY KEY(run,attempt))''')
            db.execute('CREATE TABLE IF NOT EXISTS p0_checkpoints(run TEXT NOT NULL, attempt INTEGER NOT NULL, record TEXT NOT NULL, PRIMARY KEY(run,attempt))')
            db.execute('CREATE TABLE IF NOT EXISTS p0_generated(run TEXT NOT NULL, attempt INTEGER NOT NULL, record TEXT NOT NULL, PRIMARY KEY(run,attempt))')
            db.execute('CREATE TABLE IF NOT EXISTS p0_recovery(run TEXT PRIMARY KEY, attempt INTEGER NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS p0_stages(run TEXT PRIMARY KEY, record TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS p0_pauses(run TEXT PRIMARY KEY)')
            db.execute('CREATE TABLE IF NOT EXISTS p0_contract_drafts(id TEXT PRIMARY KEY,pid TEXT NOT NULL,revision INTEGER NOT NULL,record TEXT NOT NULL,created TEXT NOT NULL)')

    def _event(self,db,rid,kind,data): db.execute('INSERT INTO p0_events(run,kind,data,created) VALUES(?,?,?,?)',(rid,kind,encoded(data),now()))
    def _row(self,db,pid,rid):
        row=db.execute('SELECT * FROM p0_runs WHERE pid=? AND id=?',(pid,rid)).fetchone()
        if not row: raise FlowError('NOT_FOUND','研发版本不存在。',404)
        return row
    def _current(self,db,r):
        p=self.store._project(db,r['pid'])
        if p['spec_hash']!=r['spec'] or p['approved_hash']!=r['spec'] or p['revision']!=r['revision'] or p['phase']!='approved':
            raise FlowError('SPEC_CHANGED','项目或审批已变化，请重新立项。')
        return p
    def _external_check(self,p,c):
        if c.get('strategy')!='external': return
        from .external_agent import validate_job
        from .incremental import sha
        from .isolated import safe_name
        candidate=c['candidate']; key=candidate['job']
        try:
            job=json.loads((self.store.root/'external-jobs'/(key+'.json')).read_text(encoding='utf-8')); validate_job(job)
            for name in candidate['files']: safe_name(name)
        except (OSError,ValueError,IsolationError) as exc:
            raise FlowError('EXTERNAL_BINDING','外部任务记录或文件路径无效。') from exc
        if job['id']!=key or job['project_id']!=p['id'] or job['revision']!=p['revision'] or job['spec_hash']!=p['spec_hash'] or job['basis']!=candidate['basis']:
            raise FlowError('EXTERNAL_BINDING','外部作品与项目审批不一致。')
        records=[x for x in self.provider.gateway.ledger.records() if x['id']==key and x['project']==p['id'] and x.get('external_engine')==job['engine']]
        if len(records)!=1 or records[0]['state']!='settled' or not records[0].get('external_evidence') or records[0]['actual']>records[0]['reserved']:
            raise FlowError('EXTERNAL_BILLING','请先核对外部费用；超预算需重新处理。')
        if any(not isinstance(v,str) for v in candidate['files'].values()) or {k:sha(v) for k,v in candidate['files'].items()}!=candidate['manifest']:
            raise FlowError('EXTERNAL_INTEGRITY','候选源码哈希不匹配。')
        with self.store.read() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='v06_dispatch'").fetchone():
                row=db.execute('SELECT state,candidate FROM v06_dispatch WHERE id=?',(key,)).fetchone()
                if row and (row['state']!='candidate_unverified' or not row['candidate'] or json.loads(row['candidate'])!=candidate):
                    raise FlowError('EXTERNAL_INTEGRITY','导入源码与派工节点回传记录不一致。')
    def prepare(self,pid,revision,data,*,draft_id=None):
        c=contract(data); rid=uuid.uuid4().hex
        self._external_check(self.store.get(pid),c)
        with self.store.tx() as db:
            p=self.store._project(db,pid,revision)
            if p['phase']!='approved' or p['approved_hash']!=p['spec_hash']: raise FlowError('PHASE','请先批准项目方案。')
            if draft_id is not None:
                saved = db.execute('SELECT record FROM p0_contract_drafts WHERE id=? AND pid=? AND revision=?',
                                   (draft_id, pid, revision)).fetchone() if isinstance(draft_id, str) else None
                draft = json.loads(saved[0]) if saved else {}
                if (draft.get('spec_hash') != p['spec_hash'] or draft.get('contract') != c
                        or digest(draft) != draft_id or draft['analysis']['open_questions']):
                    raise FlowError('DRAFT_CHANGED', '草案已变化或仍有关键问题，请核对需求和样本。')
                c['draft_id'] = draft_id
                c['public_links'] = public_links(json.loads(p['spec'])['proposal'], draft['analysis'], c['cases'])
                if draft['analysis'].get('api'):
                    c['api'] = draft['analysis']['api']
            block_legacy(db,pid)
            if db.execute("SELECT 1 FROM jobs WHERE project_id=? AND status IN ('queued','running')",(pid,)).fetchone(): raise FlowError('BUSY','旧版研发正在执行。')
            basis=digest({'contract':c,'spec':p['spec_hash'],'revision':revision})
            db.execute('INSERT INTO p0_runs(id,pid,revision,spec,contract,basis,state,stage,created) VALUES(?,?,?,?,?,?,?,?,?)',(rid,pid,revision,p['spec_hash'],encoded(c),basis,'prepared','preflight',now()))
            self._event(db,rid,'prepared',{'basis':basis})
        return self.get(pid,rid)
    def _start_locked(self,db,pid,rid,basis,*,managed=False):
        r=self._row(db,pid,rid);p=self._current(db,r)
        if r['basis']!=basis: raise FlowError('APPROVAL_MISMATCH','合同版本不一致。')
        if r['state'] in ACTIVE: return
        if r['state']!='prepared': raise FlowError('PHASE','该合同已经执行或结束，请新建合同。')
        self.store.check_rules(db, p)
        linked=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='v07_plan_runs'").fetchone() and db.execute('SELECT 1 FROM v07_plan_runs WHERE run=?',(rid,)).fetchone()
        if linked and not managed: raise FlowError('PLAN_MANAGED','此合同由任务计划调度，请等待前置任务。')
        from .external_agent import block_pending
        block_pending(self.store)
        block_legacy(db,pid)
        if db.execute("SELECT 1 FROM jobs WHERE project_id=? AND status IN ('queued','running')",(pid,)).fetchone(): raise FlowError('BUSY','旧版研发正在执行。')
        if db.execute("SELECT 1 FROM expenses WHERE project_id=? AND status!='settled'",(pid,)).fetchone(): raise FlowError('COST_UNKNOWN','旧版费用尚未对账。')
        db.execute("UPDATE p0_runs SET state='queued' WHERE id=?",(rid,));self._event(db,rid,'queued',{'managed':managed})

    def start(self,pid,rid,basis):
        with self.store.tx() as db:
            self._start_locked(db,pid,rid,basis)
        return self.get(pid,rid)

    def iterate(self, pid, rid, basis, *, allow_model=False):
        """Start one successor from verified public evidence, retaining the entire contract."""
        if allow_model is not True:
            raise FlowError('CONFIRM_REQUIRED', '继续研发需要确认使用剩余预算。')
        with self.store.tx() as db:
            r = self._row(db, pid, rid)
            self._current(db, r)
            if r['basis'] != basis:
                raise FlowError('APPROVAL_MISMATCH', '合同版本不一致。')
            c = json.loads(r['contract'])
            result = json.loads(r['result'] or '{}')
            if (r['state'] != 'blocked' or c.get('strategy') != 'workspace' or
                    'holdout' in result or not result.get('attempts') or
                    type(result.get('best_attempt')) is not int):
                raise FlowError('PHASE', '仅可继续公开验收未通过且保留了源码的工作空间任务。')
            if (db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='v07_plan_runs'").fetchone()
                    and db.execute('SELECT 1 FROM v07_plan_runs WHERE run=?', (rid,)).fetchone()):
                raise FlowError('PLAN_MANAGED', '此合同由任务计划调度。')
            prior = db.execute("SELECT data FROM p0_events WHERE run=? AND kind='continued'", (rid,)).fetchone()
            if prior:
                child = json.loads(prior[0])['child']
            else:
                attempt, manifest = retained(result['attempts'])
                if attempt != result['best_attempt']:
                    raise FlowError('CHECKPOINT_CHANGED', '历史验收记录与保留版本不一致。')
                folder = 'original' if attempt == 0 else f'attempt-{attempt}'
                try:
                    files = workspace_files(self._root(r) / folder)
                    if file_hashes(files) != manifest:
                        raise ValueError('manifest')
                    starter = {name: data.decode('utf-8') for name, data in files.items()}
                except (IsolationError, OSError, ValueError) as exc:
                    raise FlowError('CHECKPOINT_CHANGED', '保留版本的源码缺失或已变化。') from exc
                c.update(task_type='repair', starter=starter, continued_from={'run':rid, 'attempt':attempt})
                c['prior_repairs'] = prior_repairs(result['attempts'], c.get('prior_repairs', []))
                contract(c)
                child = uuid.uuid4().hex
                key = digest({'contract':c, 'spec':r['spec'], 'revision':r['revision']})
                db.execute("""INSERT INTO p0_runs(id,pid,revision,spec,contract,basis,state,stage,created)
                              VALUES(?,?,?,?,?,?,'prepared','preflight',?)""",
                           (child, pid, r['revision'], r['spec'], encoded(c), key, now()))
                self._event(db, child, 'prepared', {'basis':key, **c['continued_from']})
                self._start_locked(db, pid, child, key)
                self._event(db, rid, 'continued', {'child':child, 'attempt':attempt})
        return self.get(pid, child)

    def recover(self, pid, rid, basis, *, allow_model=False):
        """Prefer an intact candidate. Resume partial generation only under its original contract."""
        self._expire(pid)
        with self.store.tx() as db:
            r = self._row(db, pid, rid)
            self._current(db, r)
            if r['basis'] != basis:
                raise FlowError('APPROVAL_MISMATCH', '合同版本不一致。')
            requested = db.execute('SELECT 1 FROM p0_recovery WHERE run=?', (rid,)).fetchone()
            if r['state'] in ACTIVE and requested:
                return self._public(r)
            if r['state'] != 'blocked' or r['result'] or requested:
                raise FlowError('PHASE', '当前没有可恢复的中断检查点。')
            if any(x['project'] == pid and x['state'] != 'settled' for x in self.provider.gateway.ledger.records()):
                raise FlowError('COST_UNKNOWN', '存在未结算费用，请先对账。')
            if db.execute("SELECT 1 FROM jobs WHERE project_id=? AND status IN ('queued','running')", (pid,)).fetchone():
                raise FlowError('BUSY', '旧版研发正在执行。')
            block_legacy(db,pid)
            checkpoints = db.execute('SELECT attempt,record FROM p0_checkpoints WHERE run=? ORDER BY attempt DESC', (rid,))
            checkpoint = next((x for x in checkpoints if json.loads(x['record'])['acceptance']['passed']), None)
            if checkpoint is None:
                checkpoint = db.execute('''SELECT g.attempt FROM p0_generated g WHERE g.run=?
                    AND NOT EXISTS (SELECT 1 FROM p0_checkpoints c WHERE c.run=g.run AND c.attempt=g.attempt)
                    ORDER BY g.attempt DESC LIMIT 1''', (rid,)).fetchone()
            if checkpoint is None:
                partial = db.execute('SELECT record FROM p0_stages WHERE run=?', (rid,)).fetchone()
                last = db.execute('SELECT MAX(attempt) FROM p0_checkpoints WHERE run=?',(rid,)).fetchone()[0]
                contract_data = json.loads(r['contract'])
                if (last and last < contract_data['attempts'] and contract_data['strategy']=='workspace'):
                    checkpoint = {'attempt':-1}
                elif not partial or db.execute('SELECT 1 FROM p0_generated WHERE run=?',(rid,)).fetchone():
                    raise FlowError('CHECKPOINT', '没有可用的候选或分阶段检查点。')
                else:
                    checkpoint = {'attempt':0}
            if checkpoint['attempt'] <= 0 and allow_model is not True:
                raise FlowError('MODEL_CONFIRMATION', '继续生成将使用剩余预算，请明确选择继续生成。')
            db.execute('DELETE FROM p0_pauses WHERE run=?',(rid,))
            db.execute('INSERT INTO p0_recovery VALUES (?,?)', (rid, checkpoint['attempt']))
            db.execute("UPDATE p0_runs SET state='queued',error=NULL WHERE id=?", (rid,))
            self._event(db, rid, 'recovery_queued', {'attempt':checkpoint['attempt'],'model_calls':checkpoint['attempt']<=0})
        return self.get(pid,rid)
    @staticmethod
    def _public(r):
        c=json.loads(r['contract']); result=json.loads(r['result']) if r['result'] else None
        return {'id':r['id'],'project_id':r['pid'],'revision':r['revision'],'spec_hash':r['spec'],'basis':r['basis'],'state':r['state'],'stage':r['stage'],'created':r['created'],'accepted':r['accepted'],'error':r['error'],'contract_summary':{'continued_from':c.get('continued_from'),'image':c['image'],'argv':c['argv'],'protocol':c.get('protocol','json'),'attempts':c['attempts'],'difficulty':c['difficulty'],'strategy':c.get('strategy','snapshot'),'task_type':c.get('task_type','general'),'scopes':c.get('scopes',[]),'case_count':len(c['cases']),'holdout_count':len(c.get('holdout_cases',[]))},'result':result,'tasks':[{'id':s,'depends_on':[STEPS[i-1]] if i else [],'state':'done' if STEPS.index(r['stage'])>i or (s=='review' and r['state']=='accepted') else (('failed' if r['state']=='blocked' else 'cancelled' if r['state']=='cancelled' else 'waiting' if r['state'] in ('ready','prepared','queued') else 'active') if s==r['stage'] else 'pending')} for i,s in enumerate(STEPS)]}
    def get(self,pid,rid):
        self._expire(pid)
        with self.store.read() as db:
            r=self._row(db,pid,rid);out=self._public(r)
            out['plan_managed']=bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='v07_plan_runs'").fetchone() and db.execute('SELECT 1 FROM v07_plan_runs WHERE run=?',(rid,)).fetchone())
            p=self.store._project(db,pid)
            out['active_release']=bool(p['phase']=='approved' and p['revision']==r['revision'] and p['spec_hash']==r['spec'] and p['approved_hash']==r['spec'] and db.execute('SELECT 1 FROM p0_release WHERE pid=? AND run=?',(pid,rid)).fetchone())
            out['events']=[{'kind':x['kind'],'data':json.loads(x['data']),'created':x['created']} for x in db.execute('SELECT * FROM p0_events WHERE run=? ORDER BY id',(rid,))];return out
    def list(self,pid):
        self._expire(pid)
        with self.store.read() as db:
            p=self.store._project(db,pid)
            active=db.execute('SELECT run FROM p0_release WHERE pid=?',(pid,)).fetchone()
            managed={x[0] for x in db.execute('SELECT run FROM v07_plan_runs')} if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='v07_plan_runs'").fetchone() else set()
            stages = {x['run']:json.loads(x['record']) for x in db.execute(
                'SELECT s.* FROM p0_stages s JOIN p0_runs r ON r.id=s.run WHERE r.pid=?',(pid,))}
            paused = {x[0] for x in db.execute('SELECT run FROM p0_pauses JOIN p0_runs ON id=run WHERE pid=?',(pid,))}
            continued = {x['run']:json.loads(x['data'])['child'] for x in db.execute("""
                SELECT e.run,e.data FROM p0_events e JOIN p0_runs r ON r.id=e.run
                WHERE r.pid=? AND e.kind='continued'""", (pid,))}
            iterations = {}
            for x in db.execute("""SELECT c.run,json_extract(c.record,'$.iteration') AS summary
                    FROM p0_checkpoints c JOIN p0_runs r ON r.id=c.run WHERE r.pid=? ORDER BY c.attempt""", (pid,)):
                if x['summary']:
                    iterations.setdefault(x['run'], []).append(json.loads(x['summary']))
            usage = {}
            for event in db.execute("""SELECT e.run,e.data FROM p0_events e JOIN p0_runs r ON r.id=e.run
                                       WHERE r.pid=? AND e.kind='model_receipt'""",(pid,)):
                receipt = json.loads(event['data'])['usage']
                meter = usage.setdefault(event['run'], {'receipts':0,'tokens':0,'settled_usd':0})
                meter['receipts'] += 1
                meter['tokens'] += (receipt.get('prompt_tokens') or 0) + (receipt.get('completion_tokens') or 0)
                meter['settled_usd'] = round(meter['settled_usd'] + (receipt.get('cost_usd') or 0), 6)
            partial = {x[0] for x in db.execute("""SELECT s.run FROM p0_stages s JOIN p0_runs r ON r.id=s.run
                        WHERE r.pid=? AND NOT EXISTS(SELECT 1 FROM p0_generated WHERE run=s.run)
                        AND NOT EXISTS(SELECT 1 FROM p0_recovery WHERE run=s.run)""",(pid,))}
            partial.update(x[0] for x in db.execute("""SELECT r.id FROM p0_runs r WHERE r.pid=?
                        AND json_extract(r.contract,'$.strategy')='workspace'
                        AND (SELECT MAX(attempt) FROM p0_checkpoints WHERE run=r.id) < json_extract(r.contract,'$.attempts')
                        AND NOT EXISTS(SELECT 1 FROM p0_recovery WHERE run=r.id)
                        AND NOT EXISTS(SELECT 1 FROM p0_generated g WHERE g.run=r.id
                            AND NOT EXISTS(SELECT 1 FROM p0_checkpoints c WHERE c.run=r.id AND c.attempt=g.attempt))
                        AND NOT EXISTS(SELECT 1 FROM p0_checkpoints WHERE run=r.id AND json_extract(record,'$.acceptance.passed')=1)""",(pid,)))
            checkpoints = {x[0] for x in db.execute('''SELECT c.run FROM p0_checkpoints c JOIN p0_runs r ON r.id=c.run
                WHERE r.pid=? AND json_extract(c.record,'$.acceptance.passed')=1
                AND NOT EXISTS (SELECT 1 FROM p0_recovery WHERE run=r.id)''', (pid,))}
            checkpoints.update(x[0] for x in db.execute('''SELECT g.run FROM p0_generated g JOIN p0_runs r ON r.id=g.run
                WHERE r.pid=? AND NOT EXISTS (SELECT 1 FROM p0_recovery WHERE run=g.run)
                AND NOT EXISTS (SELECT 1 FROM p0_checkpoints c WHERE c.run=g.run AND c.attempt=g.attempt)''', (pid,)))
            progress = {x['run']: {'kind': x['kind'], **json.loads(x['data'])} for x in db.execute("""
                SELECT e.run, e.kind, e.data FROM p0_events e JOIN (
                  SELECT MAX(ev.id) AS id FROM p0_events ev JOIN p0_runs r ON r.id=ev.run
                  WHERE r.pid=? AND ev.kind IN ('model_route','model_progress','model_result')
                  GROUP BY ev.run
                ) latest ON e.id=latest.id""", (pid,))}
            workspace = {x['run']: json.loads(x['data']) for x in db.execute("""
                SELECT e.run, e.data FROM p0_events e JOIN (
                  SELECT MAX(ev.id) AS id FROM p0_events ev JOIN p0_runs r ON r.id=ev.run
                  WHERE r.pid=? AND ev.kind='workspace_actions' GROUP BY ev.run
                ) latest ON e.id=latest.id""", (pid,))}
            return [dict(self._public(r),active_release=bool(active and active[0]==r['id'] and p['phase']=='approved' and p['revision']==r['revision'] and p['spec_hash']==r['spec'] and p['approved_hash']==r['spec']),plan_managed=r['id'] in managed,
                         iteration_log=iterations.get(r['id'], []), successor=continued.get(r['id']),
                         model_activity=progress.get(r['id']),workspace_activity=workspace.get(r['id']),
                         stage_snapshot=stages.get(r['id']), usage=usage.get(r['id']), pause_requested=r['id'] in paused,
                         recovery_needs_model=r['id'] in partial,
                         recovery_available=r['state']=='blocked' and not r['result'] and r['id'] in (checkpoints | partial))
                    for r in db.execute('SELECT * FROM p0_runs WHERE pid=? ORDER BY rowid DESC',(pid,))]
    def pause(self,pid,rid):
        with self.store.tx() as db:
            r = self._row(db,pid,rid)
            if r['state'] != 'running' or json.loads(r['contract']).get('strategy') != 'workspace':
                raise FlowError('PHASE','仅可暂停正在运行的工作空间任务。')
            db.execute('INSERT OR IGNORE INTO p0_pauses VALUES (?)',(rid,))
            self._event(db,rid,'pause_requested',{})
        return self.get(pid,rid)

    def _expire(self, pid):
        with self.store.read() as db:
            overdue = db.execute("SELECT 1 FROM p0_runs WHERE pid=? AND state IN ('running','cancelling') AND expiry<=?",
                                 (pid,time.time())).fetchone()
        if overdue:
            with self.store.tx() as db:
                self._sweep(db)

    def _sweep(self, db):
        for r in db.execute("SELECT * FROM p0_runs WHERE state IN ('running','cancelling') AND expiry<=?",(time.time(),)).fetchall():
            state = 'cancelled' if r['state']=='cancelling' else 'blocked'
            db.execute("UPDATE p0_runs SET state=?,error=?,owner=NULL WHERE id=?",
                       (state,'执行租约丢失，请核对检查点与费用。',r['id']))
            db.execute('DELETE FROM p0_recovery WHERE run=?', (r['id'],))
            self._event(db,r['id'],'lease_lost',{})

    def cancel(self,pid,rid):
        with self.store.tx() as db:
            r=self._row(db,pid,rid)
            if r['state'] in ('prepared','queued'): state='cancelled'
            elif r['state']=='running': state='cancelling'
            elif r['state']=='cancelling': return self._public(r)
            else: raise FlowError('PHASE','该任务不能取消。')
            db.execute('UPDATE p0_runs SET state=? WHERE id=?',(state,rid));self._event(db,rid,state,{})
        return self.get(pid,rid)
    def claim(self,lease=60,run_id=None):
        with self.store.tx() as db:
            # Lost running calls require explicit diagnosis, not automatic generation replay.
            self._sweep(db)
            r=db.execute("SELECT * FROM p0_runs WHERE state='queued' AND (? IS NULL OR id=?) ORDER BY rowid LIMIT 1",(run_id,run_id)).fetchone()
            if not r: return None
            try:self._current(db,r)
            except FlowError:
                db.execute("UPDATE p0_runs SET state='blocked',error='项目审批失效' WHERE id=?",(r['id'],));return None
            owner=uuid.uuid4().hex
            db.execute("UPDATE p0_runs SET state='running',owner=?,expiry=? WHERE id=?",(owner,time.time()+lease,r['id']));self._event(db,r['id'],'claimed',{})
            return dict(db.execute('SELECT * FROM p0_runs WHERE id=?',(r['id'],)).fetchone())
    def _owned(self,db,r):
        a=self._row(db,r['pid'],r['id'])
        if a['owner']!=r['owner'] or a['state'] not in ('running','cancelling') or a['expiry']<=time.time(): raise FlowError('LEASE_LOST','执行权失效。')
        return a
    def gate(self,r,stage=None):
        with self.store.tx() as db:
            a=self._owned(db,r);self._current(db,a)
            if a['state']=='cancelling' or self.stop.is_set(): raise FlowError('CANCELLED','任务已停止；保留已发生费用。')
            if stage: db.execute('UPDATE p0_runs SET stage=? WHERE id=?',(stage,r['id']));self._event(db,r['id'],'stage',{'stage':stage})
    def heartbeat(self,r):
        with self.store.tx() as db:
            self._owned(db,r);db.execute('UPDATE p0_runs SET expiry=? WHERE id=?',(time.time()+60,r['id']))
    def _root(self,r): return self.store.root/'p0-workspaces'/r['id']
    def stats(self,base):
        with self.store.read() as db: return {x[0]:(x[1],x[2]) for x in db.execute('SELECT model,COUNT(*),SUM(passed) FROM p0_observations WHERE base=? GROUP BY model',(base,))}
    def task_stats(self,base,task_type):
        with self.store.read() as db: return {x[0]:(x[1],x[2]) for x in db.execute("SELECT model,COUNT(*),SUM(passed) FROM v05_observations WHERE base=? AND task_type=? GROUP BY model",(base,task_type))}
    def remaining(self,p):
        used=sum((x['actual'] if x['actual'] is not None else x['reserved']) for x in self.provider.gateway.ledger.records() if x['project']==p['id'])/1e6
        return max(0,p['budget_limit']-p['spent']-used)
    def execute(self,r):
        done=threading.Event();lost=threading.Event()
        def beat():
            while not done.wait(5):
                try:self.heartbeat(r)
                except Exception:lost.set();return
        t=threading.Thread(target=beat,daemon=True);t.start()
        try:
            def gate(stage=None):
                if lost.is_set(): raise FlowError('LEASE_LOST','执行权失效。')
                self.gate(r,stage)
            gate('preflight');c=json.loads(r['contract']);p=self.store.get(r['pid']);root=self._root(r)
            DockerRunner(c['image']).preflight();gate('develop_and_verify')
            from .protocol_eval import evaluation_command
            protocol=c.get('protocol','json'); eval_argv=evaluation_command(protocol,c['argv'])
            routes=[]
            def on_route(route):
                gate()
                if 'benchmark' in p['spec_data']:
                    # Check the resolved target again on every attempt, including resumed runs.
                    require_benchmark_model(self.provider.config[0], route['base'], route['model'])
                routes.append(route)
                with self.store.tx() as db:self._owned(db,r);self._event(db,r['id'],'model_route',route)
            def on_model_result(result):
                with self.store.tx() as db:self._owned(db,r);self._event(db,r['id'],'model_result',result)
            def on_receipt(receipt):
                with self.store.tx() as db:self._owned(db,r);self._event(db,r['id'],'model_receipt',receipt)
            def on_progress(progress):
                gate()
                with self.store.tx() as db:self._owned(db,r);self._event(db,r['id'],'model_progress',progress)
            def on_checkpoint(record, *, await_repair=False):
                record['iteration'] = summarize(record, c.get('public_links', {}))
                with self.store.tx() as db:
                    current = self._owned(db,r)
                    db.execute('INSERT INTO p0_checkpoints VALUES (?,?,?)', (r['id'],record['attempt'],encoded(record)))
                    self._event(db,r['id'],'public_check',{'attempt':record['attempt'],
                                'diagnosis':record.get('diagnosis',[]),'passed':record['acceptance']['passed'],
                                'changes':record.get('changes',[]), 'repair_decision':record.get('repair_decision')})
                    if await_repair:
                        if current['state'] == 'cancelling':
                            raise FlowError('CANCELLED', '任务已停止。')
                        # A free recovery must not silently turn into another model request.
                        db.execute('DELETE FROM p0_recovery WHERE run=? AND attempt>0', (r['id'],))
                        db.execute("UPDATE p0_runs SET state='blocked',owner=NULL,error=? WHERE id=?",
                                   ('公开验收未通过。已保留修改和诊断，可按剩余预算继续生成。', r['id']))
                        self._event(db,r['id'],'repair_pending',{'attempt':record['attempt']})
            def on_generated(record):
                with self.store.tx() as db:
                    self._owned(db, r)
                    db.execute('INSERT INTO p0_generated VALUES (?,?,?)', (r['id'], record['attempt'], encoded(record)))
                    db.execute("DELETE FROM p0_stages WHERE run=? AND json_extract(record,'$.stage')='trial'", (r['id'],))
                    self._event(db, r['id'], 'candidate_saved', {'attempt': record['attempt']})
                pause_at_checkpoint()

            def pause_at_checkpoint():
                with self.store.read() as db:
                    if db.execute('SELECT 1 FROM p0_pauses WHERE run=?',(r['id'],)).fetchone():
                        raise FlowError('PAUSED','已在检查点暂停，可核对后恢复。')

            def on_stage_saved(record):
                with self.store.tx() as db:
                    self._owned(db,r)
                    record = dict(record, basis=r['basis'])
                    db.execute('INSERT OR REPLACE INTO p0_stages VALUES (?,?)',(r['id'],encoded(record)))
                    self._event(db,r['id'],'stage_saved',record)
                pause_at_checkpoint()

            def on_output(invocation, content):
                gate()
                if re.search(r'\bsk-[A-Za-z0-9_-]{24,}|-----BEGIN .{0,12}PRIVATE KEY-----',content):
                    raise FlowError('SECRET','模型输出包含疑似凭据，已阻断。')
                from .executor import atomic_json
                atomic_json(root/'responses'/(invocation+'.json'),{'invocation':invocation,'content':content})
            receipts = {}
            with self.store.read() as db:
                request = db.execute('SELECT attempt FROM p0_recovery WHERE run=?', (r['id'],)).fetchone()
                checkpoints = [json.loads(x[0]) for x in db.execute(
                    'SELECT record FROM p0_checkpoints WHERE run=? ORDER BY attempt', (r['id'],))] if request else []
                generated = db.execute('SELECT record FROM p0_generated WHERE run=? AND attempt=?',
                                       (r['id'], request['attempt'])).fetchone() if request else None
                if request:
                    routes.extend(json.loads(row[0]) for row in db.execute(
                        "SELECT data FROM p0_events WHERE run=? AND kind='model_route' ORDER BY id", (r['id'],)))
                    for row in db.execute("SELECT data FROM p0_events WHERE run=? AND kind='model_receipt'", (r['id'],)):
                        receipt = json.loads(row[0])
                        receipts[receipt['invocation']] = receipt['usage']
            routed=RoutedProvider(self.provider,c['difficulty'],lambda base=None:self.task_stats(base or self.provider.config[1],c.get('task_type','general')) or self.stats(base or self.provider.config[1]),lambda:self.remaining(p),on_route,on_model_result,on_receipt=on_receipt,on_progress=on_progress)
            routed.on_output = on_output
            approved = p['proposal']
            if c.get('api'):
                approved = dict(approved, http_api=c['api'])
            proposal = encoded({'proposal':approved, 'spec_hash':p['spec_hash']})
            if c['strategy'] != 'external' and (not request or request['attempt'] <= 0):
                routed.plan_run(c, proposal, routes, receipts)
                with self.store.tx() as db:
                    self._owned(db, r)
                    self._event(db, r['id'], 'run_limits', {'call_limit':routed.max_calls,
                                'prior_calls':routed.calls, 'remaining_tokens':routed.tokens_left})
            partial_files = trial = None
            if request and request['attempt'] <= 0:
                with self.store.read() as db:
                    stage = db.execute('SELECT record FROM p0_stages WHERE run=?',(r['id'],)).fetchone()
                saved = json.loads(stage[0]) if stage else {}
                is_trial = saved.get('stage')=='trial'
                if request['attempt']==0 or is_trial:
                    attempt = len(checkpoints)+1 if is_trial else 1
                    pattern = rf'generation-{attempt}-[01]-' + (r'trial-[a-f0-9]{32}' if is_trial else r'[a-z0-9-]+')
                    if (saved.get('basis')!=r['basis'] or saved.get('attempt')!=attempt or
                            not re.fullmatch(pattern,saved.get('folder',''))):
                        raise FlowError('INTEGRITY','检查点与合同或轮次不符。')
                    original = workspace_files(root/saved['folder'])
                    if file_hashes(original)!=saved['manifest']:
                        raise FlowError('INTEGRITY','检查点源码已变化。')
                    snapshot = {k:v.decode('utf-8') for k,v in original.items()}
                    if is_trial:
                        calls = routed.prior_invocations.get(attempt,[])
                        if calls[:len(saved['invocations'])]!=saved['invocations'] or c['strategy']!='workspace':
                            raise FlowError('INTEGRITY','试改记录与原调用记录不符。')
                        trial = saved['trial'],snapshot
                    else:
                        partial_files = snapshot
                        routed.saved_plan = saved.get('architecture')
            if request and request['attempt'] > 0:
                from .isolated import independent_acceptance
                h = next((x for x in checkpoints if x['attempt'] == request['attempt']), None)
                recorded = h is not None
                if not recorded:
                    h = json.loads(generated['record'])
                src = root/f"attempt-{h['attempt']}"
                if file_hashes(workspace_files(src)) != h['manifest']:
                    raise FlowError('INTEGRITY', '候选检查点已变化。')
                audit = review(src, h['manifest'])
                if not audit['passed'] and recorded:
                    raise FlowError('INTEGRITY', '候选检查点已变化。')
                workspace = c.get('strategy') == 'workspace'
                h['acceptance'] = (independent_acceptance(DockerRunner(c['image']), src, eval_argv, c['cases'],
                                   gate=gate, expected_manifest=h['manifest'], public_hints=workspace) if audit['passed']
                                   else {'passed': False, 'checks': []})
                h['acceptance']['review'] = audit
                h['diagnosis'] = diagnosis(h['acceptance'])
                history = [x for x in checkpoints if x is not h] + [h]
                best, decision = select_base(history)
                if decision:
                    h['repair_decision'] = decision
                if not recorded:
                    from .executor import atomic_json
                    atomic_json(root/'history.json', history)
                    pending = (workspace and not h['acceptance']['passed'] and h['attempt'] < c['attempts']
                               and not any(x['manifest'] == h['manifest'] for x in checkpoints))
                    on_checkpoint(h, await_repair=pending)
                    if pending:
                        return
                outcome = {'passed':h['acceptance']['passed'], 'history':history, 'best_attempt':best['attempt']}
            elif c.get('strategy')=='external':
                from .isolated import write_workspace, independent_acceptance
                self._external_check(p,c); gate();root.mkdir(parents=True,exist_ok=False)
                src=root/'attempt-1'; manifest=write_workspace(src,c['candidate']['files']); audit=review(src,manifest)
                report=independent_acceptance(DockerRunner(c['image']),src,eval_argv,c['cases'],gate=gate,expected_manifest=manifest) if audit['passed'] else {'passed':False,'checks':[]}
                report['review']=audit; report['passed']=report['passed'] and audit['passed'] and review(src,manifest)['passed']
                outcome={'passed':report['passed'],'history':[{'attempt':1,'manifest':manifest,'acceptance':report,'usage':None,'external_job':c['candidate']['job']}]}
            else:
                def on_actions(actions):
                    with self.store.tx() as db:
                        self._owned(db, r)
                        self._event(db, r['id'], 'workspace_actions', {'actions': actions})
                outcome=develop(routed,proposal,root,
                                c['image'],c['argv'],c['cases'],attempts=c['attempts'],project=p,gate=gate,
                                strict_review=True,strategy=c.get('strategy','snapshot'),protocol=protocol,
                                on_checkpoint=on_checkpoint,on_actions=on_actions,on_generated=on_generated,
                                on_stage_saved=on_stage_saved,resume_stage=partial_files,starter=c.get('starter'),
                                resume_trial=trial,
                                resume_failures=checkpoints if request and request['attempt']==-1 else None,
                                public_links=c.get('public_links'), prior=c.get('prior_repairs', []),
                                assignments=c.get('scopes'))
            with self.store.tx() as db:
                self._owned(db,r)
                by_invocation = {route['invocation']: route for route in routes}
                for h in outcome['history']:
                    involved = [by_invocation[key] for key in h.get('invocations', []) if key in by_invocation]
                    identities = {(route['base'], route['model']) for route in involved}
                    if len(identities) != 1:
                        continue
                    base, model = next(iter(identities))
                    # Only actual acceptance outcomes; never model self-ratings.
                    db.execute('INSERT OR IGNORE INTO p0_observations VALUES (?,?,?,?,?)',(r['id'],h['attempt'],base,model,int(h['acceptance']['passed'])))
                    db.execute('INSERT OR IGNORE INTO v05_observations VALUES (?,?,?,?,?,?)',(r['id'],h['attempt'],base,model,c.get('task_type','general'),int(h['acceptance']['passed'])))
            from .engineering import snapshot_history
            git_history=snapshot_history(root,outcome['history'], recovery=bool(request))
            if not outcome['passed']:
                reason = ('本版与之前未通过的源码相同，已停止本轮返修。' if outcome.get('repeated')
                          else '独立验收未通过，已保留源码和公开验收记录。')
                self._finish(r,'blocked',result={'attempts':outcome['history'],'best_attempt':outcome.get('best_attempt'),'git_history':git_history},error=reason)
                return
            h=outcome['history'][-1];src=root/f"attempt-{h['attempt']}";audit=review(src,h['manifest'])
            holdout=None
            if c.get('holdout_cases'):
                from .isolated import independent_acceptance
                holdout=independent_acceptance(DockerRunner(c['image']),src,eval_argv,c['holdout_cases'],gate=gate,expected_manifest=h['manifest'])
                if not holdout['passed']:
                    self._finish(r,'blocked',result={'holdout':holdout,'attempts':outcome['history']},error='最终保留集失败；未把结果反馈给生成模型。');return
            gate('package')
            audit=review(src,h['manifest'])
            if not audit['passed']: raise FlowError('INTEGRITY','交付前复核未通过。')
            evidence={'spec_hash':r['spec'],'contract_hash':r['basis'],'attempt':h['attempt'],'manifest':h['manifest'],'acceptance':h['acceptance'],'review':audit,'holdout':holdout,'routes':routes,'strategy':c.get('strategy','snapshot'),'protocol':protocol,'git_history':git_history,'iterations':[{k:v for k,v in item.items() if k!='usage'} for item in outcome['history']],'external_job':h.get('external_job'),'limitations':['规则适配与创新性需最终人工核对','静态检查仅覆盖列明规则']+([] if holdout else ['未配置最终独立保留集'])}
            from .release_materials import build as build_materials
            if c.get('draft_id'):
                with self.store.read() as db:
                    draft = json.loads(db.execute('SELECT record FROM p0_contract_drafts WHERE id=?',
                                                  (c['draft_id'],)).fetchone()[0])
                analysis = draft['analysis']
                checked = {x['id']:x['passed'] for group in (h['acceptance'],holdout or {})
                           for x in group.get('checks',[])}
                evidence['requirement_trace'] = [
                    {**row, 'checks':{cid:checked.get(cid) for cid in row['case_ids']},
                     'candidate_manifest':digest(h['manifest'])} for row in analysis.get('trace',[])]
                evidence['assumptions'] = analysis['defaults']
                evidence['development_steps'] = analysis['development_steps']
                if c.get('api'):
                    evidence['http_api'] = c['api']
            materials=root/('materials-recovered' if request else 'materials')
            evidence['materials']=build_materials(p,r['id'],evidence,materials)
            evidence['iteration_log'] = [summarize(item, c.get('public_links', {})) for item in outcome['history']]
            if c.get('continued_from'):
                evidence['continued_from'] = c['continued_from']
            if p['proposal'].get('business'):
                (materials/'BUSINESS_SPEC.json').write_text(encoded({
                    'spec_hash':p['spec_hash'], 'objective':p['proposal']['description'],
                    **p['proposal']['business']}), encoding='utf-8')
            source = workspace_files(src)
            if file_hashes(source) != h['manifest']:
                raise FlowError('INTEGRITY','源码已变化。')
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
                for name,content in sorted(source.items()):
                    z.writestr('source/'+name,content)
                for material in sorted(materials.iterdir()):z.write(material,'materials/'+material.name)
                z.writestr('evidence.json',encoded(evidence))
            payload=buf.getvalue();(root/'delivery.zip').write_bytes(payload)
            result={'archive_sha256':hashlib.sha256(payload).hexdigest(),'evidence':evidence}
            gate();self._finish(r,'ready',result=result)
        except Exception as exc:
            state='cancelled' if isinstance(exc,FlowError) and exc.code=='CANCELLED' else 'blocked'
            # Retain precise known workflow error; avoid leaking provider exception or hidden data.
            message=str(exc) if isinstance(exc,(FlowError,IsolationError)) else type(exc).__name__
            try:self._finish(r,state,error=message[:500])
            except FlowError:pass
        finally:done.set();t.join(timeout=1)
    def _finish(self,r,state,result=None,error=None):
        with self.store.tx() as db:
            a=self._owned(db,r)
            if state=='blocked' and not result:
                db.execute('DELETE FROM p0_recovery WHERE run=?',(r['id'],))
            if state=='ready':
                self._current(db,a)
                if a['state']=='cancelling':state='cancelled';result=None
            db.execute('UPDATE p0_runs SET state=?,stage=?,result=?,error=?,owner=NULL WHERE id=?',(state,'review' if state=='ready' else a['stage'],encoded(result) if result else None,error,r['id']));self._event(db,r['id'],state,{})
    def _archive(self,r):
        result=json.loads(r['result']);path=self._root(r)/'delivery.zip'
        try:payload=path.read_bytes()
        except OSError as exc:raise FlowError('INTEGRITY','交付包丢失。') from exc
        if hashlib.sha256(payload).hexdigest()!=result['archive_sha256']:raise FlowError('INTEGRITY','交付包校验失败。')
        return payload
    def accept(self,pid,rid,archive_hash):
        with self.store.tx() as db:
            r=self._row(db,pid,rid);self._current(db,r)
            if r['state'] not in ('ready','accepted') or json.loads(r['result'])['archive_sha256']!=archive_hash:raise FlowError('APPROVAL_MISMATCH','交付版本不匹配。')
            self._archive(r)
            db.execute("UPDATE p0_runs SET state='accepted',accepted=COALESCE(accepted,?) WHERE id=?",(now(),rid));db.execute('INSERT OR REPLACE INTO p0_release VALUES(?,?,?)',(pid,rid,archive_hash));self._event(db,rid,'release_selected',{'archive_sha256':archive_hash})
        return self.get(pid,rid)
    def download(self,pid,rid,*,candidate=False):
        with self.store.read() as db:
            r=self._row(db,pid,rid)
            if r['state']!='accepted' and not (candidate and r['state']=='ready'):raise FlowError('PHASE','请先完成该版本总审。')
            self._current(db,r);return self._archive(r)
    def loop(self):
        while not self.stop.is_set():
            try:
                r=self.claim()
                if r:self.execute(r)
            except Exception: pass
            self.stop.wait(.5)
    def launch(self):
        self.thread=threading.Thread(target=self.loop,daemon=True,name='p0-multifile-worker');self.thread.start()
