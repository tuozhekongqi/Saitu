"""Approval-bound DAG -> existing P0 execution bridge.
Only explicitly bound development tasks may auto-queue; P0 owns execution leases.
"""
import json
import time
from .store import FlowError, encoded


class PlanExecution:
    def __init__(self, plans, workflow):
        self.plans = plans
        self.workflow = workflow
        self.store = plans.store

    def bind(self, pid, plan_id, task_id, run_id, basis):
        """Explicit operator authorization; dependencies are checked at dispatch."""
        with self.store.tx() as db:
            p = self.plans._plan(db, plan_id)
            self.plans._current(db, p)
            if p['pid'] != pid:
                raise FlowError('PLAN_BINDING', '任务计划与项目不一致。')
            r = self.workflow._row(db, pid, run_id)
            self.workflow._current(db, r)
            if r['basis'] != basis:
                raise FlowError('APPROVAL_MISMATCH', '合同版本不一致。')
            n = next((n for n in json.loads(p['nodes']) if n['id'] == task_id), None)
            t = db.execute('SELECT state FROM v06_tasks WHERE plan=? AND id=?', (plan_id, task_id)).fetchone()
            if not n or n['kind'] != 'development' or not t:
                raise FlowError('PLAN_BINDING', '只允许绑定研发节点。')
            old = db.execute('SELECT run,basis FROM v07_plan_runs WHERE plan=? AND task=?', (plan_id, task_id)).fetchone()
            if old:
                if old['run'] != run_id or old['basis'] != basis:
                    raise FlowError('PLAN_BINDING', '任务已有合同绑定。')
            else:
                if t['state'] != 'pending' or r['state'] != 'prepared':
                    raise FlowError('PHASE', '只能绑定未执行的任务和待启动合同。')
                if db.execute('SELECT 1 FROM v07_plan_runs WHERE run=?', (run_id,)).fetchone():
                    raise FlowError('PLAN_BINDING', '合同已被其他任务绑定。')
                db.execute('INSERT INTO v07_plan_runs VALUES(?,?,?,?)', (plan_id,task_id,run_id,basis))
                self.workflow._event(db,run_id,'plan_bound',{'plan':plan_id,'task':task_id})
        return self.plans.get(plan_id)

    def tick(self):
        """No model call here; queue/reconcile each binding within a DB transaction."""
        with self.store.tx() as db:
            db.execute("UPDATE v06_tasks SET state='uncertain',result=? WHERE state='running' AND expiry IS NOT NULL AND expiry<=?", (encoded({'evidence':'手动任务租约已失效，核对副作用后再处理。'}),time.time()))
            keys = [(r['plan'],r['task']) for r in db.execute("SELECT b.plan,b.task FROM v07_plan_runs b JOIN v06_tasks t ON t.plan=b.plan AND t.id=b.task WHERE t.state IN ('pending','running') ORDER BY b.rowid")]
        changes=[]
        for plan_id,task_id in keys:
            with self.store.tx() as db:
                b = db.execute('SELECT * FROM v07_plan_runs WHERE plan=? AND task=?',(plan_id,task_id)).fetchone()
                p = self.plans._plan(db,plan_id)
                t = db.execute('SELECT state FROM v06_tasks WHERE plan=? AND id=?',(plan_id,task_id)).fetchone()
                if not b or not t or t['state'] not in ('pending','running'): continue
                def update(state, reason, **evidence):
                    db.execute('UPDATE v06_tasks SET state=?,result=?,owner=NULL,fence=NULL,expiry=NULL WHERE plan=? AND id=?',(state,encoded({'evidence':reason,'run':b['run'],**evidence}),plan_id,task_id))
                    changes.append({'plan':plan_id,'task':task_id,'state':state})
                try:
                    self.plans._current(db,p)
                    r = self.workflow._row(db,p['pid'],b['run'])
                    self.workflow._current(db,r)
                except FlowError:
                    update('uncertain','项目或审批已变化；检查历史研发与费用。');continue
                if r['basis'] != b['basis']:
                    update('uncertain','合同哈希变化。');continue
                if r['state'] in ('ready','accepted'):
                    try:
                        self.workflow._archive(r)
                        result=json.loads(r['result'])
                        if result['evidence']['contract_hash'] != b['basis'] or not result['evidence']['acceptance']['passed']:
                            raise ValueError('invalid acceptance')
                    except (FlowError,ValueError,TypeError,KeyError):
                        update('failed','验收证据或归档校验失败。');continue
                    update('reported','P0 独立验收及归档校验已通过；正式交付仍需总审。',archive_sha256=result['archive_sha256']);continue
                if r['state'] in ('blocked','cancelled'):
                    update('failed','研发未通过或已停止。',run_state=r['state']);continue
                if r['state'] in ('queued','running','cancelling'):
                    if t['state'] != 'running': update('running','由 P0 执行器持有执行租约。')
                    continue
                if r['state'] != 'prepared' or t['state'] != 'pending':
                    update('uncertain','任务与合同状态不一致。');continue
                n = next(n for n in json.loads(p['nodes']) if n['id']==task_id)
                states={x['id']:x['state'] for x in db.execute('SELECT id,state FROM v06_tasks WHERE plan=?',(plan_id,))}
                if any(states[d] in ('failed','uncertain') for d in n['depends_on']):
                    update('failed','前置任务未通过。');continue
                if not all(states[d]=='reported' for d in n['depends_on']): continue
                try:
                    # A previously reported automated prerequisite must still have intact evidence.
                    for dep in n['depends_on']:
                        parent=db.execute('SELECT run,basis FROM v07_plan_runs WHERE plan=? AND task=?',(plan_id,dep)).fetchone()
                        if parent:
                            prior=self.workflow._row(db,p['pid'],parent['run'])
                            self.workflow._current(db,prior)
                            if prior['state'] not in ('ready','accepted') or prior['basis']!=parent['basis']:
                                raise FlowError('INTEGRITY','前置研发版本不再有效。')
                            self.workflow._archive(prior)
                    self.workflow._start_locked(db,p['pid'],r['id'],b['basis'],managed=True)
                except FlowError as exc:
                    if exc.code in ('BUSY','COST_UNKNOWN','EXTERNAL_PENDING'):
                        db.execute('UPDATE v06_tasks SET result=? WHERE plan=? AND id=?',(encoded({'evidence':str(exc),'run':b['run'],'waiting':exc.code}),plan_id,task_id))
                        continue
                    update('failed',str(exc));continue
                update('running','依赖已满足，研发合同已入队。')
        return changes
