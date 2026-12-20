"""Operator-controlled integration of two text snapshots; no automatic approval.
No repository metadata, hooks, external merge drivers or candidate commands are executed.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from .isolated import safe_name, IsolationError
from .incremental import diff_summary, sha
from .store import digest


def validate_tree(tree):
    if not isinstance(tree, dict) or len(tree)>100:
        raise IsolationError('invalid tree')
    spellings={}; names=[]; total=0
    for name,text in tree.items():
        p=safe_name(name)
        if not isinstance(text,str) or '\x00' in text or '\r' in text:
            raise IsolationError('LF text snapshots required')
        n=len(text.encode()); total+=n
        if n>500000 or total>3000000:raise IsolationError('tree size')
        names.append(str(p).casefold())
        for part in (p,*p.parents):
            k=str(part).casefold()
            if k in spellings and spellings[k]!=str(part):raise IsolationError('case conflict')
            spellings[k]=str(part)
    if any(b.startswith(a+'/') for a in names for b in names if a!=b):raise IsolationError('path conflict')


def integrate(base,left,right,*,shared_paths=()):
    """Return a candidate only if all conflicts resolve cleanly. Shared files require explicit opt-in."""
    for tree in (base,left,right):validate_tree(tree)
    if not isinstance(shared_paths,(tuple,list)) or len(shared_paths)>100:raise IsolationError('invalid shared paths')
    shared={str(safe_name(p)) for p in shared_paths}; result={}; merged=[]; conflicts=[]
    for name in sorted(set(base)|set(left)|set(right)):
        b,l,r=base.get(name),left.get(name),right.get(name)
        if l==r:v=l
        elif l==b:v=r
        elif r==b:v=l
        elif name not in shared or None in (b,l,r):conflicts.append(name);continue
        else:
            git=shutil.which('git')
            if not git:raise IsolationError('Git unavailable')
            with tempfile.TemporaryDirectory() as d:
                root=Path(d)
                for filename,text in [('left',l),('base',b),('right',r)]:
                    (root/filename).write_bytes(text.encode())
                env={k:os.environ[k] for k in ('PATH','SYSTEMROOT','WINDIR') if k in os.environ}
                env.update(HOME=d,GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull)
                proc=subprocess.run([git,'merge-file','-p','--','left','base','right'],cwd=d,env=env,capture_output=True,timeout=10)
                if proc.returncode!=0:conflicts.append(name);continue
                v=proc.stdout.decode('utf-8');merged.append(name)
        if v is not None:result[name]=v
    if conflicts:return {'passed':False,'conflicts':conflicts,'candidate':None}
    if not result:raise IsolationError('empty candidate')
    validate_tree(result)
    return {'passed':True,'conflicts':[],'candidate':result,'base':digest({k:sha(v) for k,v in base.items()}),'merged_shared_paths':merged,'changes':diff_summary(base,result),'status':'candidate only; independent evaluation and approval required'}
