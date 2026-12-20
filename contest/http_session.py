"""Single-case HTTP bindings. This source also runs verbatim in the isolated harness."""
import json
import re
import secrets

_ALIAS = re.compile(r'[a-zA-Z][a-zA-Z0-9_]{0,31}')
_METHODS = ('GET','POST','PUT','PATCH','DELETE')
_BINDINGS = {'save_session','save_id','session'}
_CAPTURES = {'save_session':('token','$session'), 'save_id':('id','$id')}
_CREDENTIALS = {'authorization','cookie','token','access_token','password'}
_MARKERS = {'$session','$id','$password'}


def _alias(value):
    if not isinstance(value,str) or not _ALIAS.fullmatch(value):
        raise ValueError('invalid HTTP alias')
    return value


def _body(value, ids, password, depth=0):
    if depth>32:
        raise ValueError('request nesting limit')
    if isinstance(value,list):
        return [_body(v,ids,password,depth+1) for v in value]
    if not isinstance(value,dict):
        return value
    if '$id' in value:
        if len(value)!=1 or _alias(value['$id']) not in ids:
            raise ValueError('unknown HTTP id')
        return ids[value['$id']]
    if any(k in value for k in ('$session','$password')):
        raise ValueError('invalid reference')
    result = {}
    for k,v in value.items():
        if k=='password':
            if depth or not isinstance(v,dict) or set(v)!={'$password'}:
                raise ValueError('use a generated password')
            result[k] = password(_alias(v['$password']))
        elif k.casefold() in _CREDENTIALS:
            raise ValueError('credential fields are not permitted in bound inputs')
        else:
            result[k] = _body(v,ids,password,depth+1)
    return result


def bound_steps(steps):
    def referenced(value, depth=0):
        if depth>32:
            raise ValueError('request nesting limit')
        if isinstance(value,dict):
            return bool(value.keys() & _MARKERS) or any(
                referenced(v,depth+1) for v in value.values())
        return isinstance(value,list) and any(referenced(v,depth+1) for v in value)
    return any(isinstance(r,dict) and (_BINDINGS.intersection(r) or referenced(r.get('body'))) for r in steps)


def _ordinary_response(value, depth=0):
    if depth>64:
        raise ValueError('response nesting limit')
    if isinstance(value,dict):
        for key,item in value.items():
            if key in _MARKERS or key.casefold() in _CREDENTIALS:
                raise ValueError('unexpected credential field or marker')
            _ordinary_response(item,depth+1)
    elif isinstance(value,list):
        for item in value:
            _ordinary_response(item,depth+1)


def _uncaptured(body, step):
    if not isinstance(body,dict):
        return body
    saved = {field for save,(field,_) in _CAPTURES.items() if save in step}
    return {key:item for key,item in body.items() if key not in saved}


def validate_http(steps, expected=None):
    """New syntax is opt-in. Validate an entire sequence before any request can start."""
    if not isinstance(steps,list) or not 1<=len(steps)<=12:
        raise ValueError('1–12 HTTP steps required')
    bound = bound_steps(steps)
    if bound and expected is not None and (not isinstance(expected,list) or len(steps)!=len(expected)):
        raise ValueError('bound HTTP response sequence required')
    ids, sessions = {}, set()
    for i,r in enumerate(steps):
        if (not isinstance(r,dict) or set(r)-{'method','path','body','response'}-_BINDINGS
                or r.get('response','json') not in ('json','html') or r.get('method') not in _METHODS
                or not isinstance(r.get('path'),str) or not r['path'].startswith('/') or r['path'].startswith('//')
                or len(r['path'])>1000 or any(ord(ch)<=32 or ord(ch)==127 for ch in r['path'])):
            raise ValueError('invalid HTTP step')
        if not bound:
            continue
        if not r['path'].isascii() or '\\' in r['path']:
            raise ValueError('use an encoded loopback path')
        if 'session' in r and _alias(r['session']) not in sessions:
            raise ValueError('HTTP session must be bound earlier in this case')
        _body(r.get('body'), ids, lambda x:x)
        if expected is not None:
            res = expected[i]
            if (not isinstance(res,dict) or set(res)!={'status','body'} or type(res['status'])!=int
                    or not 100<=res['status']<=599):
                raise ValueError('invalid bound response')
            _ordinary_response(_uncaptured(res['body'],r))
        for save,(field,marker) in _CAPTURES.items():
            if save not in r:
                continue
            alias = _alias(r[save])
            if (r.get('response','json')!='json' or r['method']!='POST' or
                    (alias in sessions if save=='save_session' else alias in ids)):
                raise ValueError('invalid or duplicate HTTP binding')
            if expected is not None and (not 200<=res['status']<300 or not isinstance(res['body'],dict)
                    or res['body'].get(field)!={marker:alias}):
                raise ValueError('HTTP binding marker must exactly match capture')
            if save=='save_session':
                sessions.add(alias)
            else:
                ids[alias] = alias


