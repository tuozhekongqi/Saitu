"""Portable primitives for generated applications. No framework or network dependencies."""
import csv
from datetime import date
import io
import math
import re


class Invalid(ValueError):
    """A field or command violates the project specification."""


def require(actor, allowed, *, owner=None):
    """actor must come from a verified session. Never pass a client-provided role or identity."""
    if (not isinstance(actor, dict) or not isinstance(actor.get('id'), str) or not actor['id'].strip()
            or not isinstance(allowed, (list, tuple, set, frozenset))
            or not isinstance(actor.get('role'), str) or not actor['role'].strip()
            or actor['role'] not in allowed or (owner is not None and actor['id'] != owner)):
        raise PermissionError('未获授权')


def validated(fields, data, *, partial=False):
    """Return only declared scalar fields. Never mass-assign a state, owner or revision."""
    if not isinstance(data, dict) or set(data) - {f['name'] for f in fields}:
        raise Invalid('包含未定义字段')
    result = {}
    for f in fields:
        name, kind = f['name'], f['type']
        if name not in data:
            if f['required'] and not partial:
                raise Invalid('缺少字段 ' + f['label'])
            continue
        value = data[name]
        if kind == 'boolean':
            ok = type(value) is bool
        elif kind == 'integer':
            ok = type(value) is int and abs(value) <= 9007199254740991
        elif kind == 'number':
            ok = ((type(value) is float and math.isfinite(value)) or
                  (type(value) is int and abs(value) <= 9007199254740991))
        else:
            ok = isinstance(value, str) and len(value) <= 16000 and (not f['required'] or bool(value.strip()))
            if ok and kind == 'date':
                try:
                    ok = date.fromisoformat(value).isoformat() == value
                except ValueError:
                    ok = False
            elif ok and kind == 'enum':
                ok = value in f['choices']
            elif kind != 'text':
                ok = False
        if not ok:
            raise Invalid('字段值无效 ' + f['label'])
        result[name] = value
    return result


def advance(entity, record, event, actor, version, *, guard=None):
    """Return a new record. Invoke within the same transaction as the read and write."""
    if type(version) is not int or version != record['version']:
        raise Invalid('版本已变化，请重新读取')
    edge = next((e for e in entity['transitions']
                 if e['source'] == record['state'] and e['event'] == event), None)
    if edge is None:
        raise Invalid('当前状态不允许此操作')
    require(actor, [edge['role']])
    if guard is not None and guard(record, actor) is not True:
        raise Invalid('业务前置条件未满足')
    return dict(record, state=edge['target'], version=version+1)


def _cell(value):
    if type(value) in (int, float):
        return value
    value = str(value)
    if re.match(r'^[\s\ufeff]*[=+\-@＝＋－＠]', value) or value.startswith(('\r','\n','\t')):
        return "'" + value
    return value


def export_csv(fields, rows, columns):
    """Explicit column order, quoting and privacy redaction. Pass already authorized rows."""
    table = {f['name']:f for f in fields}
    if not columns or len(set(columns)) != len(columns) or set(columns) - table.keys():
        raise Invalid('导出列无效')
    buf = io.StringIO(newline='')
    writer = csv.writer(buf, quoting=csv.QUOTE_ALL)
    writer.writerow([_cell(table[k]['label']) for k in columns])
    for row in rows:
        writer.writerow(['***' if table[k]['private'] else _cell(row.get(k, '')) for k in columns])
    return buf.getvalue()


class Repository:
    """Atomic entity mutations. Custom business guards must use the same transaction."""
    def __init__(self, entity, transact, *, filename=None):
        self.entity = entity
        self.transact = transact
        self.filename = filename

    def _run(self, function, write):
        def apply(state):
            records = state.setdefault(self.entity['name'], {})
            return function(records)
        try:
            return self.transact(apply, write=write, filename=self.filename)
        except PermissionError:
            return 403, {'error':'未获授权'}
        except Invalid as e:
            return 422, {'error':str(e)}

    def create(self, key, data, actor, *, allowed):
        def insert(rows):
            require(actor, allowed)
            if not isinstance(key, str) or not key.strip() or len(key)>128:
                raise Invalid('记录编号无效')
            if key in rows:
                return 409, {'error':'已有同一编号的记录'}
            row = validated(self.entity['fields'], data)
            row.update(id=key, owner_id=actor['id'], state=self.entity['initial'], version=1)
            rows[key] = row
            return 201, dict(id=key, state=row['state'], version=1)
        return self._run(insert, True)

    def change(self, key, event, actor, version, *, guard=None):
        def update(rows):
            require(actor, [e['role'] for e in self.entity['transitions'] if e['event'] == event])
            if not isinstance(key, str) or key not in rows:
                return 404, {'error':'记录不存在'}
            old = rows[key]
            if type(version) is not int or version != old['version']:
                return 409, {'error':'版本冲突，请刷新'}
            row = advance(self.entity, old, event, actor, version, guard=guard)
            rows[key] = row
            return 200, dict(id=key, state=row['state'], version=row['version'])
        return self._run(update, True)

    def edit(self, key, changes, actor, version, *, allowed, states, own_only=True):
        """Edit declared fields only in explicitly editable states."""
        def update(rows):
            require(actor, allowed)
            if not isinstance(key, str) or key not in rows:
                return 404, {'error':'记录不存在'}
            row = rows[key]
            require(actor, allowed, owner=row['owner_id'] if own_only else None)
            if type(version) is not int or version != row['version']:
                return 409, {'error':'版本冲突，请刷新'}
            if not isinstance(states, (list, tuple, set, frozenset)) or row['state'] not in states:
                raise Invalid('当前状态禁止编辑')
            patch = validated(self.entity['fields'], changes, partial=True)
            if not patch:
                raise Invalid('没有要修改的字段')
            row.update(patch, version=version+1)
            return 200, dict(id=key, state=row['state'], version=row['version'])
        return self._run(update, True)

    def _view(self, row):
        data = {k:row[k] for k in ('id', 'state', 'version')}
        for f in self.entity['fields']:
            if f['name'] in row:
                data[f['name']] = '***' if f['private'] else row[f['name']]
        return data

    def list_page(self, actor, *, allowed, own_only=True, offset=0, limit=50):
        def page(rows):
            require(actor, allowed)
            if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 200:
                raise Invalid('分页范围无效')
            items, total = [], 0
            for row in rows.values():
                if own_only and row['owner_id'] != actor['id']:
                    continue
                if offset <= total < offset + limit:
                    items.append(self._view(row))
                total += 1
            return 200, dict(items=items, total=total, offset=offset)
        return self._run(page, False)

    def read(self, key, actor, *, allowed, own_only=True):
        def get(rows):
            require(actor, allowed)
            if not isinstance(key, str) or key not in rows:
                return 404, {'error':'记录不存在'}
            row = rows[key]
            require(actor, allowed, owner=row['owner_id'] if own_only else None)
            return 200, self._view(row)
        return self._run(get, False)
