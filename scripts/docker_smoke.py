"""Run bounded Docker policy checks with an approved, locally installed image."""
import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contest.bench import evaluate
from contest.isolated import DockerRunner, IsolationError, _docker, _docker_env, file_hashes, workspace_files

GUARD = '''
import json, os, pathlib, socket
from pathlib import Path
def deny_write(path):
    try:
        with open(path, 'w') as file: file.write('canary')
    except OSError:
        return True
    return False

def deny_network():
    try:
        with socket.create_connection(('192.0.2.1', 443), timeout=.5):
            return False
    except OSError:
        return list(Path('/sys/class/net').iterdir()) == [Path('/sys/class/net/lo')]

root = Path('/sys/fs/cgroup')
print(json.dumps({
    'non_root': os.getuid() == 65534,
    'readonly': deny_write('/work/deny.txt') and deny_write('/var/tmp/saitu-test'),
    'network': deny_network(),
    'credentials': not os.getenv('SAITU_DOCKER_CANARY') and not Path('/outside-canary.txt').exists()
                   and not Path('/var/run/docker.sock').exists(),
    'cpu': (root/'cpu.max').read_text().strip(),
    'memory': (root/'memory.max').read_text().strip(),
    'pids': (root/'pids.max').read_text().strip(),
}))
'''
PIDS = '''
import os, errno, json, time
children = []
blocked = False
try:
    for _ in range(72):
        try:
            pid = os.fork()
        except OSError as exc:
            if exc.errno != errno.EAGAIN: raise
            blocked = True
            break
        if pid == 0:
            time.sleep(1.5)
            os._exit(0)
        children.append(pid)
finally:
    for pid in children: os.waitpid(pid, 0)
print(json.dumps({'blocked': blocked, 'created': len(children)}))
'''
MEMORY = '''
chunks = []
try:
    for i in range(45):
        data = bytearray(8 * 1024 * 1024)
        for off in range(0, len(data), 4096): data[off] = 1
        chunks.append(data)
except MemoryError:
    raise SystemExit(77)
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image')
    args = parser.parse_args()
    runner = DockerRunner(args.image, timeout=8, memory='256m')
    started = time.monotonic()
    checks = {}

    def check(name, action):
        try:
            detail = action()
            checks[name] = {'passed': True, 'detail': detail}
        except (AssertionError, ValueError, OSError, IsolationError) as exc:
            checks[name] = {'passed': False, 'detail': str(exc)}

    def expect_error(action, message):
        try:
            action()
        except IsolationError as exc:
            assert message in str(exc), str(exc)
            return str(exc)
        raise AssertionError('expected bounded execution failure: ' + message)

    runner.preflight()
    with tempfile.TemporaryDirectory(prefix='saitu-smoke-') as td:
        base = Path(td)
        root = base/'source'
        root.mkdir(mode=0o700)
        (base/'outside-canary.txt').write_text('non-sensitive host-only sentinel', encoding='utf-8')
        os.environ['SAITU_DOCKER_CANARY'] = 'non-sensitive-host-sentinel'
        files = {'README.md': 'Run the synthetic sample with Python and JSON stdin.',
                 'app.py': 'import json,sys\nx=json.load(sys.stdin)\nprint(json.dumps(list(dict.fromkeys(x))))\n',
                 'guard.py': GUARD, 'memory.py': MEMORY, 'pids.py': PIDS}
        for filename, content in files.items():
            path = root/filename
            path.write_text(content, encoding='utf-8')
            if os.name == 'posix':
                path.chmod(0o600)
        modes = {p.name: stat.S_IMODE(p.stat().st_mode) for p in [root, *root.iterdir()]}
        before = file_hashes(workspace_files(root))
        def json_check():
            report = evaluate('unique-order', root, args.image, ['python', 'app.py'])
            assert report['passed'], str(report)
            return report['acceptance']['basis_sha256']
        check('json', json_check)

        def guard():
            response = runner.run(root, ['python', 'guard.py'])
            assert response['exit_code'] == 0, response['output']
            values = json.loads(response['output'])
            assert values['non_root'] and values['readonly'] and values['credentials'], str(values)
            return values

        check('filesystem', guard)
        def network():
            values = guard()
            assert values['network'], str(values)
            return 'only loopback; TEST-NET address unreachable'
        check('network', network)

        def limits():
            values = guard()
            cpu, period = map(int, values['cpu'].split())
            assert cpu == period and values['memory'] == str(256 * 1024 * 1024) and values['pids'] == '64', str(values)
            alloc = runner.run(root, ['python', 'memory.py'])
            assert alloc['exit_code'] in (77, 137), str(alloc)
            forks = runner.run(root, ['python', 'pids.py'])
            assert forks['exit_code'] == 0, forks['output']
            counts = json.loads(forks['output'])
            assert counts['blocked'] and counts['created'] < 64, str(counts)
            slow = DockerRunner(args.image, timeout=2, memory='256m')
            expect_error(lambda: slow.run(root, ['python', '-c', 'while True: pass']), 'timed out')
            expect_error(lambda: runner.run(root, ['python', '-c', 'print("x" * 300000)']), 'output exceeded')
            return {'cpu':values['cpu'],'memory_cap':values['memory'],'pids':counts,'memory_result':alloc['exit_code']}
        check('limits', limits)

        def cancel():
            gates = 0
            def gate():
                nonlocal gates
                gates += 1
                if gates >= 5:
                    raise IsolationError('controlled cancellation')
            return expect_error(lambda: runner.run(root, ['python', '-c', 'while True: pass'], gate=gate), 'controlled cancellation')
        check('cancel', cancel)
        def integrity():
            assert before == file_hashes(workspace_files(root)), 'source bytes changed'
            assert modes == {p.name: stat.S_IMODE(p.stat().st_mode) for p in [root, *root.iterdir()]}, 'source permissions changed'
            if os.name == 'posix':
                (root/'linked.py').symlink_to(base/'outside-canary.txt')
                expect_error(lambda: runner.run(root, ['python', 'app.py']), 'source')
            return before
        check('snapshot_integrity', integrity)

        def cleanup():
            result = subprocess.run([*_docker(), 'ps', '-aq', '--filter', 'label=org.saitu.sandbox=1'],
                                    env=_docker_env(), capture_output=True, check=True, timeout=15)
            assert not result.stdout.strip(), 'Saitu evaluation containers remained'
            return 'no labelled containers remained after exit, timeout, output limit and cancellation'
        check('cleanup', cleanup)

    result = {'image': args.image, 'checks': checks, 'passed': all(x['passed'] for x in checks.values()),
              'elapsed_seconds': round(time.monotonic()-started, 3)}
    print(json.dumps(result, indent=2))
    return int(not result['passed'])


if __name__ == '__main__':
    raise SystemExit(main())