def canonical_steps(steps):
    """An alias rename alone does not make a held sequence independent."""
    if not isinstance(steps,list) or not bound_steps(steps):
        return steps
    names = {'$password':{}, '$id':{}, '$session':{}}
    def label(kind, name):
        return names[kind].setdefault(name,len(names[kind]))
    def body(v):
        if isinstance(v,list):
            return [body(item) for item in v]
        if not isinstance(v,dict):
            return v
        if len(v)==1 and next(iter(v)) in names:
            k = next(iter(v))
            return {k:label(k,v[k])}
        return {k:body(v[k]) for k in sorted(v)}
    result = []
    for r in steps:
        value = dict(r)
        for key in _BINDINGS.intersection(r):
            value[key] = label('$id' if key=='save_id' else '$session',r[key])
        if 'body' in r:
            value['body'] = body(r['body'])
        if r.get('response')=='json':
            value.pop('response')
        result.append(value)
    return result


class Bindings:
    def __init__(self, steps):
        validate_http(steps)
        self.active = bound_steps(steps)
        self.sessions, self.ids, self.passwords = {}, {}, {}

    def password(self, alias):
        if alias not in self.passwords:
            self.passwords[alias] = secrets.token_urlsafe(24)
        return self.passwords[alias]

    def request(self, step):
        headers = {'Content-Type':'application/json'}
        if 'session' in step:
            headers['Authorization'] = 'Bearer ' + self.sessions[step['session']]
        body = step.get('body')
        if self.active:
            body = _body(body,self.ids,self.password)
        return json.dumps(body,allow_nan=False) if 'body' in step else None, headers

    def response(self, step, status, body):
        if not self.active:
            return body
        _ordinary_response(_uncaptured(body,step))
        for save,(field,marker) in _CAPTURES.items():
            if save not in step:
                continue
            if not 200<=status<300 or not isinstance(body,dict):
                raise ValueError('capture failed')
            value, alias = body.get(field), step[save]
            if save=='save_session':
                if (not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9._~+/-]{16,1024}={0,2}',value)
                        or value in self.sessions.values() or value in self.passwords.values()):
                    raise ValueError('invalid session')
                self.sessions[alias] = value
            else:
                if not ((type(value)==int and 0<=value<=9007199254740991) or
                        (isinstance(value,str) and 1<=len(value)<=128 and value.strip()==value and value.isprintable())):
                    raise ValueError('invalid id')
                if value in self.ids.values():
                    raise ValueError('duplicate id')
                self.ids[alias] = value
            body[field] = {marker:alias}
        return body

    def check_output(self, rows):
        if not self.active:
            return
        encoded = json.dumps(rows,allow_nan=False)
        for value in [*self.sessions.values(),*self.passwords.values()]:
            if value in encoded:
                raise ValueError('credential echo')
