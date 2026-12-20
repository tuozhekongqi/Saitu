"""Service boundary for a compiled project. No client-supplied actor, role, SQL or Python."""
import hashlib
import json
import math
import operator
import sqlite3
import time

import saitu_auth as auth
from saitu_business import Invalid, validated, advance
from saitu_contract import INPUTS
from saitu_sql import Conflict, key

OPS = {'+':operator.add, '-':operator.sub, '*':operator.mul, '/':operator.truediv,
       '==':operator.eq, '!=':operator.ne, '>':operator.gt, '<':operator.lt,
       '>=':operator.ge, '<=':operator.le}


def fingerprint(value):
    blob = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',',':'))
    return hashlib.sha256(blob.encode()).hexdigest()


def evaluate(store, db, name, row, steps, load):
    """A rule can mutate the command row and direct parents only. Flush each affected parent once."""
    rows, original, dirty = {name:row}, {}, set()

    def resolve(target):
        if target not in rows:
            if target not in row['_links']:
                raise Invalid('缺少规则所需的关联记录')
            parent = load(target, row['_links'][target])
            original[target] = parent
            rows[target] = dict(parent)
        return rows[target]

    def expr(x):
        if not isinstance(x,list):
            return x
        op = x[0]
        if op=='get':
            value = resolve(x[1]).get(x[2])
            if value is None:
                raise Invalid('规则引用了空字段')
            return value
        if op in ('count','sum'):
            return store.aggregate(db,name,row['id'],*x[1:])
        a = expr(x[1])
        if op=='and':
            return a and expr(x[2])
        if op=='or':
            return a or expr(x[2])
        value = OPS[op](a,expr(x[2]))
        if type(value) in (int,float) and (abs(value)>9007199254740991 or not math.isfinite(value)):
            raise Invalid('计算结果超出范围')
        return value

    def run(instructions):
        for step in instructions:
            if step[0]=='require':
                if expr(step[1]) is not True:
                    raise Invalid('业务前置条件未满足')
            elif step[0]=='when':
                if expr(step[1]):
                    run(step[2])
            else:
                _, target, field, value = step
                current = resolve(target)
                current.update(validated(store.entities[target]['fields'], {field:expr(value)}, partial=True))
                if target!=name:
                    dirty.add(target)

    run(steps)
    for target in sorted(dirty):
        store.update(db,target,rows[target],original[target])


