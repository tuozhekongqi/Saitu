"""Explicit, fail-closed Docker runner; no host-shell fallback."""
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import uuid

class IsolationError(RuntimeError):
    pass


def safe_name(name):
    if not isinstance(name, str) or not name or len(name) > 200 or '\\' in name or ':' in name:
        raise IsolationError('invalid path')
    p = PurePosixPath(name)
    if p.is_absolute() or any(x in ('', '.', '..') for x in name.split('/')) or any(x.startswith('.') for x in p.parts):
        raise IsolationError('unsafe path')
    if not all(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', x) for x in p.parts):
        raise IsolationError('unsupported filename')
    if any(x.endswith('.') or x.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))} for x in p.parts):
        raise IsolationError('reserved filename')
    return p


def validate_workspace(files):
    if not isinstance(files, dict) or not 1 <= len(files) <= 100:
        raise IsolationError('file count')
    checked = {}
    for name, content in files.items():
        p = safe_name(name)
        if not isinstance(content, str) or len(content.encode('utf-8')) > 500_000:
            raise IsolationError('file too large or not text')
        checked[p] = content
    if sum(len(x.encode('utf-8')) for x in checked.values()) > 3_000_000:
        raise IsolationError('workspace too large')
    spelling = {}
    for p in checked:
        for prefix in (p,*p.parents):
            key=str(prefix).casefold()
            if key in spelling and spelling[key]!=str(prefix):raise IsolationError('case-insensitive directory conflict')
            spelling[key]=str(prefix)
    folded = [PurePosixPath(str(p).lower()) for p in checked]
    if len(set(folded)) != len(folded) or any(a in b.parents for a in folded for b in folded):
        raise IsolationError('file-directory conflict')
    return checked


def write_workspace(root, files):
    checked = validate_workspace(files)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=False)
    for name, content in checked.items():
        target = root.joinpath(*name.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding='utf-8', newline='\n')
    return {str(p): hashlib.sha256(root.joinpath(*p.parts).read_bytes()).hexdigest() for p in checked}


def _metadata(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_reparse_tag', 0) == getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', -1):
        raise IsolationError('linked source path')
    return info


def _identity(info):
    # Windows path metadata can cache the change time even after a completed write.
    common = info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size, info.st_mtime_ns
    return common + (info.st_ctime_ns,) if os.name == 'posix' else common


def workspace_files(root):
    """Read bounded regular files without traversing candidate links."""
    root = Path(root)
    files = {}
    spelling = set()
    total = 0

    def collect(directory, names, fd=None):
        nonlocal total
        for name in sorted(names):
            path = directory / name
            relative = path.relative_to(root).as_posix()
            safe_name(relative)
            if relative.casefold() in spelling or len(spelling) >= 300:
                raise IsolationError('source path collision or entry limit')
            spelling.add(relative.casefold())
            info = (_metadata(path) if fd is None else
                    os.stat(name, dir_fd=fd, follow_symlinks=False))
            if stat.S_ISDIR(info.st_mode):
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise IsolationError('special or linked source file')
            if len(files) >= 100 or info.st_size > 500_000 or total + info.st_size > 3_000_000:
                raise IsolationError('source bounds exceeded')
            flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_NOFOLLOW', 0)
            descriptor = os.open(path if fd is None else name, flags, dir_fd=fd)
            with os.fdopen(descriptor, 'rb') as stream:
                if _identity(os.fstat(stream.fileno())) != _identity(info):
                    raise IsolationError('source changed before reading')
                content = stream.read(500_001)
                if _identity(os.fstat(stream.fileno())) != _identity(info) or len(content) != info.st_size:
                    raise IsolationError('source changed during reading')
            if fd is None and _identity(_metadata(path)) != _identity(info):
                raise IsolationError('source changed during reading')
            total += len(content)
            files[relative] = content

    def walk_error(exc):
        raise exc

    try:
        root_info = _metadata(root)
        if not stat.S_ISDIR(root_info.st_mode):
            raise IsolationError('unsafe source root')
        if os.name == 'posix':
            for base, dirs, names, fd in os.fwalk(root, onerror=walk_error, follow_symlinks=False):
                directory = Path(base)
                if directory == root and _identity(os.fstat(fd)) != _identity(root_info):
                    raise IsolationError('source root changed')
                collect(directory, dirs + names, fd)
        else:
            for directory, dirs, names in root.walk(on_error=walk_error, follow_symlinks=False):
                collect(directory, dirs + names)
        if not files:
            raise IsolationError('empty source')
        if _identity(_metadata(root)) != _identity(root_info):
            raise IsolationError('source root changed during reading')
    except OSError as exc:
        raise IsolationError('source could not be read safely') from exc
    return files


