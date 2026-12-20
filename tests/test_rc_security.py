"""Focused regressions for the release and isolation boundaries."""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from contest.incremental import develop_increment
from contest.isolated import DockerRunner, IsolationError, evaluation_snapshot, file_hashes, safe_name, workspace_files
from contest.release_gate import (
    RELEASE_EVIDENCE, manifest_digest, path_parts, sha_file, source_manifest, verify_release,
)


class ReleaseIntegrity(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.source = self.base / 'source'
        self.source.mkdir()
        self.evidence = self.base / 'evidence'
        self.evidence.mkdir()

    def test_manifest_covers_root_scripts_configs_and_migrations(self):
        expected = ('启动 AI参赛助手.cmd', 'start.sh', 'Dockerfile', 'docker-compose.yml',
                    '.github/workflows/verify.yml', 'migrations/001.sql', 'config/security.toml')
        for name in (*expected, 'data/my.sqlite3', '.env.local', 'node_modules/index.js', 'output/summary.json'):
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name, encoding='utf-8')
        before = source_manifest(self.source)
        self.assertEqual(set(before), set(expected))
        self.assertEqual(manifest_digest(before), manifest_digest(dict(reversed(list(before.items())))))
        (self.source / expected[0]).write_text('tampered')
        self.assertNotEqual(manifest_digest(before), manifest_digest(source_manifest(self.source)))
        (self.source / expected[1]).unlink()
        self.assertNotIn(expected[1], source_manifest(self.source))

    def test_paths_match_windows_and_posix_policy(self):
        for name in ('../secret', '/etc/shadow', 'a\\b.txt', 'C:/script', 'AUX.txt', 'foo./app.py',
                     'a//b', 'a/b ', 'e\u0301.txt', 'dir/\x00x', 'CON .py'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                path_parts(name)
        self.assertEqual(path_parts('deploy/赛途.cmd'), ['deploy', '赛途.cmd'])

    def test_manifest_rejects_links_and_case_collisions(self):
        if os.name != 'posix':
            self.skipTest('case-sensitive filesystem and POSIX symlink setup covered on Linux')
        (self.source/'Alpha').write_text('a')
        (self.source/'alpha').write_text('b')
        with self.assertRaisesRegex(ValueError, 'case collision'):
            source_manifest(self.source)
        (self.source/'alpha').unlink()
        (self.source/'linked').symlink_to(self.base/'missing')
        with self.assertRaisesRegex(ValueError, 'link'):
            source_manifest(self.source)

    def test_formal_gate_needs_approved_index_and_all_roles(self):
        index = self.evidence/'release-index.json'
        index.write_text(json.dumps({'schema': 1, 'source_digest': manifest_digest(source_manifest(self.source)),
                                     'reports': dict.fromkeys(RELEASE_EVIDENCE, 'a'*64)}))
        self.assertFalse(verify_release(self.source, self.evidence, None)['passed'])
        self.assertFalse(verify_release(self.source, self.evidence, 'b'*64)['passed'])
        result = verify_release(self.source, self.evidence, sha_file(index))
        self.assertFalse(result['passed'])
        self.assertIn('release index has missing or unexpected evidence', result['failures'])


class SandboxSnapshot(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / 'work'
        (self.source / 'nested').mkdir(parents=True)
        self.source_file = self.source / 'nested/model.py'
        self.source_file.write_bytes(b'print(7)\n')
        self.storage = self.root / 'evaluation'
        self.old_path = os.environ.get('SAITU_DOCKER_SNAPSHOT_DIR')
        os.environ['SAITU_DOCKER_SNAPSHOT_DIR'] = str(self.storage)
        self.addCleanup(self.restore_environment)

    def restore_environment(self):
        if self.old_path is None:
            os.environ.pop('SAITU_DOCKER_SNAPSHOT_DIR', None)
        else:
            os.environ['SAITU_DOCKER_SNAPSHOT_DIR'] = self.old_path

    def test_approved_snapshot_is_independent_and_has_readable_permissions(self):
        if os.name == 'posix':
            self.source.chmod(0o700)
            self.source_file.parent.chmod(0o700)
            self.source_file.chmod(0o600)
        approved = file_hashes(workspace_files(self.source))
        with evaluation_snapshot(self.source, approved) as (snapshot, manifest):
            self.assertEqual(manifest, approved)
            self.source_file.write_bytes(b'print(8)\n')
            self.assertEqual((snapshot/'nested/model.py').read_bytes(), b'print(7)\n')
            if os.name == 'posix':
                self.assertEqual(self.storage.stat().st_mode & 0o777, 0o700)
                self.assertEqual((snapshot/'nested').stat().st_mode & 0o777, 0o755)
                self.assertEqual((snapshot/'nested/model.py').stat().st_mode & 0o777, 0o444)
                self.assertEqual(self.source_file.stat().st_mode & 0o777, 0o600)
        self.assertFalse(snapshot.exists())
        with self.assertRaisesRegex(IsolationError, 'approved manifest'):
            with evaluation_snapshot(self.source, approved):
                self.fail('a stale source entered evaluation')

    def test_tampered_snapshot_rejected_and_removed(self):
        with self.assertRaisesRegex(IsolationError, 'snapshot changed'):
            with evaluation_snapshot(self.source) as (snapshot, _):
                target = snapshot/'nested/model.py'
                target.chmod(0o644)
                target.write_bytes(b'changed')
        self.assertFalse(snapshot.exists())

    def test_special_sources_and_traversal_rejected(self):
        for path in ('../model.py', 'nested/../../model.py', 'D:/model.py'):
            with self.subTest(path=path), self.assertRaises(IsolationError):
                safe_name(path)
        other = self.root/'outside.py'
        other.write_text('must remain outside')
        os.link(other, self.source/'alias.py')
        with self.assertRaisesRegex(IsolationError, 'linked source'):
            workspace_files(self.source)

    def test_symlink_file_and_directory_rejected(self):
        if os.name != 'posix':
            self.skipTest('POSIX symlink setup covered on Linux')
        alias = self.source/'alias'
        alias.symlink_to(self.source_file)
        with self.assertRaises(IsolationError):
            workspace_files(self.source)
        alias.unlink()
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(IsolationError):
            workspace_files(self.source)

    def test_accepts_daemon_auto_removal_finishing_after_explicit_attempt(self):
        with patch('contest.isolated.subprocess.run', side_effect=[
            SimpleNamespace(returncode=1), SimpleNamespace(returncode=0, stdout=b'container-id\n'),
            SimpleNamespace(returncode=1), SimpleNamespace(returncode=0, stdout=b''),
        ]) as run, patch('contest.isolated.time.sleep'):
            DockerRunner._remove(['docker'], 'saitu-disposable', {})
        self.assertEqual(run.call_count, 4)


class IncrementalResponse(unittest.TestCase):
    def test_empty_workspace_can_correct_one_missing_read(self):
        provider = Mock()
        provider.chat_json.side_effect = [
            {'read': ['query.sql']},
            {'edits': [{'op': 'write', 'path': 'query.sql', 'before_sha256': None, 'text': 'SELECT 1;'}]},
        ]
        files, _ = develop_increment(provider, 'fixture', {}, '', ['query.sql'], None, protocol='sql')
        self.assertEqual(files, {'query.sql': 'SELECT 1;'})
        first, second = [call.args for call in provider.chat_json.call_args_list]
        self.assertIn('workspace is empty', first[0])
        self.assertEqual(json.loads(first[1])['required_files'], ['README.md', 'query.sql'])
        self.assertIn('Read rejected', json.loads(second[1])['feedback'])

    def test_traversal_read_never_retries(self):
        provider = Mock()
        provider.chat_json.return_value = {'read': ['../secret']}
        with self.assertRaises(IsolationError):
            develop_increment(provider, 'fixture', {}, '', ['query.sql'], None, protocol='sql')
        provider.chat_json.assert_called_once()
