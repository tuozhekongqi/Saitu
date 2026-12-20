"""Bind local checks and independently collected release evidence to one source tree."""
import hashlib
import json
from pathlib import Path
import re
import stat
import unicodedata


REQUIRED = ('python', 'browser', 'workbench', 'credential_scan')
RELEASE_EVIDENCE = {
    'linux-python312': ('linux', '3.12'),
    'linux-python313': ('linux', '3.13'),
    'windows-python312': ('win32', '3.12'),
    'windows-python313': ('win32', '3.13'),
}
RELEASE_CHECKS = {
    'docker': {'json', 'http', 'sqlite', 'reference_projects', 'limits', 'network', 'cleanup',
               'snapshot_integrity', 'filesystem', 'cancel'},
    'systemd': {'service', 'private_tmp', 'umask', 'restart'},
    'worker': {'separate_process', 'lease', 'cancel', 'replay'},
    'operations': {'backup', 'restore', 'restart', 'budget_recovery'},
    'dependency-audit': {'python', 'node', 'credential_scan'},
    'browser-visual': {'linux', 'windows', 'chinese_glyphs', 'widths', 'keyboard', 'manual_visual_review'},
    'live-suite': {'score-audit', 'table-merge', 'inventory-api', 'denominator', 'all_launched_passed'},
    'autonomous-repair': {'generation_recovery', 'public_repair', 'holdout', 'metered'},
    'delivery-integrity': {'candidate_hash', 'reviewed_hash', 'reproducible_export'},
}
ROOT_INPUTS = (
    'contest/__main__.py', 'contest/isolated.py', 'contest/release_gate.py',
    'apps/web/index.html', 'apps/web/app.js', 'requirements.txt', 'requirements-office.txt',
    'package.json', 'package-lock.json', 'deploy/saitu.service', '.github/workflows/verify.yml',
    'scripts/check.py', 'scripts/release_gate.py', '启动 AI参赛助手.cmd',
)
ROOT_EXCLUDED = {'.git', 'output', 'data', 'verification', '.collaboration', '.playwright-cli'}
GENERATED = {'__pycache__', 'node_modules', '.venv', '.pytest_cache', '.mypy_cache', '.ruff_cache'}
WINDOWS_RESERVED = {'con', 'prn', 'aux', 'nul', 'conin$', 'conout$',
                    *(f'{kind}{digit}' for kind in ('com', 'lpt') for digit in '123456789¹²³')}
HEX = re.compile(r'[0-9a-f]{64}')


