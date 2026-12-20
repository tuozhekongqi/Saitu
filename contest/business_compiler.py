"""Compile validated, source-bound designs. No user strings become Python or SQL syntax."""
import hashlib
import json
import math
import re

from .business_runtime import validated

ACTIONS = {'创建':'create', '查询':'query', '编辑':'edit', '流转':'change'}
NUMERIC = {'integer', 'number'}


def _propose_program(text, entities, design):
    """Translate a complete, explicit event sentence, never a guessed fragment."""
    if '时，' not in text or len(text)>180:
        return
    trigger, body = text.split('时，', 1)
    candidates = {(e['name'],edge['event']) for e in entities.values() for edge in e['transitions']
                  if trigger==e['name']+edge['event']}
    if len(candidates)!=1:
        return
    name, event = candidates.pop()
    fields = {n:{f['name']:f for f in e['fields']} for n,e in entities.items()}
    pairs = {(r['from'],r['to']):r['cardinality'] for r in design['relations']}
    def value(raw):
        if re.fullmatch(r'-?\d{1,15}', raw):
            return int(raw)
        matches = [(n,k) for n,cols in fields.items() for k,f in cols.items()
                   if raw in (n+'.'+k,n+'.'+f['label'])]
        _require(len(matches)==1)
        return ['get',*matches[0]]
    steps = []
    try:
        for phrase in body.split('，'):
            m = re.fullmatch(r'(要求)?([^\s<>=]+?)\s*(>=|<=|==|!=|<|>|\+=|-=)\s*(\S+)', phrase.strip())
            _require(m is not None)
            a,b = value(m[2]),value(m[4])
            if m[3] in ('+=','-='):
                _require(not m[1] and isinstance(a,list))
                steps.append(['set',a[1],a[2],[m[3][0],a,b]])
            else:
                _require(m[1])
                steps.append(['require',[m[3],a,b]])
        _check_steps(name,fields,pairs,steps)
    except ValueError:
        return
    return dict(entity=name,event=event,quote=text,steps=steps)


def propose(design, clauses):
    """Only whole, affirmative sentences become grants. Missing scopes never imply global access."""
    actors = design['actors']
    entities = {e['name']:e for e in design['entities']}
    registrations, grants, ambiguous, programs = set(), {}, set(), {}
    unresolved = set()
    for text in map(str.strip, clauses):
        program = _propose_program(text, entities, design)
        if program:
            trigger = program['entity'],program['event']
            programs[trigger] = None if trigger in programs else program
        if '时，' in text and not program:
            unresolved.update((n,a['event']) for n,e in entities.items() for a in e['transitions']
                              if text.startswith(n+a['event']+'时，'))
        for role in actors:
            if text == '注册角色为' + role:
                registrations.add(role)
        m = re.fullmatch(r'(.+?)可((?:创建|查询|编辑|流转)(?:[、和](?:创建|查询|编辑|流转))*)(自己的|全部)(.+)', text)
        if not m or m[1] not in actors or m[4] not in entities:
            continue
        role, ops, scope, name = m.groups()
        key = (name, role)
        if key in grants:
            ambiguous.add(key)
            continue
        actions = list(dict.fromkeys(ACTIONS[x] for x in re.split('[、和]', ops)))
        fields = entities[name]['fields']
        grants[key] = dict(entity=name, role=role, actions=actions, scope='own' if scope=='自己的' else 'all',
                           read=[f['name'] for f in fields if not f['private']] if 'query' in actions else [],
                           write=[f['name'] for f in fields] if {'create','edit'} & set(actions) else [],
                           quote=text)
    unresolved.update(k for k,v in programs.items() if v is None)
    unresolved.update(list(programs)[24:])
    if unresolved or ambiguous or len(registrations)>1:
        for name,event in unresolved:
            for edge in entities[name]['transitions']:
                if edge['event']==event:
                    edge['role'] = ''
        design['questions'] = ['部分条件或授权有歧义，相关操作已停用。请核对执行规则与角色。',*design['questions']][:8]
    return dict(registration=next(iter(registrations)) if len(registrations)==1 else '',
                grants=[g for k,g in grants.items() if k not in ambiguous][:40],
                programs=[v for k,v in programs.items() if k not in unresolved][:24])


def _require(ok, error='可执行规则格式有误'):
    if not ok:
        raise ValueError(error)


def _unique(items, options):
    return (isinstance(items, list) and all(isinstance(i, str) and i in options for i in items)
            and len(set(items)) == len(items))


