"""Verify local regressions or apply the formal release gate (default)."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from contest.release_gate import read_json, verify, verify_release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('evidence', type=Path)
    parser.add_argument('--local', action='store_true', help='verify local regressions only')
    parser.add_argument('--trusted-index-sha256', help='digest of the independently reviewed release-index.json')
    args = parser.parse_args()
    try:
        if args.local:
            if args.trusted_index_sha256:
                parser.error('--local and --trusted-index-sha256 are mutually exclusive')
            result = verify(ROOT, args.evidence, read_json(args.evidence, 'summary.json'))
        else:
            result = verify_release(ROOT, args.evidence, args.trusted_index_sha256)
    except (OSError, ValueError) as exc:
        result = {'passed': False, 'failures': [str(exc)]}
    print(json.dumps(result, indent=2))
    return int(not result['passed'])


if __name__ == '__main__':
    raise SystemExit(main())
