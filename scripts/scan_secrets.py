"""Small release hygiene gate; does not print matching credential content."""
from pathlib import Path
import re
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from contest.release_gate import source_manifest
PATTERNS=[re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),re.compile(r'\b(?:sk-proj-|sk-ant-api\d+-)[A-Za-z0-9_-]{35,}'),re.compile(r'\bgh[pousr]_[A-Za-z0-9]{36,}'),re.compile(r'\bAKIA[A-Z0-9]{16}\b')]
findings=[]
for name in source_manifest(ROOT):
    p = ROOT / name
    if p == Path(__file__).resolve():
        continue
    try:
        text = p.read_text(encoding='utf-8')
    except UnicodeError:
        continue
    if any(r.search(text) for r in PATTERNS):
        findings.append(name)
print('Credential-pattern findings:', ', '.join(findings) if findings else 'none')
sys.exit(bool(findings))