class Application:
    def __init__(self, store):
        self.store = store
        self.policy = store.design['execution']
        self.grants = {(g['role'],g['entity']):g for g in self.policy['grants']}
        self.programs = {(p['entity'],p['event']):p['steps'] for p in self.policy['programs']}

    def provision(self, username, role, password=None):
        """Local operator only. Supplying no password changes an existing account's role."""
        if role not in self.store.design['actors']:
            raise Invalid('未声明的角色')
        with self.store.transaction() as db:
            if password is None:
                auth.set_role(db,username,role)
                uid = db.execute('SELECT id FROM auth_users WHERE username=?',(username,)).fetchone()[0]
            else:
                uid = auth.register(db,username,password,role)
            self._audit(db,uid,'provision',role,200)
            return uid

    @staticmethod
    def _audit(db, uid, op, entity, status):
        db.execute('INSERT INTO ir_audit VALUES (?,?,?,?,?)',(int(time.time()),uid,op,entity,status))

    def grant(self, actor, name, action, row=None):
        g = self.grants.get((actor['role'],name))
        if (not g or action not in g['actions'] or
                row is not None and g['scope']=='own' and row['owner_id']!=actor['id']):
            raise PermissionError()
        return g

    def visible(self, name, grant):
        return [f for f in self.store.entities[name]['fields'] if f['name'] in grant['read'] and not f['private']]

    def meta(self, actor):
        entities = []
        for name,e in self.store.entities.items():
            grant = self.grants.get((actor['role'],name))
            if not grant:
                continue
            entities.append(dict(name=name,initial=e['initial'],actions=grant['actions'],
                fields=[dict(f,required=f['required'] and 'default' not in f)
                        for f in e['fields'] if f['name'] in grant['write']],
                columns=[dict(name=f['name'],label=f['label']) for f in self.visible(name,grant)],
                parents=[dict(name=p,many=r['kind']=='N:M',required=r['required'])
                         for p,r in self.store.tables[name]['parents'].items()
                         if 'query' in self.grants.get((actor['role'],p),{}).get('actions',[])],
                transitions=[{k:t[k] for k in ('source','event','target')}
                             for t in e['transitions'] if t['role']==actor['role']]))
        return dict(role=actor['role'],entities=entities)

    def dispatch(self, op, body, token=None):
        if not isinstance(op,str) or op not in INPUTS:
            return 404, dict(code='OPERATION',error='未知操作')
        required, optional = (set(s.split()) for s in INPUTS[op])
        if not isinstance(body,dict) or required-body.keys() or body.keys()-required-optional:
            return 422, dict(code='INPUT',error='请求缺少参数或包含未声明的字段')
        name = body.get('entity','')
        if not isinstance(name,str) or len(name)>60:
            return 422, dict(code='INPUT',error='实体无效')
        try:
            with self.store.transaction() as db:
                uid = ''
                db.execute('SAVEPOINT command')
                try:
                    if op in ('login','register'):
                        uname, password = body['username'], body['password']
                        if not isinstance(uname,str):
                            raise Invalid('用户名无效')
                        uid = fingerprint(uname)
                        attempts = db.execute("SELECT COUNT(*) FROM ir_audit WHERE actor=? AND ts>? "
                                              "AND op IN ('login','register') AND status>=400",
                                              (uid,int(time.time())-60)).fetchone()[0]
                        if attempts>=6:
                            status, data = 429, dict(code='RATE',error='请稍后再试')
                        elif op=='register':
                            role = self.policy['registration']
                            if not role:
                                raise PermissionError()
                            uid = auth.register(db,uname,password,role)
                            status, data = 201, dict(id=uid)
                        else:
                            session = auth.login(db,uname,password)
                            uid = auth.actor(db,session)['id']
                            status, data = 200, dict(token=session)
                    else:
                        actor = auth.actor(db,token)
                        uid = actor['id']
                        if op=='logout':
                            auth.logout(db,token)
                            status, data = 200, dict(ok=True)
                        elif op=='meta':
                            status, data = 200, self.meta(actor)
                        else:
                            status, data = self._execute(db,op,name,body,actor)
                except PermissionError:
                    status, data = 403, dict(code='DENIED',error='账号、会话或操作权限无效')
                except (Conflict,sqlite3.IntegrityError):
                    status, data = 409, dict(code='CONFLICT',error='编号、唯一值、请求号或版本冲突')
                except Invalid as exc:
                    status, data = 422, dict(code='RULE',error=str(exc))
                except (ValueError,TypeError,ArithmeticError,RecursionError):
                    status, data = 422, dict(code='INPUT',error='请检查账号、密码、字段类型或计算值')
                if status>=400:
                    db.execute('ROLLBACK TO command')
                db.execute('RELEASE command')
                self._audit(db,uid,op,name,status)
                return status,data
        except (sqlite3.Error,Conflict):
            return 503, dict(code='STORE',error='存储暂不可用，请核对版本和数据库状态')

    def _execute(self, db, op, name, b, actor):
        store = self.store
        grant = self.grant(actor,name,op)
        entity = store.entities[name]
        parents = store.tables[name]['parents']

        def load(parent, rid):
            row = store.fetch(db,parent,rid)
            self.grant(actor,parent,'query',row)
            return row

        links = b.get('related' if op=='query' else 'links',{})
        if not isinstance(links,dict) or links.keys()-parents.keys():
            raise Invalid('未知关联')
        if op=='query':
            for parent,rid in links.items():
                load(parent,rid)
            owner = actor['id'] if grant['scope']=='own' else None
            scopes = {}
            for parent in parents:
                g = self.grants.get((actor['role'],parent))
                if g and 'query' in g['actions']:
                    scopes[parent] = actor['id'] if g['scope']=='own' else None
            return 200, store.query(db,name,b,owner,[f['name'] for f in self.visible(name,grant)],scopes)
        rid, request = key(b['id']), key(b['request_id'])
        signature = fingerprint([store.revision, actor['role'], op,b])
        prior = db.execute('SELECT fingerprint,status,response FROM ir_requests WHERE actor=? AND rid=?',
                           (actor['id'],request)).fetchone()
        if prior:
            if prior[0]!=signature:
                raise Conflict()
            return prior[1],json.loads(prior[2])
        fields = entity['fields']
        if op in ('create','edit'):
            if not isinstance(b['data'],dict) or b['data'].keys()-set(grant['write']):
                raise PermissionError()
        if op=='create':
            for parent,values in links.items():
                if parents[parent]['kind']=='N:M':
                    if not isinstance(values,list) or not 1<=len(values)<=100:
                        raise Invalid('关联编号列表无效')
                    for value in values:
                        load(parent,value)
                else:
                    load(parent,values)
            defaults = {f['name']:f['default'] for f in fields if 'default' in f}
            row = validated(fields,{**defaults,**b['data']})
            row.update(id=rid,owner_id=actor['id'],version=1,state=entity['initial'],_links=links)
            event = '@create'
        else:
            before = store.fetch(db,name,rid)
            self.grant(actor,name,op,before)
            if type(b['version'])!=int or b['version']!=before['version']:
                raise Conflict()
            if op=='edit':
                if before['state']!=entity['initial'] or not b['data']:
                    raise Invalid('仅允许在初始状态编辑非空字段')
                row = {**before,**validated(fields,b['data'],partial=True)}
                event = '@edit'
            else:
                event = key(b['event'])
                row = advance(entity,before,event,actor,b['version'])
        evaluate(store,db,name,row,self.programs.get((name,event),[]),load)
        if op=='create':
            store.insert(db,name,row,links)
        else:
            store.update(db,name,row,before)
        result = dict(id=rid,state=row['state'],version=row['version'])
        status = 201 if op=='create' else 200
        db.execute('INSERT INTO ir_requests VALUES (?,?,?,?,?)',
                   (actor['id'],request,signature,status,json.dumps(result)))
        return status,result
