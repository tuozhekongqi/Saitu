"""Package a verified release, or explicitly export a pre-release for review."""
import argparse
import json
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from contest.release_gate import evidence_file, manifest_digest, sha_file, source_manifest, verify_release


def add(archive, name, data):
    # Stable timestamps and permissions also make the byte stream reproducible.
    entry = ZipInfo(name, (2000, 1, 1, 0, 0, 0))
    entry.create_system = 3
    entry.external_attr = 0o100644 << 16
    archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=7)


def write_package(destination, root, entries, prefix):
    with ZipFile(destination, 'x') as archive:
        for name, expected in sorted(entries.items()):
            data = evidence_file(root, name).read_bytes()
            from hashlib import sha256
            if sha256(data).hexdigest() != expected:
                raise ValueError(f'input changed during archive creation: {name}')
            add(archive, prefix + name, data)
    with ZipFile(destination) as archive:
        if archive.testzip() is not None:
            raise ValueError('archive CRC verification failed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--trusted-index-sha256')
    parser.add_argument('--pre-release', action='store_true')
    args = parser.parse_args()
    if args.evidence.resolve().is_relative_to(args.out.resolve()) or args.out.resolve().is_relative_to(args.evidence.resolve()):
        parser.error('output and evidence directories must be separate')
    if args.out.resolve().is_relative_to(ROOT) and not args.out.resolve().is_relative_to(ROOT/'output'):
        parser.error('use output/ or a directory outside the source tree')
    result = verify_release(ROOT, args.evidence, args.trusted_index_sha256)
    if not args.pre_release and not result['passed']:
        print(json.dumps(result, ensure_ascii=False))
        return 1
    source = source_manifest(ROOT)
    evidence = {}
    for path in sorted(args.evidence.rglob('*')):
        name = path.relative_to(args.evidence).as_posix()
        if path.is_symlink() or path.is_junction():
            raise ValueError('linked evidence path: ' + name)
        if path.is_file():
            evidence[name] = sha_file(evidence_file(args.evidence, name))
        elif not path.is_dir():
            raise ValueError('special evidence file: ' + name)
    if not evidence:
        parser.error('evidence directory is empty')
    args.out.mkdir(parents=True, exist_ok=False)
    source_zip, evidence_zip = (args.out / name for name in ('Saitu_Source.zip', 'Saitu_Evidence.zip'))
    write_package(source_zip, ROOT, source, 'Saitu/')
    write_package(evidence_zip, args.evidence, evidence, 'evidence/')
    if source_manifest(ROOT) != source:
        raise ValueError('source changed during package creation')
    hashes = {item.name: sha_file(item) for item in (source_zip, evidence_zip)}
    (args.out/'SHA256SUMS').write_text(''.join(f'{value}  {name}\n' for name, value in hashes.items()), encoding='ascii')
    metadata = {'status': 'pre-release' if args.pre_release else 'release',
                'source_digest': manifest_digest(source), 'source_files': source, 'evidence_files': evidence,
                'release_gate': result, 'archives': hashes}
    (args.out/'release-package.json').write_text(json.dumps(metadata, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
    print(json.dumps({'status': metadata['status'], 'archives': hashes}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