def file_hashes(files):
    return {name: hashlib.sha256(content).hexdigest() for name, content in sorted(files.items())}


@contextmanager
def evaluation_snapshot(source, expected=None):
    """Mount only a frozen copy under daemon-visible private storage."""
    files = workspace_files(source)
    manifest = file_hashes(files)
    if expected is not None and expected != manifest:
        raise IsolationError('source differs from approved manifest')
    location = Path(os.environ.get('SAITU_DOCKER_SNAPSHOT_DIR') or Path.home() / '.saitu' / 'docker-snapshots')
    try:
        if not location.is_absolute():
            raise IsolationError('sandbox snapshot storage must be absolute')
        location.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = _metadata(location)
        if not stat.S_ISDIR(info.st_mode) or (os.name == 'posix' and
                (info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700)):
            raise IsolationError('sandbox snapshot storage must be private to the operator')
        if location.resolve().is_relative_to(Path(source).resolve()):
            raise IsolationError('sandbox storage overlaps source')
        with tempfile.TemporaryDirectory(dir=location, prefix='run-') as directory:
            snapshot = Path(directory)
            for name, content in files.items():
                target = snapshot / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                target.chmod(0o444)
            # The daemon traverses the private parent. Its non-root container only sees this mount.
            snapshot.chmod(0o755)
            for entry in snapshot.rglob('*'):
                if entry.is_dir():
                    entry.chmod(0o755)
            try:
                yield snapshot, manifest
            finally:
                try:
                    current = file_hashes(workspace_files(snapshot))
                except IsolationError as exc:
                    raise IsolationError('evaluation snapshot changed') from exc
                if current != manifest:
                    raise IsolationError('evaluation snapshot changed')
    except OSError as exc:
        raise IsolationError('sandbox snapshot storage unavailable') from exc

@dataclass(frozen=True)
class DockerRunner:
    image: str
    timeout: int = 45
    memory: str = '512m'
    def __post_init__(self):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./:-]*@sha256:[0-9a-f]{64}', self.image):
            raise IsolationError('operator-approved digest-pinned image required')
        if type(self.timeout) is not int or not 1 <= self.timeout <= 300 or self.memory not in ('256m','512m','1g'):
            raise IsolationError('invalid limits')

    def command(self, docker, root, name, argv):
        root = Path(root).resolve(strict=True)
        if ',' in str(root) or '\n' in str(root) or not root.is_dir():
            raise IsolationError('invalid workspace')
        if not isinstance(argv, list) or not argv or len(argv)>32 or any(not isinstance(x,str) or '\x00' in x for x in argv):
            raise IsolationError('invalid argv')
        for i,arg in enumerate(argv):
            if len(arg)>4096:
                # The fixed HTTP harness is larger than a user argument. No caller-controlled
                # source, entrypoint or individual server argument gets a larger allowance.
                from .protocol_eval import HTTP_HARNESS
                if i!=3 or argv[:3]!=['python','-I','-c'] or arg!=HTTP_HARNESS:
                    raise IsolationError('invalid argv')
        return [docker, 'create', '--rm', '--interactive', '--name', name, '--label=org.saitu.sandbox=1',
                '--pull=never', '--network=none', '--read-only',
                '--cap-drop=ALL', '--ipc=none', '--security-opt=no-new-privileges', '--user=65534:65534', '--pids-limit=64',
                '--memory='+self.memory, '--memory-swap='+self.memory, '--cpus=1', '--ulimit=nofile=256:256',
                '--log-driver=none', '--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=64m', '--workdir=/work',
                '--mount', f'type=bind,src={root},dst=/work,readonly', '--entrypoint', argv[0], self.image, *argv[1:]]

    def preflight(self):
        docker = _docker()
        try:
            result = subprocess.run([*docker, 'image', 'inspect', self.image], env=_docker_env(),
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        except (OSError, subprocess.SubprocessError) as exc:
            raise IsolationError('Docker preflight failed') from exc
        if result.returncode != 0:
            raise IsolationError('approved image not available on the local daemon')

    def run(self, root, argv, stdin='', *, gate=None):
        docker = _docker()
        with evaluation_snapshot(root) as (snapshot, _):
            return self._run_snapshot(docker, snapshot, argv, stdin, gate)

    def _run_snapshot(self, docker, snapshot, argv, stdin, gate=None):
        if not isinstance(stdin, str) or len(stdin.encode('utf-8')) > 1_000_000:
            raise IsolationError('oversized stdin')
        env = _docker_env()
        name = 'saitu-' + uuid.uuid4().hex
        cmd = self.command(docker[0], snapshot, name, argv)
        try:
            if gate:
                gate()
            created = subprocess.run([*docker, *cmd[1:]], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, env=env, timeout=15)
            if created.returncode != 0:
                raise IsolationError('container creation failed')
            if gate:
                gate()
            return self._communicate([*docker, 'start', '-a', '-i', name], stdin, env, gate)
        finally:
            # The known name is registered before the candidate starts.
            self._remove(docker, name, env)

    @staticmethod
    def _remove(docker, name, env):
        deadline = time.monotonic() + 15
        try:
            while (remaining := deadline - time.monotonic()) > 0:
                result = subprocess.run([*docker, 'rm', '-f', '-v', name], env=env,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=remaining)
                if result.returncode == 0:
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                result = subprocess.run([*docker, 'ps', '-aq', '--filter', f'name=^/{name}$'], env=env,
                                        capture_output=True, timeout=remaining)
                if result.returncode == 0 and not result.stdout.strip():
                    return
                # Docker's automatic removal may own the container during a concurrent explicit removal.
                time.sleep(min(.2, max(0, deadline - time.monotonic())))
        except (OSError, subprocess.SubprocessError) as exc:
            raise IsolationError(f'container cleanup could not be verified: {name}') from exc
        raise IsolationError(f'container cleanup could not be verified: {name}')

    def _communicate(self, command, stdin, env, gate):
        data = bytearray()
        overflow = threading.Event()
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=env) as proc:
            def reader():
                while part := os.read(proc.stdout.fileno(), 8192):
                    if len(data) + len(part) > 262144:
                        overflow.set()
                        return
                    data.extend(part)

            def writer():
                try:
                    with proc.stdin:
                        proc.stdin.write(stdin.encode('utf-8'))
                except (BrokenPipeError, OSError):
                    pass

            threads = [threading.Thread(target=fn, daemon=True) for fn in (reader, writer)]
            for thread in threads:
                thread.start()
            deadline = time.monotonic() + self.timeout
            try:
                while proc.poll() is None:
                    if overflow.is_set():
                        raise IsolationError('container output exceeded limit')
                    if gate:
                        gate()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise IsolationError('container timed out')
                    try:
                        proc.wait(timeout=min(.25, remaining))
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                for thread in threads:
                    thread.join(2)
            if overflow.is_set() or any(thread.is_alive() for thread in threads):
                raise IsolationError('container output exceeded limit or incomplete')
            return {'exit_code': proc.returncode, 'output': data.decode('utf-8', errors='replace')}


