"""SQLite backend for compiled Business IR v2. Only compiler-generated identifiers enter SQL."""
from contextlib import contextmanager, closing
import json
import os
import sqlite3
import tempfile

import saitu_auth as auth
from saitu_business import Invalid, validated


class Conflict(Invalid):
    pass


def key(value):
    if not isinstance(value, str) or not value.strip() or len(value)>128 or '\0' in value:
        raise Invalid('无效的记录或请求编号')
    return value


def _column(col, field):
    kind = {'integer':'INTEGER','boolean':'INTEGER','number':'REAL'}.get(field['type'], 'TEXT')
    return f"{col} {kind}" + (' NOT NULL' if field['required'] else '')


class SQLiteStore:
    """One database per app. Open a new connection for each request and reject stale binaries."""
    def __init__(self, design, tables, revision, filename=None, *, migrate=False, legacy_owners=None):
        self.design, self.tables, self.revision = design, tables, revision
        self.entities = {e['name']:e for e in design['entities']}
        self.filename = filename or os.getenv('SAITU_APP_DB') or os.path.join(
            tempfile.gettempdir(), 'app-' + revision[:16] + '.sqlite3')
        with self.transaction(install=True) as db:
            db.execute('CREATE TABLE IF NOT EXISTS ir_version (id INTEGER PRIMARY KEY, revision TEXT, design TEXT)')
            old = db.execute('SELECT revision,design FROM ir_version WHERE id=1').fetchone()
            if old and old[0]==revision:
                return
            if old and not migrate:
                raise Conflict('数据库版本不一致，请备份并显式升级')
            auth.install(db)
            db.execute('CREATE TABLE IF NOT EXISTS ir_audit (ts INTEGER, actor TEXT, op TEXT, entity TEXT, status INTEGER)')
            db.execute('CREATE INDEX IF NOT EXISTS ix_audit_identity ON ir_audit(actor,ts)')
            db.execute('CREATE TABLE IF NOT EXISTS ir_requests (actor TEXT, rid TEXT, fingerprint TEXT, '
                       'status INTEGER, response TEXT, PRIMARY KEY(actor,rid))')
            self._install(db, json.loads(old[1]) if old else None)
            if old:
                db.execute('DELETE FROM auth_sessions')
            elif db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='documents'").fetchone():
                if not migrate:
                    raise Conflict('发现旧版文档，请在副本上显式导入')
                self._import(db, legacy_owners or {})
            db.execute('INSERT OR REPLACE INTO ir_version VALUES (1,?,?)',
                       (revision,json.dumps(design,sort_keys=True,ensure_ascii=False)))

    @contextmanager
    def transaction(self, *, install=False, write=True):
        with closing(sqlite3.connect(self.filename, timeout=5, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            try:
                if not install and db.execute('SELECT revision FROM ir_version WHERE id=1').fetchone()[0]!=self.revision:
                    raise Conflict('请重新启动与数据库同版的应用')
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def _install(self, db, old):
        prior = {e['name']:e for e in old['entities']} if old else {}
        if prior.keys()-self.entities.keys():
            raise Conflict('不自动删除或重命名实体')
        if old:
            def edges(d):
                return {(r['from'],r['to'],r['cardinality'],r.get('required',False))
                        for r in d['relations'] if r['to'] in prior}
            if edges(old)!=edges(self.design):
                raise Conflict('已有关系变更需要专用迁移')
        for name, e in self.entities.items():
            t = self.tables[name]
            table, cols = t['table'], t['columns']
            fields = {f['name']:f for f in e['fields']}
            if name in prior:
                before = {f['name']:f for f in prior[name]['fields']}
                if any(fields.get(k)!=v for k,v in before.items()):
                    raise Conflict('已有字段变更需要专用迁移')
                states = {e['initial'], *(a['target'] for a in e['transitions'])}
                if any(r[0] not in states for r in db.execute(f'SELECT DISTINCT state FROM {table}')):
                    raise Conflict('新设计不包含已有状态')
                for k in fields.keys()-before.keys():
                    if fields[k]['required']:
                        raise Conflict('新增必填列需要显式回填')
                    db.execute(f'ALTER TABLE {table} ADD COLUMN ' + _column(cols[k],fields[k]))
            else:
                parts = ['id TEXT PRIMARY KEY NOT NULL','owner_id TEXT NOT NULL','state TEXT NOT NULL',
                         'version INTEGER NOT NULL CHECK(version>=1)']
                parts.extend(_column(cols[k],f) for k,f in fields.items())
                for parent,r in t['parents'].items():
                    target = self.tables[parent]['table']
                    if r['kind']!='N:M':
                        parts.append(f"{r['key']} TEXT REFERENCES {target}(id)" + (' NOT NULL' if r['required'] else ''))
                db.execute(f"CREATE TABLE {table} ({','.join(parts)})")
                db.execute(f'CREATE INDEX ix_{table}_owner ON {table}(owner_id,state)')
                for parent,r in t['parents'].items():
                    target, ref = self.tables[parent]['table'], r['key']
                    if r['kind']=='N:M':
                        db.execute(f'CREATE TABLE {ref} (child TEXT NOT NULL REFERENCES {table}(id), '
                                   f'parent TEXT NOT NULL REFERENCES {target}(id), PRIMARY KEY(child,parent))')
                        db.execute(f'CREATE INDEX ix_{ref} ON {ref}(parent,child)')
                    else:
                        unique = 'UNIQUE' if r['kind']=='1:1' else ''
                        db.execute(f'CREATE {unique} INDEX ix_{ref} ON {table}({ref})')
            for k,f in fields.items():
                if f.get('unique') or f.get('index'):
                    unique = 'UNIQUE' if f.get('unique') else ''
                    db.execute(f'CREATE {unique} INDEX IF NOT EXISTS ix_{table}_{cols[k]} ON {table}({cols[k]})')

    def _import(self, db, owners):
        entries = db.execute('SELECT id,value FROM documents').fetchall()
        if len(entries)>1 or entries and entries[0][0]!=1:
            raise Conflict('无法识别旧文档编号')
        def distinct(pairs):
            if len(pairs)!=len(dict(pairs)):
                raise Conflict('旧数据包含重复键，请先核对')
            return dict(pairs)
        doc = json.loads(entries[0][1],object_pairs_hook=distinct) if entries else {}
        if not isinstance(doc,dict) or doc.keys()-self.entities.keys():
            raise Conflict('旧文档包含未映射的实体')
        for name, rows in doc.items():
            e = self.entities[name]
            if not isinstance(rows,dict):
                raise Conflict('仅支持 V1 Repository 文档')
            for rid, item in rows.items():
                if not isinstance(item,dict) or key(rid)!=item.get('id'):
                    raise Conflict('旧记录编号不一致')
                old = dict(item)
                owner = key(old.pop('owner_id', None))
                state, version = old.pop('state',None), old.pop('version',None)
                if (state not in {e['initial'],*(a['target'] for a in e['transitions'])}
                        or type(version) is not int or not 1<=version<=9007199254740991):
                    raise Conflict('旧状态或版本不兼容')
                old.pop('id')
                # Never infer identity by username. Unmapped historical IDs are kept verbatim.
                self.insert(db, name, dict(id=rid, owner_id=key(owners.get(owner,owner)), state=state,
                                          version=version, **validated(e['fields'],old)), {})
        # Prevent a legacy writer from silently diverging after cutover.
        for op in ('INSERT','UPDATE','DELETE'):
            db.execute(f"CREATE TRIGGER ir_lock_{op} BEFORE {op} ON documents BEGIN "
                       "SELECT RAISE(ABORT,'legacy store archived'); END")

    def insert(self, db, name, row, links):
        t = self.tables[name]
        if any(r['required'] and p not in links for p,r in t['parents'].items()):
            raise Invalid('缺少必填的关联编号')
        data = {k:row[k] for k in ('id','owner_id','state','version')}
        data.update({c:row[k] for k,c in t['columns'].items() if k in row})
        for parent, ids in links.items():
            r = t['parents'][parent]
            if r['kind']!='N:M':
                data[r['key']] = ids
        db.execute(f"INSERT INTO {t['table']} ({','.join(data)}) VALUES ({','.join('?' for _ in data)})",
                   tuple(data.values()))
        for parent, ids in links.items():
            r = t['parents'][parent]
            if r['kind']=='N:M':
                db.executemany(f"INSERT INTO {r['key']} VALUES (?,?)", [(row['id'],rid) for rid in ids])

    def decode(self, name, item):
        t = self.tables[name]
        row = {k:item[k] for k in ('id','owner_id','state','version')}
        for f in self.entities[name]['fields']:
            v = item[t['columns'][f['name']]]
            if v is not None:
                row[f['name']] = bool(v) if f['type']=='boolean' else v
        row['_links'] = {p:item[r['key']] for p,r in t['parents'].items()
                         if r['kind']!='N:M' and item[r['key']] is not None}
        return row

    def fetch(self, db, name, rid):
        row = db.execute(f"SELECT * FROM {self.tables[name]['table']} WHERE id=?", (key(rid),)).fetchone()
        if row is None:
            raise PermissionError()
        return self.decode(name, row)

    def update(self, db, name, row, before):
        t = self.tables[name]
        changes = {'state':row['state'],'version':before['version']+1}
        changes.update({c:row[k] for k,c in t['columns'].items() if k in row})
        cols = ','.join(k+'=?' for k in changes)
        count = db.execute(f"UPDATE {t['table']} SET {cols} WHERE id=? AND version=? AND state=?",
                           (*changes.values(),row['id'],before['version'],before['state'])).rowcount
        if count!=1:
            raise Conflict('记录版本已变化')
        row['version'] = changes['version']

    def aggregate(self, db, parent, rid, child, field=None):
        t = self.tables[child]
        expr = f"SUM({t['columns'][field]})" if field else 'COUNT(*)'
        ref = t['parents'][parent]['key']
        return db.execute(f"SELECT {expr} FROM {t['table']} WHERE {ref}=?", (rid,)).fetchone()[0] or 0

    def query(self, db, name, payload, owner, visible, parent_scopes):
        t = self.tables[name]
        cols = {k:t['columns'][k] for k in visible}
        cols.update(id='id', state='state', version='version')
        limit, offset = payload.get('limit',50), payload.get('offset',0)
        sort, descending = payload.get('sort','id'), payload.get('descending',False)
        filters, search = payload.get('filters',{}), payload.get('search','')
        if (type(limit)!=int or not 1<=limit<=200 or type(offset)!=int or not 0<=offset<=10**9
                or not isinstance(sort,str) or sort not in cols or type(descending)!=bool
                or not isinstance(filters,dict) or filters.keys()-cols.keys()
                or not isinstance(search,str) or len(search)>500):
            raise Invalid('查询字段或范围无效')
        clauses, params = [], []
        if owner:
            clauses.append('owner_id=?')
            params.append(owner)
        for k,v in filters.items():
            if not isinstance(v,(str,int,float)) or (type(v)==int and abs(v)>9007199254740991):
                raise Invalid('筛选值无效')
            clauses.append(cols[k]+'=?')
            params.append(v)
        if search:
            clauses.append('('+' OR '.join(f'instr(lower({c}),lower(?))>0' for c in cols.values())+')')
            params.extend([search]*len(cols))
        for parent, rid in payload.get('related',{}).items():
            r = t['parents'][parent]
            ref = r['key']
            clauses.append(f'id IN (SELECT child FROM {ref} WHERE parent=?)' if r['kind']=='N:M' else ref+'=?')
            params.append(rid)
        base = f" FROM {t['table']}" + (' WHERE '+' AND '.join(clauses) if clauses else '')
        total = db.execute('SELECT COUNT(*)'+base, params).fetchone()[0]
        order = cols[sort]+(' DESC' if descending else ' ASC')+', id'
        rows = db.execute('SELECT *'+base+' ORDER BY '+order+' LIMIT ? OFFSET ?', (*params,limit,offset))
        items = [{k:v for k,v in self.decode(name,item).items() if k in cols} for item in rows]
        page = {item['id']:item for item in items}
        for parent, parent_owner in parent_scopes.items():
            if not page:
                break
            target, r = self.tables[parent]['table'], t['parents'][parent]
            many = r['kind']=='N:M'
            source, child, ref = (r['key'],'child','parent') if many else (t['table'],'id',r['key'])
            sql = (f'SELECT s.{child},p.id FROM {source} s JOIN {target} p ON p.id=s.{ref} '
                   f'WHERE s.{child} IN (' + ','.join('?' for _ in page) + ')')
            values = list(page)
            if parent_owner:
                sql += ' AND p.owner_id=?'
                values.append(parent_owner)
            for rid,pid in db.execute(sql+' ORDER BY p.id',values):
                links = page[rid].setdefault('_links',{})
                if many:
                    links.setdefault(parent,[]).append(pid)
                else:
                    links[parent] = pid
        return dict(items=items,total=total,offset=offset)