def check(design, objective):
    from .business_spec import _rows, _text
    execution = design['execution']
    _rows([execution], 'registration grants programs', 1)
    actors = design['actors']
    _require(execution['registration'] in ['', *actors], '注册角色必须已声明，留空关闭注册')
    entities = {e['name']:e for e in design['entities']}
    fields = {name:{f['name']:f for f in e['fields']} for name,e in entities.items()}
    for columns in fields.values():
        for field in columns.values():
            _require(all(type(field.get(k, False)) is bool for k in ('index','unique')), '索引标记需为布尔值')
            if 'default' in field:
                _require(not field['private'], '隐私列不设公开默认值')
                validated([field], {field['name']:field['default']})
    pairs = {}
    for rel in design['relations']:
        pair = rel['from'], rel['to']
        _require(pair not in pairs and pair[0]!=pair[1], '关系方向重复或自引用，请合并或使用独立关联实体')
        pairs[pair] = rel['cardinality']
    granted = set()
    for g in _rows(execution['grants'], 'entity role scope actions read write quote', 40):
        name, role = g['entity'], g['role']
        _require(name in entities and role in actors and (name,role) not in granted and
                 g['scope'] in ('all','own') and g['actions'] and _unique(g['actions'], ACTIONS.values())
                 and all(_unique(g[k], fields[name]) for k in ('read','write')), '授权重复或含未知角色、实体、操作或字段')
        _require(_text(g,'quote',180) in objective, '授权需引用构想原文')
        granted.add((name,role))
    used = set()
    for p in _rows(execution['programs'], 'entity event quote steps', 24):
        name, event = p['entity'], p['event']
        _require(name in entities and (name,event) not in used and _text(p,'quote',180) in objective,
                 '规则重复、实体不存在或缺少原文')
        events = [edge['event'] for edge in entities[name]['transitions']]
        _require(event in events or event in ('@create','@edit'), '找不到规则触发事件')
        _require(not {'@create','@edit'}.intersection(events), '状态事件与系统事件重名')
        used.add((name,event))
        _check_steps(name, fields, pairs, p['steps'])


def _check_steps(name, fields, pairs, steps):
    """Validate expression types and bound work, including branches which might never execute."""
    count = 0

    def column(target, field):
        _require(target == name or pairs.get((target,name)) in ('1:N','1:1'), '规则只能引用本行或直接父行')
        _require(field in fields[target], '规则引用了未声明的字段')
        return fields[target][field]['type']

    def expr(x, depth):
        nonlocal count
        count += 1
        _require(count <= 128 and depth <= 10, '规则过于复杂')
        if type(x) is bool:
            return 'boolean'
        if type(x) in (int,float):
            _require(abs(x)<=9007199254740991 and math.isfinite(x))
            return 'number'
        if isinstance(x,str):
            return 'text'
        _require(isinstance(x,list) and x)
        op = x[0]
        if op == 'get' and len(x)==3:
            return column(x[1],x[2])
        if op in ('count','sum'):
            _require(len(x)==(2 if op=='count' else 3) and pairs.get((name,x[1])) in ('1:1','1:N'))
            if op=='sum':
                _require(fields[x[1]][x[2]]['type'] in NUMERIC)
            return 'number'
        _require(len(x)==3)
        a,b = expr(x[1], depth+1), expr(x[2], depth+1)
        if op in ('==','!='):
            return 'boolean'
        if op in ('and','or'):
            _require(a==b=='boolean')
            return 'boolean'
        _require(a in NUMERIC and b in NUMERIC and op in ('+','-','*','/','>','<','>=','<='),
                 '算术和大小比较需要数值字段')
        return 'number' if op in ('+','-','*','/') else 'boolean'

    def block(items, depth):
        _require(depth<=5 and isinstance(items,list) and 0<len(items)<=24)
        for s in items:
            _require(isinstance(s,list) and s)
            if s[0]=='set' and len(s)==4:
                target, source = column(s[1],s[2]), expr(s[3],0)
                _require(target==source or {target,source}<=NUMERIC or
                         (target in ('date','enum') and source=='text'), '赋值类型不匹配')
            elif s[0]=='when' and len(s)==3:
                _require(expr(s[1],0)=='boolean')
                block(s[2],depth+1)
            else:
                _require(s[0]=='require' and len(s)==2 and expr(s[1],0)=='boolean')
    block(steps, 0)


def compile_schema(design):
    """Stable storage names across revisions. Identifiers are independent of source spelling/order."""
    def ident(*parts):
        return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:20]

    tables = {}
    for e in design['entities']:
        columns = {f['name']:'c_'+ident(f['name']) for f in e['fields']}
        tables[e['name']] = dict(table='t_'+ident(e['name']), columns=columns, parents={})
    for r in design['relations']:
        key = ident(r['from'],r['to'])
        tables[r['to']]['parents'][r['from']] = dict(kind=r['cardinality'], key='r_'+key,
                                                    required=r.get('required',False))
    return tables
