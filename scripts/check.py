"""Run reproducible regressions and record the exact source and output digests."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from contest.release_gate import ROOT_INPUTS, manifest_digest, source_manifest, sha_file


def environment_evidence(node):
    with tempfile.TemporaryDirectory(prefix='saitu-link-probe-') as temp:
        target = Path(temp)/'target'
        target.touch()
        try:
            (Path(temp)/'link').symlink_to(target)
            symlink = {'available': True}
        except OSError as exc:
            symlink = {'available': False, 'errno': exc.errno, 'winerror': getattr(exc, 'winerror', None)}
    try:
        runtime = subprocess.run([node, '--version'], capture_output=True, text=True, timeout=5)
        version = runtime.stdout.strip() if runtime.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        version = None
    return {'symbolic_link_creation': symlink, 'node': version,
            'playwright_installed': (ROOT/'node_modules'/'playwright'/'package.json').is_file(),
            'chromium_channel': os.getenv('SAITU_CHROMIUM', 'system chrome or bundled Chromium')}


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    out = ROOT / 'output' / 'verification' / stamp
    out.mkdir(parents=True)
    node = shutil.which('node') or 'node'
    commands = [
        ('python', [sys.executable, '-X', 'utf8', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*.py', '-v']),
        ('browser', [node, '--test', 'tests/browser-verifier.test.mjs']),
        ('workbench', [node, '--test', 'tests/workbench-ui.mjs']),
        ('credential_scan', [sys.executable, 'scripts/scan_secrets.py']),
    ]
    before = source_manifest(ROOT)
    results = []
    timeout = max(60, min(600, int(os.getenv('SAITU_CHECK_TIMEOUT', '240'))))
    for name, cmd in commands:
        env = {**os.environ, 'SAITU_TEST_PYTHON': sys.executable, 'SAITU_UI_EVIDENCE': str(out / 'workbench'),
               'PYTHONUTF8': '1'}
        start = time.monotonic()
        try:
            run = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True,
                                 encoding='utf-8', errors='replace', timeout=timeout)
            log = run.stdout + '\n' + run.stderr
            code = run.returncode
        except (OSError, subprocess.TimeoutExpired) as exc:
            def text(value):
                return value.decode('utf-8', errors='replace') if isinstance(value, bytes) else value or ''
            log = text(getattr(exc, 'stdout', None)) + '\n' + text(getattr(exc, 'stderr', None)) + type(exc).__name__
            code = None
        logfile = out / f'{name}.log'
        logfile.write_text(log, encoding='utf-8')
        count = re.search(r'Ran (\d+) tests', log) if name == 'python' else re.search(r'# tests (\d+)', log)
        skipped = re.search(r'\bskipped=(\d+)', log) if name == 'python' else None
        results.append({'name': name, 'passed': code == 0, 'exit_code': code,
                        'command': [Path(cmd[0]).name, *cmd[1:]], 'elapsed_seconds': round(time.monotonic() - start, 3),
                        'tests': int(count[1]) if count else None, 'skipped': int(skipped[1]) if skipped else 0,
                        'skip_reasons': re.findall(r"^(.+?) \.\.\. skipped '([^']+)'$", log, re.M) if name == 'python' else [],
                        'log': logfile.name, 'log_sha256': sha_file(logfile)})
    hashes = source_manifest(ROOT)
    artifacts = {p.relative_to(out).as_posix(): sha_file(p) for p in sorted((out / 'workbench').iterdir())
                 if p.is_file() and p.suffix in ('.png', '.json')} if (out/'workbench').is_dir() else {}
    missing = [name for name in ROOT_INPUTS if name not in hashes]
    environment = {'platform': sys.platform, 'os': platform.platform(), 'python': platform.python_version(),
                   **environment_evidence(node)}
    summary = {'schema': 3, 'checked_at': datetime.now(timezone.utc).isoformat(),
               'passed': hashes == before and not missing and all(r['passed'] for r in results),
               'missing_inputs': missing, 'results': results, 'source_sha256': hashes,
               'source_digest': manifest_digest(hashes), 'artifacts': artifacts, 'environment': environment,
               'scope': 'core/API regressions use isolated synthetic fixtures; browser tests require real Chromium.'}
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': summary['passed'], 'results': results, 'evidence': str(out)}, ensure_ascii=True))
    return int(not summary['passed'])


if __name__ == '__main__':
    sys.exit(main())
