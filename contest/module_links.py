"""Static cross-file interface pre-diagnostics for sibling Python modules."""
import ast

_SCOPED = (
    ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda,
    ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp,
)


def _param_names(args):
    names = {a.arg for a in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)}
    if args.vararg:
        names.add(args.vararg.arg)
    if args.kwarg:
        names.add(args.kwarg.arg)
    return names


def _bind_counts(stmts):
    counts = {}
    stack = list(stmts)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            counts[node.name] = counts.get(node.name, 0) + 1
            continue
        if isinstance(node, _SCOPED):
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            counts[node.id] = counts.get(node.id, 0) + 1
        elif isinstance(node, ast.ExceptHandler) and node.name:
            counts[node.name] = counts.get(node.name, 0) + 1
        elif isinstance(node, ast.Import):
            for a in node.names:
                name = a.asname or a.name.split('.')[0]
                counts[name] = counts.get(name, 0) + 1
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                if a.name != '*':
                    name = a.asname or a.name
                    counts[name] = counts.get(name, 0) + 1
        elif type(node).__name__ in ('MatchAs', 'MatchStar', 'MatchMapping'):
            for attr in ('name', 'rest'):
                val = getattr(node, attr, None)
                if val:
                    counts[val] = counts.get(val, 0) + 1
        stack.extend(ast.iter_child_nodes(node))
    return counts


def _index_module(path, tree):
    counts = _bind_counts(tree.body)
    known = set(counts)
    funcs = {}
    dynamic = '__getattr__' in known
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.decorator_list and counts.get(node.name) == 1:
                funcs[node.name] = (node.lineno, node.args)
    stack = list(tree.body)
    while stack and not dynamic:
        node = stack.pop()
        if isinstance(node, _SCOPED):
            continue
        if isinstance(node, ast.ImportFrom) and any(a.name == '*' for a in node.names):
            dynamic = True
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ('exec', 'globals'):
            dynamic = True
        else:
            stack.extend(ast.iter_child_nodes(node))
    return {'file': path, 'known': known, 'funcs': funcs, 'dynamic': dynamic}


def _format_sig(args):
    posonly = list(args.posonlyargs)
    regular = list(args.args)
    first_def = len(posonly) + len(regular) - len(args.defaults)
    parts = [f'{a.arg}=...' if i >= first_def else a.arg for i, a in enumerate(posonly)]
    if posonly:
        parts.append('/')
    for j, a in enumerate(regular):
        parts.append(f'{a.arg}=...' if len(posonly) + j >= first_def else a.arg)
    if args.vararg:
        parts.append(f'*{args.vararg.arg}')
    elif args.kwonlyargs:
        parts.append('*')
    for a, d in zip(args.kwonlyargs, args.kw_defaults):
        parts.append(f'{a.arg}=...' if d is not None else a.arg)
    if args.kwarg:
        parts.append(f'**{args.kwarg.arg}')
    sig = '(' + ', '.join(parts) + ')'
    return sig if len(sig) <= 120 else sig[:117] + '...'


def _check_call(call, args):
    if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
        return None
    posonly = [a.arg for a in args.posonlyargs]
    regular = [a.arg for a in args.args]
    all_pos = posonly + regular
    n_pos = len(call.args)
    if args.vararg is None and n_pos > len(all_pos):
        return 'too_many_args'
    kw_names = [k.arg for k in call.keywords]
    kw_set = set(kw_names)
    bound_pos = set(all_pos[:min(n_pos, len(all_pos))])
    valid_kw = set(regular) | {a.arg for a in args.kwonlyargs}
    for k in kw_names:
        if k in bound_pos and k in regular:
            return 'duplicate_keyword_arg'
        if k not in valid_kw and args.kwarg is None:
            return 'unexpected_keyword_arg'
    n_req = len(all_pos) - len(args.defaults)
    for i in range(n_pos, n_req):
        if i < len(posonly) or all_pos[i] not in kw_set:
            return 'missing_required_arg'
    if any(d is None and a.arg not in kw_set for a, d in zip(args.kwonlyargs, args.kw_defaults)):
        return 'missing_keyword_only_arg'
    return None


def _apply_imports(stmts, cur_mod, modules, counts, env, blocked):
    for node in stmts:
        if isinstance(node, ast.Import):
            for a in node.names:
                local = a.asname or a.name.split('.')[0]
                if '.' not in a.name and a.name in modules and a.name != cur_mod and counts.get(local) == 1 and local not in blocked:
                    env[local] = ('mod', a.name)
        elif isinstance(node, ast.ImportFrom) and node.level in (0, 1):
            if node.module is None and node.level == 1:
                for a in node.names:
                    local = a.asname or a.name
                    if a.name in modules and a.name != cur_mod and counts.get(local) == 1 and local not in blocked:
                        env[local] = ('mod', a.name)
            elif node.module in modules and node.module != cur_mod:
                for a in node.names:
                    if a.name != '*':
                        local = a.asname or a.name
                        if counts.get(local) == 1 and local not in blocked:
                            env[local] = ('sym', node.module, a.name)


