"""Replay a recorded candidate with the same operator-owned cases in isolated Docker."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from contest.isolated import DockerRunner, independent_acceptance, write_workspace
from contest.p0_review import review
from contest.protocol_eval import evaluation_command
from contest.release_gate import sha_file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('contract', type=Path)
    parser.add_argument('--prefix', required=True, help='e.g. attempt-1 or source')
    parser.add_argument('--image', required=True)
    parser.add_argument('--holdout', action='store_true', help='Private evaluator use only')
    args = parser.parse_args()
    fixture = json.loads(args.contract.read_text(encoding='utf-8'))
    with ZipFile(args.archive) as archive, TemporaryDirectory(prefix='saitu-replay-') as directory:
        prefix = args.prefix.rstrip('/') + '/'
        selected = [item for item in archive.infolist() if item.filename.startswith(prefix) and not item.is_dir()]
        if (not 1 <= len(selected) <= 100 or len(set(x.filename for x in selected)) != len(selected)
                or any(x.file_size > 500000 for x in selected) or sum(x.file_size for x in selected) > 3000000):
            parser.error('candidate archive has an invalid size or duplicated paths')
        source = {item.filename[len(prefix):]: archive.read(item).decode('utf-8') for item in selected}
        workspace = Path(directory)/'candidate'
        frozen = write_workspace(workspace, source)
        audit = review(workspace, frozen)
        runner = DockerRunner(args.image)
        runner.preflight()
        command = evaluation_command(fixture.get('protocol', 'json'), fixture['argv'])
        cases = fixture['holdout_cases' if args.holdout else 'cases']
        output = (independent_acceptance(runner, workspace, command, cases, expected_manifest=frozen)
                  if audit['passed'] else {'passed': False, 'checks': []})
    print(json.dumps({'archive_sha256': sha_file(args.archive), 'fixture_sha256': sha_file(args.contract),
                      'image': args.image, 'prefix': args.prefix, 'holdout': args.holdout,
                      'review': audit, 'acceptance': output}, indent=2, ensure_ascii=False))
    return int(not (audit['passed'] and output['passed']))


if __name__ == '__main__':
    raise SystemExit(main())
