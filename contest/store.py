from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import sqlite3
import time
import uuid


DEFAULT_PROJECT_BUDGET = 1_000  # USD. Explicit project limits stay in the approved specification.


class FlowError(Exception):
    def __init__(self, code, message, status=409):
        super().__init__(message)
        self.code, self.status = code, status


def now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(encoded(value).encode('utf-8')).hexdigest()


def money(value):
    try:
        if isinstance(value, bool):
            raise ValueError()
        n = Decimal(str(value))
        if not n.is_finite() or n < 0 or n > 1_000_000:
            raise ValueError()
        return int(n * 1_000_000)
    except (ValueError, TypeError, InvalidOperation, OverflowError):
        raise FlowError('INVALID_BUDGET', '预算必须是有限的非负金额。', 400) from None


PROPOSAL = {
    'title': '课程时间冲突检查器',
    'description': '制作一个可离线使用的中文网页，检查课程清单中的时间冲突，附源码、使用说明和独立验证证据。',
    'requirements': [
        '读取 JSON 课程清单，每项包含 id、name、day、start 和 end。',
        '按同一天的半开时间区间判断冲突；相邻课程不冲突。',
        '检查重复标识、时间、星期和输入类型；无效数据明确拒绝。',
        '提供可修改的输入、检查按钮和中文结果；不请求外网。',
        '独立算法、边界样本、实际按钮与桌面/窄屏检查全部通过后打包。',
    ],
    'deliverables': ['离线网页与使用说明', '独立测试报告及截图', '源码、校验清单与复现说明 ZIP'],
    'limitations': ['当前是研发验收样本，不是真实赛事报名。', '仅支持浏览器作品；不执行宿主 Python 或系统命令。',
                    '费用为 Claude CLI 返回的 USD API 标价估算，不是最终账单。', '交付总审不向任何赛事网站发送材料。'],
}


