"""Deterministic preflight and artifact checks; not a substitute for a security review."""
import ast
import re
from .isolated import file_hashes, workspace_files


def manifest(root):
    return file_hashes(workspace_files(root))


def review(root, expected):
    files = workspace_files(root)
    actual = file_hashes(files)
    checks = [{'name':'integrity','passed':actual == expected},
              {'name':'documentation','passed':any(n.lower() == 'readme.md' and len(content) >= 20 for n, content in files.items())}]
    findings = []
    for name, content in sorted(files.items()):
        try:
            text = content.decode('utf-8')
        except UnicodeDecodeError:
            findings.append({'file': name, 'rule': 'source must be UTF-8 text'})
            continue
        if re.search(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bsk-[A-Za-z0-9_-]{24,}', text):
            findings.append({'file':name,'rule':'possible embedded credential'})
        if name.endswith('.py'):
            try:
                tree = ast.parse(text, filename=name)
                compile(tree, name, 'exec')
            except (SyntaxError, ValueError, RecursionError) as exc:
                findings.append({'file':name,'rule':'Python syntax error','line':getattr(exc, 'lineno', None)})
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ('eval','exec','compile','__import__'):
                    findings.append({'file':name,'rule':'dynamic Python execution','line':node.lineno})
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id in ('os','subprocess') and node.func.attr in ('system','popen','Popen','run','call','check_call','check_output'):
                    findings.append({'file':name,'rule':'process execution','line':node.lineno})
    checks.append({'name':'static_policy','passed':not findings})
    return {'passed':all(c['passed'] for c in checks),'checks':checks,'findings':findings[:100], 'coverage':'integrity, documentation presence, Python syntax and selected risky patterns; not comprehensive security analysis'}