def _walk(node, env, cur_mod, modules, issues, path, in_try):
    if len(issues) >= 48:
        return
    if isinstance(node, ast.ImportFrom) and not in_try and node.level in (0, 1):
        if node.module in modules and node.module != cur_mod:
            target = modules[node.module]
            if not target['dynamic']:
                for a in node.names:
                    if a.name != '*' and a.name not in target['known']:
                        issues.append({'file': path, 'line': node.lineno, 'rule': 'missing_symbol',
                                       'target_file': target['file'], 'symbol': a.name})
        return
    if type(node).__name__ in ('Try', 'TryStar'):
        for s in node.body:
            _walk(s, env, cur_mod, modules, issues, path, True)
        for s in list(node.handlers) + list(node.orelse) + list(node.finalbody):
            _walk(s, env, cur_mod, modules, issues, path, in_try)
        return
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for sub in list(node.decorator_list) + list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]:
            _walk(sub, env, cur_mod, modules, issues, path, in_try)
        pnames = _param_names(node.args)
        fn_counts = _bind_counts(node.body)
        fn_env = dict(env)
        for name in pnames | set(fn_counts):
            fn_env[name] = None
        _apply_imports(node.body, cur_mod, modules, fn_counts, fn_env, pnames)
        for s in node.body:
            _walk(s, fn_env, cur_mod, modules, issues, path, in_try)
        return
    if isinstance(node, ast.ClassDef):
        for sub in list(node.decorator_list) + list(node.bases) + [k.value for k in node.keywords]:
            _walk(sub, env, cur_mod, modules, issues, path, in_try)
        cls_counts = _bind_counts(node.body)
        cls_env = dict(env)
        for name in cls_counts:
            cls_env[name] = None
        _apply_imports(node.body, cur_mod, modules, cls_counts, cls_env, set())
        for s in node.body:
            _walk(s, cls_env, cur_mod, modules, issues, path, in_try)
        return
    if isinstance(node, ast.Lambda):
        for sub in list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]:
            _walk(sub, env, cur_mod, modules, issues, path, in_try)
        lam_env = dict(env)
        for name in _param_names(node.args):
            lam_env[name] = None
        _walk(node.body, lam_env, cur_mod, modules, issues, path, in_try)
        return
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        comp_env = dict(env)
        for i, gen in enumerate(node.generators):
            _walk(gen.iter, env if i == 0 else comp_env, cur_mod, modules, issues, path, in_try)
            for name in _bind_counts([gen.target]):
                comp_env[name] = None
            for cond in gen.ifs:
                _walk(cond, comp_env, cur_mod, modules, issues, path, in_try)
        for sub in ([node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]):
            _walk(sub, comp_env, cur_mod, modules, issues, path, in_try)
        return
    if isinstance(node, ast.Call):
        ref = None
        if isinstance(node.func, ast.Name):
            b = env.get(node.func.id)
            if b and b[0] == 'sym':
                ref = (b[1], b[2])
        elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
            b = env.get(node.func.value.id)
            if b and b[0] == 'mod':
                ref = (b[1], node.func.attr)
        if ref:
            target = modules[ref[0]]
            fn = target['funcs'].get(ref[1])
            if fn is not None and not target['dynamic']:
                rule = _check_call(node, fn[1])
                if rule:
                    issues.append({'file': path, 'line': node.lineno, 'rule': rule, 'target_file': target['file'],
                                   'symbol': ref[1], 'target_line': fn[0], 'signature': _format_sig(fn[1])})
    elif not in_try and isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and isinstance(node.value, ast.Name):
        b = env.get(node.value.id)
        if b and b[0] == 'mod':
            attr = node.attr
            target = modules[b[1]]
            if not (attr.startswith('__') and attr.endswith('__')) and not target['dynamic'] and attr not in target['known']:
                issues.append({'file': path, 'line': node.lineno, 'rule': 'missing_symbol',
                               'target_file': target['file'], 'symbol': attr})
    for child in ast.iter_child_nodes(node):
        _walk(child, env, cur_mod, modules, issues, path, in_try)


def link_issues(files, limit=6):
    if not isinstance(files, dict) or not isinstance(limit, int) or limit <= 0:
        return []
    parsed, modules = {}, {}
    limit = min(limit, 12)
    for path in sorted(k for k in files if isinstance(k, str)):
        if '/' in path or '\\' in path or not path.endswith('.py'):
            continue
        mod, src = path[:-3], files.get(path)
        if not mod.isidentifier() or not isinstance(src, str) or len(src) > 160_000:
            continue
        try:
            tree = ast.parse(src, filename=path)
        except (SyntaxError, ValueError, RecursionError, TypeError):
            continue
        parsed[mod] = (path, tree)
        modules[mod] = _index_module(path, tree)
    issues = []
    for mod, (path, tree) in sorted(parsed.items(), key=lambda kv: kv[1][0]):
        try:
            if modules[mod]['dynamic']:
                continue
            env = {}
            _apply_imports(tree.body, mod, modules, _bind_counts(tree.body), env, set())
            for stmt in tree.body:
                _walk(stmt, env, mod, modules, issues, path, False)
        except (RecursionError, ValueError, TypeError):
            continue
    seen, ordered = set(), []
    for item in sorted(issues, key=lambda x: (x['file'], x['line'], x['rule'], x['target_file'], x['symbol'])):
        key = (item['file'], item['line'], item['rule'], item['target_file'], item['symbol'])
        if key not in seen and len(item['symbol']) <= 100:
            seen.add(key)
            ordered.append(item)
            if len(ordered) >= limit:
                break
    return ordered
