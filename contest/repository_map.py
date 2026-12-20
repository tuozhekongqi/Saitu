"""Bounded static observations for model navigation. No imports or evaluation of candidate code."""
import ast
import json
import re
from pathlib import PurePosixPath


def dotted(node):
    parts = []
    while isinstance(node, ast.Attribute) and len(parts) < 6:
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return '.'.join(reversed(parts))


def repository_map(files):
    index = {}
    modules = {path[:-3].replace('/', '.').removesuffix('.__init__'): path
               for path in files if path.endswith('.py')}
    for path, source in sorted(files.items()):
        row = index[path] = {'bytes': len(source.encode()), 'imports': [], 'symbols': [],
                             'calls': [], 'routes': [], 'models': [], 'environment': []}
        if not path.endswith('.py'):
            row['role'] = PurePosixPath(path).suffix.lstrip('.') or 'configuration'
            continue
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError) as exc:
            row['syntax_error'] = getattr(exc, 'lineno', None)
            continue
        row['role'] = (ast.get_docstring(tree, clean=False) or path.split('/')[-1]).split('\n')[0][:120]
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                row['symbols'].append([node.name, node.lineno])
                if isinstance(node, ast.ClassDef):
                    fields = [n.target.id for n in node.body if isinstance(n, ast.AnnAssign)
                              and isinstance(n.target, ast.Name)]
                    if fields:
                        row['models'].append([node.name, fields[:20]])
            elif isinstance(node, ast.ImportFrom):
                prefix = path.split('/')[:-node.level] if node.level else []
                name = '.'.join(prefix + ([node.module] if node.module else []))
                row['imports'].append(name)
                row['imports'].extend(filter(lambda key: key in modules,
                                            (f'{name}.{a.name}' for a in node.names)))
            elif isinstance(node, ast.Import):
                row['imports'].extend(a.name for a in node.names)
            elif isinstance(node, ast.Call):
                name = dotted(node.func)
                if name:
                    row['calls'].append(name)
                if name in {'os.getenv','os.environ.get','getenv'} and node.args:
                    arg = node.args[0]
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        row['environment'].append(arg.value[:80])
            elif isinstance(node, ast.Subscript) and dotted(node.value) == 'os.environ':
                if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                    row['environment'].append(node.slice.value[:80])
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                value = node.value
                if re.fullmatch(r'/[a-zA-Z0-9_/{}:.<>-]{0,100}', value):
                    row['routes'].append(value)
                for match in re.finditer(r'(?i)\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?(\w+)', value):
                    row['models'].append(match[1][:100])
        for key in ('imports','calls','routes','environment'):
            row[key] = list(dict.fromkeys(row[key]))[:48]
        row['symbols'] = row['symbols'][:64]
        row['models'] = row['models'][:24]
        row['dependencies'] = sorted({modules[name] for name in row['imports'] if name in modules})
        if PurePosixPath(path).stem.startswith('test_') or 'tests' in PurePosixPath(path).parts:
            row['tests'] = row['dependencies']
    return index


def http_surface(files, limit=3600):
    """Bounded source observations from the dispatch call graph. Never import submitted code."""
    functions, aliases = {}, {}
    for module in ('business', 'domain', 'storage'):
        try:
            tree = ast.parse(files.get(module + '.py', ''))
        except (SyntaxError, ValueError, RecursionError):
            continue
        names = aliases[module] = {}
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                functions[module + '.' + node.name] = node
            elif isinstance(node, ast.ImportFrom) and node.module:
                for name in node.names:
                    names[name.asname or name.name] = node.module + '.' + name.name
            elif isinstance(node, ast.Import):
                for name in node.names:
                    names[name.asname or name.name] = name.name

    pending = ['business.dispatch']
    observed = {}
    remaining = limit - 2
    for symbol in pending:
        if symbol not in functions or remaining < 32:
            continue
        module = symbol.split('.')[0]
        snippets = []
        for node in ast.walk(functions[symbol]):
            if isinstance(node, ast.Call):
                root, dot, tail = dotted(node.func).partition('.')
                target = aliases[module].get(root, root if dot else module + '.' + root) + dot + tail
                if target in functions and target not in pending and len(pending) < 24:
                    pending.append(target)
            if isinstance(node, ast.Return):
                snippets.append((0, node))
            elif isinstance(node, ast.If) and any(
                    isinstance(x, ast.Constant) and isinstance(x.value, str) and
                    (x.value.startswith('/') or x.value in ('GET', 'POST', 'PUT', 'PATCH', 'DELETE'))
                    for x in ast.walk(node.test)):
                snippets.append((0, node.test))
            elif isinstance(node, ast.Assign) and (
                    isinstance(node.value, (ast.Dict, ast.DictComp, ast.List, ast.ListComp, ast.Tuple))
                    or isinstance(node.targets[0], ast.Subscript)):
                snippets.append((1, node))
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'append':
                snippets.append((1, node))
        # Keep routes and returns first. Reserve room for helpers that build the response.
        rows = []
        budget = min(remaining, 1250 if symbol == 'business.dispatch' else 850)
        for _, node in sorted(snippets, key=lambda item: (item[0], item[1].lineno)):
            try:
                row = [node.lineno, ast.unparse(node)]
            except (ValueError, RecursionError):
                continue
            size = len(json.dumps(row, ensure_ascii=False).encode()) + 2
            if size <= budget:
                rows.append(row)
                budget -= size
        if rows:
            record = {symbol: sorted(rows)}
            size = len(json.dumps(record, ensure_ascii=False).encode())
            if size <= remaining:
                observed.update(record)
                remaining -= size
    return observed


def navigation(index, focus, limit=3200):
    """Prioritize failure locations, import neighbors, callers and the entrypoint."""
    neighbors = {dep for path in focus for dep in index.get(path, {}).get('dependencies', [])}
    neighbors.update(path for path, row in index.items() if set(row.get('dependencies', [])) & set(focus))
    result = {}
    for path in dict.fromkeys([*focus, *sorted(neighbors), *sorted(index)]):
        if path not in index:
            continue
        item = {k: v[:10] if isinstance(v, list) else v for k, v in index[path].items() if v}
        size = len(json.dumps({path:item},ensure_ascii=False).encode())
        if size <= limit:
            result[path] = item
            limit -= size
    return result
