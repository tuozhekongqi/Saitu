"""Offline verified data-root backup and restore. Stop all writers first."""
import hashlib,json,os,sqlite3,stat,tempfile,zipfile,shutil
from pathlib import Path,PurePosixPath

LIMIT=500_000_000

def _name(n):
    p=PurePosixPath(n)
    if not n or p.is_absolute() or any(x in ('','.','..') for x in n.split('/')) or '\\' in n or ':' in n or any(x.endswith(('.', ' ')) for x in p.parts):raise ValueError('unsafe backup path')
    reserved={'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}
    if any(x.split('.')[0].upper() in reserved or any(ord(c)<32 or c in '<>"|?*' for c in x) for x in p.parts):raise ValueError('reserved backup path')
    return p

def _hash(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(65536),b''):h.update(b)
    return h.hexdigest()

def _sqlite(src,dst):
    a=sqlite3.connect(src.as_uri()+'?mode=ro',uri=True);b=sqlite3.connect(dst)
    try:
        a.backup(b)
        if b.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:raise ValueError('database integrity failure')
    finally:a.close();b.close()

def backup_files(directory):
    for path in sorted(directory.iterdir()):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or path.is_junction():
            raise ValueError('special file in data root')
        if stat.S_ISDIR(info.st_mode):
            yield from backup_files(path)
        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            yield path
        else:
            raise ValueError('special file in data root')


def backup(root,out,*,offline=False):
    if not offline:raise ValueError('stop all writers and explicitly confirm offline backup')
    if Path(root).is_symlink() or Path(root).is_junction():
        raise ValueError('linked backup root')
    root=Path(root).resolve(strict=True);out=Path(out).resolve()
    if out.is_relative_to(root) or out.exists():raise ValueError('backup must be new and outside data directory')
    with tempfile.TemporaryDirectory() as d:
        stage=Path(d); entries={};total=0
        for p in backup_files(root):
            if p.name.endswith(('-wal','-shm','-journal')):continue
            name=p.relative_to(root).as_posix();_name(name)
            if name.casefold() in {n.casefold() for n in entries}:raise ValueError('case collision')
            total+=p.stat().st_size
            if total>LIMIT or len(entries)>=10000:raise ValueError('backup size limit')
            dest=stage/name;dest.parent.mkdir(parents=True,exist_ok=True)
            if p.suffix in ('.sqlite','.sqlite3','.db'):_sqlite(p,dest)
            else:shutil.copyfile(p,dest)
            entries[name]={'sha256':_hash(dest),'size':dest.stat().st_size}
        if sum(x['size'] for x in entries.values())>LIMIT:raise ValueError('backup size limit')
        if 'state.sqlite3' not in entries:raise ValueError('state database missing')
        with out.open('xb') as f:
            if os.name=='posix':os.chmod(out,0o600)
            try:
                with zipfile.ZipFile(f,'w',zipfile.ZIP_DEFLATED) as z:
                    for name in entries:z.write(stage/name,'data/'+name)
                    z.writestr('manifest.json',json.dumps({'version':1,'files':entries},sort_keys=True))
            except BaseException:
                f.close();out.unlink(missing_ok=True);raise
    return {'files':len(entries),'sha256':_hash(out),'path':str(out),'warning':'contains private data; store securely'}

def restore(archive,target,*,expected_sha256):
    archive=Path(archive);target=Path(target).resolve()
    if target.exists():raise ValueError('restore only to a new directory')
    if _hash(archive)!=expected_sha256:raise ValueError('backup digest mismatch')
    with zipfile.ZipFile(archive) as z:
        infos=z.infolist();names=[i.filename for i in infos]
        if len(names)!=len(set(names)) or len(names)>10001 or sum(i.file_size for i in infos)>LIMIT+2_000_000 or any(stat.S_ISLNK(i.external_attr>>16) for i in infos):raise ValueError('invalid archive')
        if z.getinfo('manifest.json').file_size>2_000_000:raise ValueError('manifest too large')
        m=json.loads(z.read('manifest.json'));files=m['files']
        if m['version']!=1 or 'state.sqlite3' not in files or set(names)!={'manifest.json',*('data/'+k for k in files)} or len({k.casefold() for k in files})!=len(files):raise ValueError('manifest mismatch')
        target.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent,prefix='restore-') as d:
            stage=Path(d)/'data';stage.mkdir(mode=0o700)
            for name,item in files.items():
                _name(name);info=z.getinfo('data/'+name)
                if info.file_size!=item['size']:raise ValueError('size mismatch')
                p=stage/name;p.parent.mkdir(parents=True,exist_ok=True)
                with z.open(info) as a,p.open('xb') as b:shutil.copyfileobj(a,b)
                if _hash(p)!=item['sha256']:raise ValueError('file digest mismatch')
                if p.suffix in ('.sqlite','.sqlite3','.db'):
                    db=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)
                    try:
                        if db.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:raise ValueError('database integrity failure')
                    finally:db.close()
            if target.exists():raise ValueError('restore target exists')
            stage.rename(target)
    return {'restored':str(target),'files':len(files),'warning':'reconcile pending paid jobs before starting workers'}