def _docker():
    docker = shutil.which('docker')
    if not docker:
        raise IsolationError('Docker unavailable; host execution refused')
    endpoint = 'npipe:////./pipe/docker_engine' if os.name == 'nt' else 'unix:///var/run/docker.sock'
    return [docker, '--host', endpoint]


def _docker_env():
    # Explicit local endpoint and no inherited model, worker or contest credentials.
    return {k: v for k, v in os.environ.items()
            if k in ('PATH', 'SYSTEMROOT', 'WINDIR', 'HOME', 'USERPROFILE', 'TEMP', 'TMP')}



def validate_cases(cases):
    if not isinstance(cases,list) or not cases or len(cases)>100:
        raise IsolationError('independent cases required')
    ids=set()
    for case in cases:
        if not isinstance(case,dict) or not {'id','input','expected'} <= case.keys():
            raise IsolationError('invalid case')
        cid=case['id']
        if not isinstance(cid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',cid) or cid in ids:
            raise IsolationError('invalid or duplicate case id')
        ids.add(cid)
        for key in ('input','expected'):
            if len(json.dumps(case[key],ensure_ascii=False,allow_nan=False).encode())>262144:
                raise IsolationError('oversized case')
    return hashlib.sha256(json.dumps(cases,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def strict_json(text):
    """Reject ambiguous duplicate keys and nonstandard numeric constants."""
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('duplicate JSON key')
            result[key] = value
        return result
    def constant(value):
        raise ValueError('nonstandard JSON constant')
    return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)


def mismatch_shape(actual, expected, path=()):
    """One bounded structural hint. Never includes scalar fixture values."""
    if type(actual) is not type(expected):
        return {'path': path, 'reason': 'type', 'actual_type': type(actual).__name__,
                'expected_type': type(expected).__name__}
    if len(path) < 6 and isinstance(expected, dict):
        expected_keys = expected.keys()
        if actual.keys() != expected_keys:
            missing, extra = expected_keys - actual.keys(), actual.keys() - expected_keys
            return {'path': path, 'reason': 'object_keys', 'missing_count': len(missing),
                    'extra_count': len(extra)}
        for key in sorted(expected):
            part = key if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]{0,39}', key) else '*'
            shape = mismatch_shape(actual[key], expected[key], (*path, part))
            if shape:
                return shape
        return None
    if len(path) < 6 and isinstance(expected, list):
        if len(actual) != len(expected):
            return {'path': path, 'reason': 'array_length'}
        for index, (actual_item, expected_item) in enumerate(zip(actual, expected)):
            shape = mismatch_shape(actual_item, expected_item, (*path, index))
            if shape:
                return shape
        return None
    if isinstance(expected, float):
        equal = json.dumps(actual) == json.dumps(expected)
    else:
        equal = actual == expected
    return None if equal else {'path': path, 'reason': 'value'}


def independent_acceptance(runner, root, argv, cases, gate=None, expected_manifest=None, public_hints=False):
    """Compare hidden expected outputs outside the container, using one approved snapshot."""
    basis = validate_cases(cases)
    results = []
    real = isinstance(runner, DockerRunner)
    scope = evaluation_snapshot(root, expected_manifest) if real else nullcontext((root, None))
    with scope as (source, manifest):
        docker = _docker() if real else None
        for case in cases:
            cid = case['id']
            if gate:
                gate()
            try:
                payload = json.dumps(case['input'], ensure_ascii=False)
                result = (runner._run_snapshot(docker, source, argv, payload, gate) if real
                          else runner.run(source, argv, payload))
                actual = strict_json(result['output']) if result['exit_code'] == 0 else None
                passed = (result['exit_code'] == 0 and json.dumps(actual, sort_keys=True, allow_nan=False)
                          == json.dumps(case['expected'], sort_keys=True, allow_nan=False))
                row = {'id': cid, 'passed': passed, 'exit_code': result['exit_code']}
                if not passed:
                    if result['exit_code']:
                        output = result['output'].strip()
                        marker = output.removeprefix('SAITU_DIAGNOSTIC:').split(':')
                        diagnostic = marker[0] if output.startswith('SAITU_DIAGNOSTIC:') and marker[0] in {
                            'server_exited', 'server_not_ready', 'http_timeout', 'invalid_http_response',
                            'invalid_http_binding'
                        } else 'nonzero_exit'
                        if diagnostic != 'nonzero_exit' and len(marker) == 4 and manifest is not None:
                            kind, path, line = marker[1:]
                            if (path in manifest and re.fullmatch(r'[1-9][0-9]{0,6}', line)
                                    and kind in {'UnboundLocalError', 'NameError', 'ModuleNotFoundError',
                                    'ImportError', 'TypeError', 'KeyError', 'ValueError', 'SyntaxError',
                                    'IndentationError', 'OperationalError', 'IntegrityError',
                                    'FileNotFoundError', 'PermissionError', 'AttributeError', 'IndexError',
                                    'ZeroDivisionError'}):
                                row['location'] = {'file': path, 'line': int(line), 'exception': kind}
                        if diagnostic == 'nonzero_exit':
                            kinds = {'ModuleNotFoundError': 'python_module_missing', 'NameError': 'python_name_error',
                                     'TypeError': 'python_type_error', 'KeyError': 'python_key_error'}
                            tail = output.splitlines()[-1] if output else ''
                            diagnostic = kinds.get(tail.partition(':')[0], diagnostic)
                        if diagnostic == 'nonzero_exit':
                            try:
                                matched = (json.dumps(strict_json(output), sort_keys=True, allow_nan=False)
                                           == json.dumps(case['expected'], sort_keys=True, allow_nan=False))
                            except (ValueError, RecursionError):
                                matched = False
                            if matched:
                                diagnostic = 'expected_output_with_nonzero_exit'
                    else:
                        diagnostic = ('output_value_mismatch' if type(actual) is type(case['expected'])
                                      else 'output_type_mismatch')
                        if public_hints:
                            row['difference'] = mismatch_shape(actual, case['expected'])
                    row['diagnostic'] = diagnostic
                results.append(row)
            except IsolationError as exc:
                results.append({'id': cid, 'passed': False, 'error': type(exc).__name__, 'reason': str(exc)})
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                diagnostic = 'invalid_json' if isinstance(exc, ValueError) else 'execution_error'
                results.append({'id': cid, 'passed': False, 'error': type(exc).__name__, 'diagnostic': diagnostic})
    return {'passed': all(r['passed'] for r in results), 'checks': results,
            'basis_sha256': basis, 'snapshot_sha256': manifest}