def build_contest_spec(title, amount, opportunity=None, brief=None, radar=None, objective=None, route='auto'):
    from .project_plan import apply_plan
    if route not in ('auto', 'offline', 'http', 'integration'):
        raise FlowError('INVALID_INPUT', '请选择有效的研发路线。', 400)
    if brief and brief.get('current') is False:
        brief = None
    opp_title = (opportunity or {}).get('title') or title
    obj_text = (objective or '').strip() or (brief or {}).get('objective') or f'围绕「{opp_title}」赛题方向构建可交互演示的智能应用作品。'
    criteria = list((brief or {}).get('criteria') or [])
    if not criteria and opportunity:
        rev = opportunity.get('review') or {}
        if opportunity.get('review_current') and rev.get('fields'):
            from .research import LABELS
            criteria = [
                {'field': k, 'label': LABELS.get(k, k), 'value': v['value'], 'line': v.get('line'), 'evidence': v.get('evidence', '')}
                for k, v in rev['fields'].items() if isinstance(v, dict) and v.get('value') is not None
            ]
    current_doc = (opportunity or {}).get('current') or {}
    notice_text = (current_doc.get('text') or '')[:6000]
    deep_insights = current_doc.get('deep_insights') or []
    authority = (radar or {}).get('authority') or ''
    radar_facts = (radar or {}).get('facts') or {}

    deadline_rule = next((str(c.get('value')) for c in criteria if c.get('field') == 'deadline' and c.get('value')), '') or radar_facts.get('deadline', '')

    proposal = {
        'title': f'{opp_title} · 参赛方案',
        'description': obj_text,
        'contest': {
            'opportunity_id': (opportunity or {}).get('id', ''),
            'title': opp_title,
            'source_url': (opportunity or {}).get('source_url', ''),
            'authority': authority,
            'deadline': deadline_rule,
            'criteria': criteria,
            'deep_insights': deep_insights[:6],
            'notice_text': notice_text,
        },
        'limitations': [],
    }
    confirmed = next((str(c['value']) for c in criteria if c.get('field') == 'deliverables' and c.get('value')), '')
    if not any(f['kind'] == 'material' for f in (opportunity or {}).get('rule_guide', {}).get('facts', [])):
        confirmed = confirmed or radar_facts.get('materials', '')
    apply_plan(proposal, opportunity, confirmed, route)
    return {
        'kind': 'contest-web-app-v1',
        'proposal': proposal,
        'budget_microusd': amount,
        'max_attempts': 3,
        'revisions': [],
    }


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / 'state.sqlite3'
        with self.read() as db:
            db.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS projects(
              id TEXT PRIMARY KEY,title TEXT NOT NULL,brief TEXT NOT NULL,kind TEXT NOT NULL,
              phase TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1,spec TEXT NOT NULL,spec_hash TEXT NOT NULL,
              approved_hash TEXT,budget INTEGER NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,
              last_error TEXT,artifact TEXT,accepted_hash TEXT);
            CREATE TABLE IF NOT EXISTS jobs(
              id TEXT PRIMARY KEY,project_id TEXT NOT NULL UNIQUE REFERENCES projects(id),
              status TEXT NOT NULL,stage TEXT NOT NULL,attempt_id TEXT,owner TEXT,lease_until REAL,
              cancel_requested INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS attempts(
              id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),number INTEGER NOT NULL,
              status TEXT NOT NULL,model TEXT,cost INTEGER,created_at TEXT NOT NULL,validation TEXT,error TEXT,
              response_path TEXT,UNIQUE(project_id,number));
            CREATE TABLE IF NOT EXISTS work_rechecks(
              attempt_id TEXT PRIMARY KEY REFERENCES attempts(id) ON DELETE CASCADE,
              spec_hash TEXT NOT NULL,report TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS expenses(
              attempt_id TEXT PRIMARY KEY REFERENCES attempts(id),project_id TEXT NOT NULL,
              reserved INTEGER NOT NULL,actual INTEGER,status TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS archived_expenses(
              attempt_id TEXT PRIMARY KEY,project_id TEXT NOT NULL,
              reserved INTEGER NOT NULL,actual INTEGER,status TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events(
              id INTEGER PRIMARY KEY AUTOINCREMENT,project_id TEXT NOT NULL,type TEXT NOT NULL,
              message TEXT NOT NULL,created_at TEXT NOT NULL,details TEXT NOT NULL);
            ''')
            cols = {r[1] for r in db.execute('PRAGMA table_info(jobs)').fetchall()}
            if 'substage' not in cols:
                db.execute("ALTER TABLE jobs ADD COLUMN substage TEXT NOT NULL DEFAULT ''")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA busy_timeout=15000')
        db.execute('PRAGMA synchronous=FULL')
        return db

    @contextmanager
    def read(self):
        db=self.connect()
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def tx(self):
        db = self.connect()
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def event(db, pid, kind, message, details=None):
        db.execute('INSERT INTO events(project_id,type,message,created_at,details) VALUES(?,?,?,?,?)',
                   (pid, kind, message, now(), encoded(details or {})))

    @staticmethod
    def _project(db, pid, revision=None):
        row = db.execute('SELECT * FROM projects WHERE id=?', (pid,)).fetchone()
        if not row:
            raise FlowError('NOT_FOUND', '项目不存在。', 404)
        if revision is not None and (type(revision) is not int or row['revision'] != revision):
            raise FlowError('STALE_REVISION', '项目已有更新，请查看最新状态后再操作。')
        return row

    @staticmethod
    def _owned(db, jid, owner):
        row = db.execute('SELECT * FROM jobs WHERE id=?', (jid,)).fetchone()
        if not row or row['status'] != 'running' or row['owner'] != owner or row['lease_until'] <= time.time():
            raise FlowError('LEASE_LOST', '当前执行所有权已失效。')
        return row

    @staticmethod
    def _phase(db, pid, phase, error=None):
        db.execute('UPDATE projects SET phase=?,last_error=?,revision=revision+1,updated_at=? WHERE id=?',
                   (phase, error, now(), pid))

    def create(self, title=None, budget_limit=DEFAULT_PROJECT_BUDGET, *, opportunity=None, brief=None, radar=None, objective=None, custom=False):
        if opportunity is not None and not title:
            title = opportunity.get('title') or '参赛研发项目'
        if custom and not title and objective:
            title = str(objective).strip()[:40]
        title = '课程时间冲突检查器' if title is None else title
        if not isinstance(title, str) or not title.strip() or len(title) > 100:
            raise FlowError('INVALID_TITLE', '项目名称需为 1—100 个字符。', 400)
        amount = money(budget_limit)
        if amount < 1_000_000:
            raise FlowError('INVALID_BUDGET', '项目预算至少为 1 USD。', 400)
        pid, stamp = str(uuid.uuid4()), now()
        if opportunity is not None or custom or (isinstance(objective, str) and objective.strip()):
            spec = build_contest_spec(title.strip(), amount, opportunity, brief, radar, objective=objective)
            created_msg = f'已创建参赛项目「{title.strip()}」。'
        else:
            spec = {'kind':'schedule-conflicts-v1', 'proposal':PROPOSAL, 'budget_microusd':amount, 'max_attempts':3}
            created_msg = '研发样本已创建，等待立项审核。'
        with self.tx() as db:
            db.execute('INSERT INTO projects(id,title,brief,kind,phase,spec,spec_hash,budget,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (pid,title.strip(),spec['proposal']['description'],spec['kind'],'draft',encoded(spec),digest(spec),amount,stamp,stamp))
            self.event(db,pid,'created',created_msg)
        return self.get(pid)

    def prepare_retry(self, pid, revision, *, repair=False):
        with self.tx() as db:
            from .p0_workflow import block_legacy
            block_legacy(db,pid)
            from .external_agent import block_pending
            block_pending(self,pid)
            p = self._project(db, pid, revision)
            if repair:
                if p['phase'] not in ('ready', 'accepted', 'blocked'):
                    raise FlowError('PHASE', '当前阶段不能启动修复。')
                report = db.execute('SELECT r.report FROM work_rechecks r JOIN attempts a ON a.id=r.attempt_id WHERE a.project_id=? AND r.spec_hash=? ORDER BY a.number DESC LIMIT 1',
                                    (pid, p['spec_hash'])).fetchone()
                if not report or json.loads(report[0]).get('passed') is not False:
                    raise FlowError('RECHECK_REQUIRED', '当前版本尚无失败的复核记录。')
            elif p['phase'] not in ('blocked', 'cancelled'):
                return self.get(pid)
            if db.execute("SELECT 1 FROM expenses WHERE project_id=? AND status='unknown'", (pid,)).fetchone():
                raise FlowError('COST_UNKNOWN', '请先核对上次调用费用，再继续研发。')
            attempts = db.execute('SELECT COUNT(*) FROM attempts WHERE project_id=?', (pid,)).fetchone()[0]
            spec = json.loads(p['spec'])
            spec['max_attempts'] = max(spec['max_attempts'], attempts + 3)
            spec_hash = digest(spec)
            db.execute("UPDATE projects SET phase='approved',spec=?,spec_hash=?,approved_hash=?,revision=revision+1,updated_at=?,last_error=NULL WHERE id=?",
                       (encoded(spec), spec_hash, spec_hash, now(), pid))
            db.execute('UPDATE work_rechecks SET spec_hash=? WHERE spec_hash=? AND attempt_id IN (SELECT id FROM attempts WHERE project_id=?)',
                       (spec_hash, p['spec_hash'], pid))
            db.execute("UPDATE jobs SET stage='generate',attempt_id=NULL WHERE project_id=?", (pid,))
            self.event(db, pid, 'retry_prepared', '沿用原预算与验收样本，按上轮结果继续修复。')
        return self.get(pid)

    def update_idea(self, pid, title, objective, *, opportunity=None, brief=None, radar=None, route='auto'):
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 100:
            raise FlowError('INVALID_TITLE', '项目名称需为 1—100 个字符。', 400)
        if not isinstance(objective, str) or not objective.strip() or len(objective.strip()) > 2000:
            raise FlowError('INVALID_INPUT', '参赛构想需为 1—2000 个字符。', 400)
        clean_t, clean_o = title.strip(), objective.strip()
        with self.tx() as db:
            from .p0_workflow import block_legacy
            block_legacy(db,pid)
            from .external_agent import block_pending
            block_pending(self,pid)
            p = self._project(db, pid)
            j = db.execute('SELECT * FROM jobs WHERE project_id=?', (pid,)).fetchone()
            if j and j['status'] in ('queued', 'running'):
                raise FlowError('PHASE', '项目正在生成中，请先停止后再编辑构想。')
            old_spec = json.loads(p['spec'])
            spec = build_contest_spec(clean_t, p['budget'], opportunity=opportunity, brief=brief, radar=radar, objective=clean_o, route=route)
            prior = old_spec.get('proposal', {})
            business = prior.get('business', {})
            if prior.get('description') == clean_o and business.get('origin') in ('manual', 'model'):
                from .business_spec import build_business
                spec['proposal']['business'] = build_business(spec['proposal'], business['design'], business['origin'])
            spec['revisions'] = list(old_spec.get('revisions') or [])
            used_attempts = db.execute('SELECT COUNT(*) FROM attempts WHERE project_id=?', (pid,)).fetchone()[0]
            spec['max_attempts'] = max(int(old_spec.get('max_attempts') or 3), used_attempts + 2)
            spec['retry_baseline'] = used_attempts
            new_spec = encoded(spec)
            new_hash = digest(spec)
            next_phase = 'draft'
            db.execute(
                'UPDATE projects SET title=?, brief=?, kind=?, phase=?, spec=?, spec_hash=?, approved_hash=?, revision=revision+1, updated_at=?, last_error=NULL, artifact=NULL, accepted_hash=NULL WHERE id=?',
                (clean_t, clean_o, 'contest-web-app-v1', next_phase, new_spec, new_hash, None, now(), pid),
            )
            db.execute("UPDATE jobs SET stage='generate', attempt_id=NULL WHERE project_id=?", (pid,))
            self.event(db, pid, 'idea_updated', '已更新项目名称与参赛构想。')
        return self.get(pid)

    def save_business(self, pid, revision, design, origin):
        from .business_spec import build_business
        with self.tx() as db:
            p = self._project(db, pid, revision)
            if p['phase'] != 'draft' or p['kind'] != 'contest-web-app-v1':
                raise FlowError('PHASE', '请先修改构想，返回待立项审核阶段。')
            spec = json.loads(p['spec'])
            prop = spec['proposal']
            if 'plan' not in prop:
                raise FlowError('PHASE', '请先保存构想以升级为新版规格。')
            if not isinstance(design, dict):
                raise FlowError('INVALID_DESIGN', '缺少业务设计。', 422)
            prop['business'] = build_business(prop, design, origin)
            db.execute('UPDATE projects SET spec=?,spec_hash=?,approved_hash=NULL,revision=revision+1,updated_at=? WHERE id=?',
                       (encoded(spec),digest(spec),now(),pid))
            self.event(db,pid,'business_design','业务设计已更新，等待审核。',{'origin':origin,'spec_hash':digest(spec)})
        return self.get(pid)

    def delete(self, pid):
        import shutil
        with self.tx() as db:
            from .p0_workflow import block_legacy
            block_legacy(db,pid)
            from .external_agent import block_pending
            block_pending(self,pid)
            self._project(db, pid)
            j = db.execute('SELECT * FROM jobs WHERE project_id=?', (pid,)).fetchone()
            if j and j['status'] == 'running' and j['lease_until'] and j['lease_until'] > time.time():
                raise FlowError('BUSY', '项目正在生成中，请先点击停止生成后再删除。')
            if j and j['status'] in ('queued', 'running'):
                raise FlowError('BUSY', '请先结束任务再删除项目。')
            if db.execute("SELECT 1 FROM expenses WHERE project_id=? AND status!='settled'", (pid,)).fetchone():
                raise FlowError('COST_UNKNOWN', '请先结清待核对费用再删除项目。')
            db.execute('INSERT INTO archived_expenses SELECT * FROM expenses WHERE project_id=?', (pid,))
            db.execute('DELETE FROM expenses WHERE project_id=?', (pid,))
            db.execute('DELETE FROM attempts WHERE project_id=?', (pid,))
            db.execute('DELETE FROM jobs WHERE project_id=?', (pid,))
            db.execute('DELETE FROM events WHERE project_id=?', (pid,))
            db.execute('DELETE FROM projects WHERE id=?', (pid,))
        proj_dir = self.root / 'projects' / pid
        if proj_dir.exists():
            shutil.rmtree(proj_dir, ignore_errors=True)
        return {'ok': True, 'deleted': pid}

    def get(self, pid, full=True):
        with self.read() as db:
            p = dict(self._project(db,pid))
            result = {k:p[k] for k in ('id','title','brief','kind','phase','revision','spec_hash','created_at','updated_at','last_error')}
            expenses = db.execute('SELECT * FROM expenses WHERE project_id=?',(pid,)).fetchall()
            result.update(budget_limit=p['budget']/1e6, **self._totals(expenses))
            spec_obj = json.loads(p['spec'])
            contest_meta = (spec_obj.get('proposal') or {}).get('contest') or {}
            if contest_meta.get('opportunity_id'):
                result['opportunity_id'] = contest_meta['opportunity_id']
            if not full:
                return result
            result['proposal'] = spec_obj['proposal']
            result['spec_data'] = spec_obj
            if contest_meta.get('guide'):
                from .project_plan import outdated, preferences, warnings_for
                result['rules_outdated'] = outdated(db, contest_meta)
                result['rule_warnings'] = warnings_for(contest_meta['guide'], preferences(db), p['brief'])
            audit = db.execute('SELECT r.attempt_id,r.report FROM work_rechecks r JOIN attempts a ON a.id=r.attempt_id WHERE a.project_id=? AND r.spec_hash=? ORDER BY a.number DESC LIMIT 1',
                               (pid, p['spec_hash'])).fetchone()
            result['recheck'] = {'attempt_id': audit['attempt_id'], 'report': json.loads(audit['report'])} if audit else None
            result['attempts'] = []
            for r in db.execute('SELECT * FROM attempts WHERE project_id=? ORDER BY number',(pid,)):
                a = {k:r[k] for k in ('id','number','status','model','created_at','error')}
                a['cost_usd'] = None if r['cost'] is None else r['cost']/1e6
                a['validation'] = json.loads(r['validation']) if r['validation'] else None
                result['attempts'].append(a)
            result['events'] = [{**dict(r),'details':json.loads(r['details'])} for r in db.execute('SELECT * FROM events WHERE project_id=? ORDER BY id',(pid,))]
            job = db.execute('SELECT * FROM jobs WHERE project_id=?',(pid,)).fetchone()
            result['job'] = {k:job[k] for k in ('id','status','stage','substage','attempt_id','lease_until','cancel_requested')} if job else None
            result['artifact'] = json.loads(p['artifact']) if p['artifact'] else None
            if result['artifact']:
                result['artifact']['accepted'] = p['accepted_hash'] == result['artifact']['manifest_hash']
            return result

    def set_substage(self, pid, substage, message=None):
        with self.tx() as db:
            db.execute('UPDATE jobs SET substage=? WHERE project_id=?', (substage or '', pid))
            if message:
                self.event(db, pid, f'studio_{substage}', message)

    @staticmethod
    def _totals(rows):
        return {
            'spent':sum(r['actual'] or 0 for r in rows if r['status']=='settled')/1e6,
            'reserved':sum(r['reserved'] for r in rows if r['status']=='reserved')/1e6,
            'unknown':sum(r['reserved'] for r in rows if r['status']=='unknown')/1e6,
        }

    def list(self):
        with self.read() as db:
            ids = [r[0] for r in db.execute('SELECT id FROM projects ORDER BY created_at DESC')]
        return [self.get(pid,False) for pid in ids]

    def budget(self):
        with self.read() as db:
            rows = db.execute('SELECT * FROM expenses UNION ALL SELECT * FROM archived_expenses').fetchall()
        return {'unit':'USD','basis':'Claude CLI API 标价估算；实际账单未对账',**self._totals(rows)}

    @staticmethod
    def check_rules(db, project):
        from .project_plan import outdated
        if outdated(db, json.loads(project['spec'])['proposal'].get('contest') or {}):
            raise FlowError('RULES_CHANGED', '赛事原文或核对结果已变更，请更新构想并复核当前方案。')

    def approve(self,pid,revision,spec_hash):
        with self.tx() as db:
            p=self._project(db,pid,revision)
            if p['phase']!='draft' or spec_hash!=p['spec_hash']:
                raise FlowError('APPROVAL_MISMATCH','方案或阶段已变化，请重新查看。')
            self.check_rules(db, p)
            db.execute('UPDATE projects SET approved_hash=? WHERE id=?',(spec_hash,pid))
            self._phase(db,pid,'approved')
            self.event(db,pid,'approved','已批准本方案和研发预算；未授权报名或投稿。',{'spec_hash':spec_hash})
        return self.get(pid)

    def start(self,pid,revision):
        with self.tx() as db:
            from .p0_workflow import block_legacy
            block_legacy(db,pid)
            from .external_agent import block_pending
            block_pending(self)
            p=self._project(db,pid)
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='p0_release'").fetchone() and db.execute("SELECT 1 FROM p0_release s JOIN p0_runs r ON r.id=s.run WHERE s.pid=? AND r.revision=? AND r.spec=? AND r.state='accepted' AND ?='approved'",(pid,p['revision'],p['spec_hash'],p['phase'])).fetchone():
                raise FlowError('RELEASE_SELECTED','当前已选择多文件交付版本；若改用旧版执行器，请先更新构想并重新审核。')
            j=db.execute('SELECT * FROM jobs WHERE project_id=?',(pid,)).fetchone()
            if j and j['status'] in ('queued','running'):
                return self.get(pid)  # idempotent: no new operation even with a stale revision
            self._project(db,pid,revision)
            if p['approved_hash']!=p['spec_hash'] or p['phase'] not in ('approved','blocked'):
                raise FlowError('PHASE','请先审核当前方案；此阶段不能启动研发。')
            self.check_rules(db, p)
            unknown=db.execute("SELECT 1 FROM expenses WHERE project_id=? AND status='unknown'",(pid,)).fetchone()
            if unknown:
                raise FlowError('COST_UNKNOWN','上次调用费用尚未对账，已保留记录；不能自动重复收费。')
            if j:
                db.execute("UPDATE jobs SET status='queued',owner=NULL,lease_until=NULL,cancel_requested=0 WHERE id=?",(j['id'],))
            else:
                db.execute('INSERT INTO jobs(id,project_id,status,stage) VALUES(?,?,?,?)',(str(uuid.uuid4()),pid,'queued','generate'))
            self._phase(db,pid,'queued')
            self.event(db,pid,'queued','任务已排队，将自动生成、独立验证并在预算内修复。')
        return self.get(pid)

    def cancel(self,pid,revision):
        with self.tx() as db:
            self._project(db,pid,revision)
            j=db.execute('SELECT * FROM jobs WHERE project_id=?',(pid,)).fetchone()
            if not j or j['status'] not in ('queued','running'):
                raise FlowError('PHASE','当前没有可取消的执行任务。')
            db.execute('UPDATE jobs SET cancel_requested=1 WHERE id=?',(j['id'],))
            if j['status']=='queued':
                db.execute("UPDATE jobs SET status='cancelled' WHERE id=?",(j['id'],))
                self._phase(db,pid,'cancelled')
            else:
                db.execute('UPDATE projects SET revision=revision+1,updated_at=? WHERE id=?',(now(),pid))
            self.event(db,pid,'cancel_requested','已请求停止；正在进行的调用会先保存结果与费用，不会继续下一轮。')
        return self.get(pid)

    def claim(self,owner,lease=30):
        with self.tx() as db:
            j=db.execute("SELECT * FROM jobs WHERE status='queued' OR (status='running' AND lease_until<?) ORDER BY rowid LIMIT 1",(time.time(),)).fetchone()
            if not j:
                return None
            if j['cancel_requested'] and j['status']=='queued':
                return None
            db.execute("UPDATE jobs SET status='running',owner=?,lease_until=? WHERE id=?",(owner,time.time()+lease,j['id']))
            if j['status']=='running':
                self.event(db,j['project_id'],'recovered','执行租约到期，核对已有结果后继续；不会直接重发模型请求。')
            return dict(db.execute('SELECT * FROM jobs WHERE id=?',(j['id'],)).fetchone())

    def heartbeat(self,jid,owner,lease=30):
        with self.tx() as db:
            self._owned(db,jid,owner)
            db.execute('UPDATE jobs SET lease_until=? WHERE id=?',(time.time()+lease,jid))

    def job(self,jid,owner):
        with self.read() as db:
            return dict(self._owned(db,jid,owner))

    def attempt(self,aid):
        with self.read() as db:
            r=db.execute('SELECT * FROM attempts WHERE id=?',(aid,)).fetchone()
        return dict(r) if r else None

    def reserve(self,jid,owner,amount=1_000_000):
        with self.tx() as db:
            j=self._owned(db,jid,owner);pid=j['project_id'];p=self._project(db,pid)
            if j['cancel_requested']:
                raise FlowError('CANCELLED','已取消。')
            n=db.execute('SELECT COUNT(*) FROM attempts WHERE project_id=?',(pid,)).fetchone()[0]
            spec_obj = json.loads(p['spec'])
            max_attempts = int(spec_obj.get('max_attempts') or 3)
            if n >= max_attempts:
                raise FlowError('REPAIR_LIMIT', f'{max_attempts} 轮生成/修复额度均已使用，请查看验证证据或提交新修订意见。')
            rows=db.execute('SELECT * FROM expenses WHERE project_id=?',(pid,)).fetchall()
            used=sum(r['actual'] if r['status']=='settled' else r['reserved'] for r in rows)
            if any(r['status']=='unknown' for r in rows):
                raise FlowError('COST_UNKNOWN','有待对账费用，停止新的收费调用。')
            if used+amount>p['budget']:
                raise FlowError('BUDGET_EXHAUSTED','剩余预算不足以预留下一次调用，已保留产物与记录。')
            aid=str(uuid.uuid4());response=f'projects/{pid}/attempts/{aid}/model-response.json'
            db.execute('INSERT INTO attempts(id,project_id,number,status,created_at,response_path) VALUES(?,?,?,?,?,?)',
                       (aid,pid,n+1,'generating',now(),response))
            db.execute('INSERT INTO expenses VALUES(?,?,?,?,?)',(aid,pid,amount,None,'reserved'))
            db.execute("UPDATE jobs SET attempt_id=?,stage='generate' WHERE id=?",(aid,jid))
            self._phase(db,pid,'generating')
            self.event(db,pid,'generation_started',f'开始第 {n+1} 轮生成，已预留 {amount/1e6:g} USD。',{'attempt_id':aid})
            return dict(db.execute('SELECT * FROM attempts WHERE id=?',(aid,)).fetchone())

    def settle(self,jid,owner,aid,actual,model):
        with self.tx() as db:
            j=self._owned(db,jid,owner)
            if j['attempt_id']!=aid:raise FlowError('LEASE_LOST','尝试版本不匹配。')
            exp=db.execute('SELECT * FROM expenses WHERE attempt_id=?',(aid,)).fetchone()
            if exp['status']=='settled':return
            db.execute("UPDATE expenses SET actual=?,status='settled' WHERE attempt_id=?",(money(actual),aid))
            db.execute('UPDATE attempts SET cost=?,model=? WHERE id=?',(money(actual),model,aid))
            self.event(db,j['project_id'],'cost_recorded','模型返回费用估算已记录。',{'attempt_id':aid,'cost_usd':actual,'basis':'CLI API list-price estimate'})

    def unknown(self,jid,owner,aid):
        with self.tx() as db:
            j=self._owned(db,jid,owner)
            db.execute("UPDATE expenses SET status='unknown' WHERE attempt_id=? AND status='reserved'",(aid,))
            self.event(db,j['project_id'],'cost_unknown','模型请求结果或费用未知；保留预留额度，禁止自动再次生成。',{'attempt_id':aid})

    def stage(self,jid,owner,stage,status=None):
        with self.tx() as db:
            j=self._owned(db,jid,owner)
            db.execute('UPDATE jobs SET stage=? WHERE id=?',(stage,jid))
            if status and j['attempt_id']:
                db.execute('UPDATE attempts SET status=? WHERE id=?',(status,j['attempt_id']))
            self._phase(db,j['project_id'],'verifying' if stage in ('verify','package') else 'generating')
            self.event(db,j['project_id'],stage,{'verify':'源码已保存，开始独立浏览器验证。','package':'检查通过，生成固定版本交付包。','generate':'准备下一轮针对失败的修复。'}[stage])

    def reconcile_response(self,pid,revision,aid,cost,model):
        actual=money(cost)
        with self.tx() as db:
            p=self._project(db,pid,revision)
            j=db.execute('SELECT * FROM jobs WHERE project_id=?',(pid,)).fetchone()
            expense=db.execute('SELECT * FROM expenses WHERE attempt_id=? AND project_id=?',(aid,pid)).fetchone()
            if p['phase'] not in ('blocked','cancelled') or not j or j['status'] not in ('blocked','cancelled') or j['attempt_id']!=aid or not expense or expense['status']!='unknown':
                raise FlowError('RECONCILE_STATE','当前没有可核对的已停止调用。')
            db.execute("UPDATE expenses SET actual=?,status='settled' WHERE attempt_id=?",(actual,aid))
            db.execute('UPDATE attempts SET cost=?,model=? WHERE id=?',(actual,model,aid))
            db.execute('UPDATE projects SET revision=revision+1,updated_at=?,last_error=? WHERE id=?',
                       (now(),'已找到完整响应并补记费用，可恢复后续验证。' if p['phase']=='blocked' else p['last_error'],pid))
            self.event(db,pid,'response_reconciled','已核对迟到的完整模型响应；没有发起新的模型调用。',{'attempt_id':aid,'cost_usd':cost})
        return self.get(pid)

    def validation(self,jid,owner,aid,result):
        with self.tx() as db:
            j=self._owned(db,jid,owner)
            db.execute('UPDATE attempts SET validation=?,status=?,error=? WHERE id=?',
                       (encoded(result),'passed' if result['passed'] else 'failed',None if result['passed'] else '独立验证未通过',aid))
            self.event(db,j['project_id'],'validated','独立验证通过。' if result['passed'] else '独立验证发现问题，将在剩余预算内修复。',{'attempt_id':aid,'passed':result['passed']})

    def failure(self,jid,owner,message,aid=None):
        with self.tx() as db:
            j=self._owned(db,jid,owner)
            if aid:db.execute("UPDATE attempts SET status='failed',error=? WHERE id=?",(message,aid))
            self.event(db,j['project_id'],'attempt_failed',message,{'attempt_id':aid})

    def finish(self,jid,owner,phase,error=None,artifact=None):
        with self.tx() as db:
            j=self._owned(db,jid,owner)
            if artifact and j['cancel_requested']:
                phase,artifact='cancelled',None
            status={'ready':'done','blocked':'blocked','cancelled':'cancelled'}[phase]
            db.execute('UPDATE jobs SET status=?,owner=NULL,lease_until=NULL WHERE id=?',(status,jid))
            self._phase(db,j['project_id'],phase,error)
            if artifact:
                db.execute('UPDATE projects SET artifact=? WHERE id=?',(encoded(artifact),j['project_id']))
            self.event(db,j['project_id'],phase,error or {'ready':'交付包已完成，等待你试用和总审。','cancelled':'任务已停止，已发生费用和证据保留。','blocked':'任务已暂停。'}[phase])

    def accept(self,pid,revision,manifest_hash):
        with self.tx() as db:
            p=self._project(db,pid,revision)
            a=json.loads(p['artifact']) if p['artifact'] else None
            if p['phase']!='ready' or not a or a['manifest_hash']!=manifest_hash:
                raise FlowError('APPROVAL_MISMATCH','交付版本不匹配，请重新查看。')
            if p['kind'] == 'contest-web-app-v1':
                r = db.execute('SELECT report FROM work_rechecks WHERE attempt_id=? AND spec_hash=?',
                               (a['attempt_id'], p['spec_hash'])).fetchone()
                report = json.loads(r[0]) if r else a.get('validation') or {}
                if report.get('acceptance_version') != 2 or report.get('passed') is not True:
                    raise FlowError('BUSINESS_CHECKS', '请先复核此版本并修复未通过的业务检查。')
            db.execute('UPDATE projects SET accepted_hash=? WHERE id=?',(manifest_hash,pid))
            self._phase(db,pid,'accepted')
            self.event(db,pid,'accepted','已接受此交付版本；尚未向赛事网站投稿。',{'manifest_hash':manifest_hash})
        return self.get(pid)

    def revise(self, pid, revision, instruction):
        if not isinstance(instruction, str) or not instruction.strip() or len(instruction.strip()) > 1000:
            raise FlowError('INVALID_INPUT', '请填写 1—1000 字的具体修改意见。', 400)
        note = instruction.strip()
        with self.tx() as db:
            from .p0_workflow import block_legacy
            block_legacy(db,pid)
            from .external_agent import block_pending
            block_pending(self,pid)
            p = self._project(db, pid, revision)
            if p['phase'] not in ('ready', 'accepted', 'blocked'):
                raise FlowError('PHASE', '当前阶段无法提交增量修订，请等待当前任务完成或先立项。')
            unknown = db.execute("SELECT 1 FROM expenses WHERE project_id=? AND status='unknown'", (pid,)).fetchone()
            if unknown:
                raise FlowError('COST_UNKNOWN', '存在未对账的模型调用费用，对账前不能继续迭代。')
            spec_obj = json.loads(p['spec'])
            revs = list(spec_obj.get('revisions') or [])
            if len(revs) >= 5:
                raise FlowError('REVISION_LIMIT', '单个项目最多支持 5 次审阅修订，建议新建版本继续。')
            revs.append(note)
            spec_obj['revisions'] = revs
            used_attempts = db.execute('SELECT COUNT(*) FROM attempts WHERE project_id=?', (pid,)).fetchone()[0]
            spec_obj['max_attempts'] = min(12, max(int(spec_obj.get('max_attempts') or 3), used_attempts + 2))
            new_spec = encoded(spec_obj)
            new_hash = digest(spec_obj)
            db.execute(
                'UPDATE projects SET spec=?, spec_hash=?, approved_hash=?, accepted_hash=NULL WHERE id=?',
                (new_spec, new_hash, new_hash, pid),
            )
            j = db.execute('SELECT * FROM jobs WHERE project_id=?', (pid,)).fetchone()
            if j:
                db.execute("UPDATE jobs SET status='queued', stage='generate', owner=NULL, lease_until=NULL, cancel_requested=0 WHERE id=?", (j['id'],))
            else:
                db.execute('INSERT INTO jobs(id,project_id,status,stage) VALUES(?,?,?,?)', (str(uuid.uuid4()), pid, 'queued', 'generate'))
            self._phase(db, pid, 'queued')
            self.event(db, pid, 'revision_requested', f'已提交总审修改意见，进入增量迭代：{note[:80]}', {'instruction': note})
        return self.get(pid)