def sha_file(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def manifest_digest(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def path_parts(name):
    if not isinstance(name, str) or not name or len(name) > 1024:
        raise ValueError('invalid release path')
    parts = name.split('/')
    for part in parts:
        if (not part or len(part) > 255 or part != unicodedata.normalize('NFC', part)
                or part in ('.', '..') or part.endswith((' ', '.'))
                or part.split('.')[0].rstrip(' ').casefold() in WINDOWS_RESERVED
                or any(ord(ch) < 32 or ch in '<>:"\\|?*' for ch in part)):
            raise ValueError('unsafe or nonportable release path: ' + repr(name))
    return parts


def file_kind(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_reparse_tag', 0) == getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', -1):
        raise ValueError(f'link or junction in release scope: {path.name}')
    return info.st_mode


def source_manifest(root):
    root = Path(root)
    if not stat.S_ISDIR(file_kind(root)):
        raise ValueError('release root must be a directory')
    files = {}

    def visit(directory, parent):
        spellings = set()
        for path in sorted(directory.iterdir(), key=lambda entry: entry.name):
            name = path.name
            folded = name.casefold()
            if (folded in GENERATED or (not parent and folded in ROOT_EXCLUDED)
                    or (folded.startswith('.env') and folded not in {'.env.example', '.env.template'})
                    or folded.endswith(('.pyc', '.pyo', '.sqlite', '.sqlite3', '.db', '-wal', '-shm'))):
                continue
            relative = f'{parent}/{name}' if parent else name
            path_parts(relative)
            if folded in spellings:
                raise ValueError(f'case collision in release scope: {relative}')
            spellings.add(folded)
            mode = file_kind(path)
            if stat.S_ISDIR(mode):
                visit(path, relative)
            elif stat.S_ISREG(mode):
                files[relative] = sha_file(path)
            else:
                raise ValueError(f'special file in release scope: {relative}')

    visit(root, '')
    return files


def evidence_file(directory, name):
    path = Path(directory)
    if not stat.S_ISDIR(file_kind(path)):
        raise ValueError('evidence root must be a directory')
    parts = path_parts(name)
    for part in parts[:-1]:
        path /= part
        if not stat.S_ISDIR(file_kind(path)):
            raise ValueError('invalid evidence directory')
    path /= parts[-1]
    if not stat.S_ISREG(file_kind(path)):
        raise ValueError('evidence must be a regular file')
    return path


def read_json(directory, name):
    from .isolated import strict_json
    path = evidence_file(directory, name)
    if path.stat().st_size > 8_000_000:
        raise ValueError('evidence JSON exceeds size limit')
    return strict_json(path.read_text(encoding='utf-8'))


def check_files(directory, files):
    if not isinstance(files, dict):
        return False
    try:
        for name, expected in files.items():
            if not isinstance(expected, str) or not HEX.fullmatch(expected):
                return False
            if sha_file(evidence_file(directory, name)) != expected:
                return False
    except (OSError, ValueError):
        return False
    return True


def verify(root, directory, summary, *, current=None):
    """Verify locally recorded regression evidence. Call verify_release for a release."""
    if not isinstance(summary, dict):
        raise ValueError('invalid summary object')
    current = source_manifest(root) if current is None else current
    failures = []
    if summary.get('schema') != 3:
        failures.append('unsupported evidence schema')
    if (summary.get('source_sha256') != current
            or summary.get('source_digest') != manifest_digest(current)):
        failures.append('source inputs changed')
    results = summary.get('results')
    if not isinstance(results, list) or any(not isinstance(r, dict) for r in results):
        raise ValueError('invalid results')
    names = [r.get('name') for r in results]
    if sorted(str(n) for n in names) != sorted(REQUIRED):
        failures.append('missing, extra or duplicate checks')
    for result in results:
        name = result.get('name')
        if name not in REQUIRED:
            continue
        log = name + '.log'
        if result.get('log') != log or not check_files(directory, {log: result.get('log_sha256')}):
            failures.append(f'{name}: missing or changed log')
        if result.get('passed') is not True or type(result.get('exit_code')) is not int or result['exit_code'] != 0:
            failures.append(f'{name}: not passed')
        if name != 'credential_scan' and (type(result.get('tests')) is not int or result['tests'] <= 0):
            failures.append(f'{name}: no recorded tests')
        if name == 'python' and (type(result.get('skipped')) is not int or result['skipped'] < 0):
            failures.append('python: missing skip count')
    artifacts = summary.get('artifacts')
    screenshots = {f'workbench/{name}-desktop.png' for name in ('research', 'projects', 'discovery')}
    if not isinstance(artifacts, dict) or not screenshots <= artifacts.keys() or not check_files(directory, artifacts):
        failures.append('missing or changed workbench screenshots')
    if summary.get('passed') is not True:
        failures.append('recorded check failed')
    return {'passed': not failures, 'failures': failures, 'scope': 'local regression evidence'}


def verify_release(root, directory, trusted_index_sha256):
    """Verify an operator-pinned index collected from independent test environments."""
    current = source_manifest(root)
    failures = [f'missing release input: {name}' for name in ROOT_INPUTS if name not in current]
    required = RELEASE_EVIDENCE.keys() | RELEASE_CHECKS.keys() | {'live-benchmark'}
    try:
        if (not isinstance(trusted_index_sha256, str) or not HEX.fullmatch(trusted_index_sha256)
                or sha_file(evidence_file(directory, 'release-index.json')) != trusted_index_sha256):
            raise ValueError('trusted release index SHA-256 required')
        index = read_json(directory, 'release-index.json')
        if index.get('source_digest') != manifest_digest(current):
            raise ValueError('release index source or schema mismatch')
        reports = index.get('reports')
        if not isinstance(reports, dict) or reports.keys() != required:
            raise ValueError('release index has missing or unexpected evidence')
        if index.get('schema') != 2:
            raise ValueError('release index source or schema mismatch')
    except (AttributeError, OSError, ValueError) as exc:
        return {'passed': False, 'failures': failures + [str(exc)], 'scope': 'formal release'}

    for name in sorted(required):
        try:
            report_name = f'{name}/summary.json'
            if not check_files(directory, {report_name: reports[name]}):
                raise ValueError('missing or changed report')
            report = read_json(directory, report_name)
            report_dir = Path(directory) / name
            if name in RELEASE_EVIDENCE:
                platform, version = RELEASE_EVIDENCE[name]
                environment = report.get('environment', {})
                if environment.get('platform') != platform or '.'.join(environment.get('python', '').split('.')[:2]) != version:
                    raise ValueError('wrong regression environment')
                local = verify(root, report_dir, report, current=current)
                if not local['passed']:
                    raise ValueError(', '.join(local['failures']))
                if platform == 'linux' and next(r for r in report['results'] if r['name'] == 'python')['skipped'] != 0:
                    raise ValueError('Linux Python checks skipped')
                continue
            if report.get('schema') != 1 or report.get('kind') != name or report.get('passed') is not True:
                raise ValueError('wrong or failing report')
            if report.get('source_digest') != manifest_digest(current):
                raise ValueError('source inputs changed')
            files = report.get('artifacts')
            if not isinstance(files, dict) or not files or not check_files(report_dir, files):
                raise ValueError('missing or changed report artifacts')
            if name in RELEASE_CHECKS:
                checks = report.get('checks')
                if not isinstance(checks, dict) or not all(checks.get(case) is True for case in RELEASE_CHECKS[name]):
                    raise ValueError('missing or failing required checks')
                if name == 'live-suite':
                    suite = read_json(report_dir, 'benchmark-suite.json')
                    runs = suite.get('runs')
                    tasks = {'score-audit', 'table-merge', 'inventory-api'}
                    if (suite.get('schema') != 2 or suite.get('source_digest') != manifest_digest(current)
                            or not isinstance(runs, list) or {run['task'] for run in runs} != tasks
                            or not all(run['passed'] and run['evidence_kind'] == 'live_model_and_docker'
                                       and run['model_calls'] > 0 and run['holdout_pass'] is True
                                       and run['unmetered_calls'] == 0 and run['unsettled_reserved_usd'] == 0
                                       for run in runs)
                            or 'benchmark-suite.json' not in files or suite['totals']['launched'] != len(runs)):
                        raise ValueError('invalid real multi-task benchmark evidence')
                if name == 'autonomous-repair':
                    runs = [read_json(report_dir, f'{case}.json')['benchmark']
                            for case in ('generation-recovery', 'public-repair')]
                    if (not {'generation-recovery.json', 'public-repair.json'} <= files.keys()
                            or runs[0].get('generation_recovered') is not True
                            or runs[1].get('public_repair_success') is not True
                            or not all(r.get('holdout_pass') is True and r.get('model_calls', 0) > 1
                                       and r.get('evidence_kind') == 'live_model_and_docker'
                                       and r.get('unmetered_calls') == 0 and r.get('unsettled_reserved_usd') == 0
                                       for r in runs)):
                        raise ValueError('invalid real recovery or repair evidence')
            else:
                live = report.get('benchmark', {})
                if (live.get('evidence_kind') != 'live_model_and_docker'
                        or live.get('candidate_ready') is not True or live.get('final_pass') is not True
                        or live.get('holdout_pass') is not True or type(live.get('model_calls')) is not int
                        or live['model_calls'] <= 0 or live.get('unsettled_reserved_usd') != 0
                        or live.get('unmetered_calls') != 0 or live.get('static_review') is not True
                        or live.get('budget_overrun') is not False
                        or not {'benchmark.log', 'candidate.zip'} <= files.keys()):
                    raise ValueError('incomplete live development, independent evaluation, or billing')
        except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
            failures.append(f'{name}: {exc}')
    return {'passed': not failures, 'failures': failures, 'scope': 'formal release'}
